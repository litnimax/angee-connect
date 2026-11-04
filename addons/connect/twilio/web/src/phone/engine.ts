/**
 * The web-phone engine — one Twilio Voice SDK `Device` per browser session.
 *
 * The console's drawer content unmounts whenever the drawer closes, but a
 * registered phone must keep receiving calls, so the device lives in this
 * module-level singleton and React only subscribes to its snapshots
 * (`useSyncExternalStore` in `usePhone`). The SDK itself is imported lazily on
 * the first start — users without a web phone never download it.
 *
 * Server contract: tokens come from the `twilioClientToken` mutation (the
 * session user's own identity only); outgoing calls send `To` to the account's
 * voice application, which routes through `TwilioAccount.route_dialed`.
 * Incoming legs carry `autoAnswer` as a custom parameter on click-to-call
 * (the server dialed the agent's own endpoint) and are accepted immediately.
 */

import type { Call, Device } from "@twilio/voice-sdk";

export type PhoneStatus =
  | "idle"
  | "starting"
  | "ready"
  | "incoming"
  | "dialing"
  | "active"
  | "unavailable"
  | "error";

export interface PhoneToken {
  token: string;
  identity: string;
  edge: string;
  recordCalls: boolean;
}

export interface PhoneState {
  status: PhoneStatus;
  identity: string;
  /** The far end's display value for the ringing or active call. */
  peer: string;
  muted: boolean;
  /** Whether the server records this user's calls (paints the REC hint). */
  recordCalls: boolean;
  /** Operator-safe reason for `unavailable`/`error`. */
  message: string;
  /** Epoch ms the active call connected at; drives the UI timer. */
  startedAt: number | null;
  /** Provider leg identity; the ledger query resolves the authorized call row. */
  callSid: string;
}

export type FetchToken = () => Promise<PhoneToken>;

const INITIAL: PhoneState = {
  status: "idle",
  identity: "",
  peer: "",
  muted: false,
  recordCalls: false,
  message: "",
  startedAt: null,
  callSid: "",
};

/** One session-wide engine; the drawer UI is a subscriber, never the owner. */
class PhoneEngine {
  private state: PhoneState = INITIAL;
  private listeners = new Set<() => void>();
  private device: Device | null = null;
  private call: Call | null = null;
  private fetchToken: FetchToken | null = null;
  private starting = false;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getState = (): PhoneState => this.state;

  private patch(partial: Partial<PhoneState>): void {
    this.state = { ...this.state, ...partial };
    for (const listener of this.listeners) listener();
  }

  /** Register the device once; later calls only refresh the token source. */
  async ensureStarted(fetchToken: FetchToken): Promise<void> {
    this.fetchToken = fetchToken;
    if (this.device !== null || this.starting) return;
    this.starting = true;
    this.patch({ status: "starting", message: "" });
    try {
      const payload = await fetchToken();
      const { Device: DeviceClass } = await import("@twilio/voice-sdk");
      const device = new DeviceClass(payload.token, {
        edge: payload.edge || undefined,
        logLevel: 3,
      });
      this.device = device;
      this.patch({ identity: payload.identity, recordCalls: payload.recordCalls });
      device.on("registered", () => {
        if (this.call === null) this.patch({ status: "ready", message: "" });
      });
      device.on("unregistered", () => {
        if (this.call === null) this.patch({ status: "idle" });
      });
      device.on("error", (error: { message?: string }) => {
        this.patch({ status: "error", message: String(error?.message ?? "Phone error.") });
      });
      device.on("tokenWillExpire", () => {
        void this.refreshToken();
      });
      device.on("incoming", (call: Call) => this.onIncoming(call));
      await device.register();
    } catch (error) {
      // A token refusal is the server saying "no web phone for this user"
      // (no profile, no endpoint, no API key) — configuration, not a fault.
      this.device?.destroy();
      this.device = null;
      this.patch({
        status: "unavailable",
        message: error instanceof Error ? error.message : "The web phone is not configured.",
      });
    } finally {
      this.starting = false;
    }
  }

  private async refreshToken(): Promise<void> {
    if (this.device === null || this.fetchToken === null) return;
    try {
      const payload = await this.fetchToken();
      this.device.updateToken(payload.token);
    } catch {
      this.patch({ status: "error", message: "Could not refresh the phone token." });
    }
  }

  private onIncoming(call: Call): void {
    if (this.call !== null) {
      // One call at a time: a second inbound leg is declined, not juggled.
      call.reject();
      return;
    }
    this.adoptCall(call);
    const params = call.customParameters;
    const from = params.get("From") ?? call.parameters.From ?? "";
    const name = params.get("CallerName") ?? "";
    this.patch({ status: "incoming", peer: name ? `${name} <${from}>` : String(from) });
    if (params.get("autoAnswer") === "yes") {
      // Click-to-call rang our own endpoint; the agent already asked for it.
      call.accept();
    }
  }

  private adoptCall(call: Call): void {
    this.call = call;
    this.patch({ callSid: call.parameters.CallSid ?? "" });
    call.on("accept", () =>
      this.patch({ status: "active", muted: call.isMuted(), startedAt: Date.now(), callSid: call.parameters.CallSid ?? "" })
    );
    call.on("disconnect", () => this.dropCall());
    call.on("cancel", () => this.dropCall());
    call.on("reject", () => this.dropCall());
    call.on("error", (error: { message?: string }) => {
      this.dropCall();
      this.patch({ status: "error", message: String(error?.message ?? "Call failed.") });
    });
  }

  private dropCall(): void {
    this.call = null;
    this.patch({
      status: this.device === null ? "idle" : "ready",
      peer: "",
      muted: false,
      startedAt: null,
    });
  }

  async connect(to: string): Promise<void> {
    const destination = to.trim();
    if (this.device === null || this.call !== null || this.state.status === "dialing" || destination === "") return;
    this.patch({ status: "dialing", peer: destination, callSid: "", message: "" });
    try {
      const call = await this.device.connect({ params: { To: destination } });
      this.adoptCall(call);
    } catch (error) {
      this.patch({
        status: "error",
        peer: "",
        message: error instanceof Error ? error.message : "Could not start the call.",
      });
    }
  }

  accept(): void {
    this.call?.accept();
  }

  reject(): void {
    this.call?.reject();
    this.dropCall();
  }

  hangup(): void {
    this.call?.disconnect();
  }

  toggleMute(): void {
    if (this.call === null) return;
    const next = !this.call.isMuted();
    this.call.mute(next);
    this.patch({ muted: next });
  }

  sendDigits(digits: string): void {
    this.call?.sendDigits(digits);
  }
}

export const phoneEngine = new PhoneEngine();
