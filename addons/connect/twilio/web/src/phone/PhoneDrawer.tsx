import * as React from "react";
import { Badge, Button, Glyph, Input, cn, useAuthoredResourceMutation } from "@angee/ui";

import { TwilioClientTokenDocument } from "../documents.console";
import { useTwilioT } from "../i18n";
import { phoneEngine, type PhoneStatus, type PhoneToken } from "./engine";
import { usePhone } from "./usePhone";

const KEYPAD = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"] as const;

const STATUS_TONE: Record<PhoneStatus, "neutral" | "brand" | "success" | "warning" | "danger"> = {
  idle: "neutral",
  starting: "neutral",
  ready: "success",
  incoming: "warning",
  dialing: "brand",
  active: "brand",
  unavailable: "neutral",
  error: "danger",
};

/**
 * The web phone — a compact handset card centered in the console's right
 * drawer over the session phone engine.
 *
 * The drawer content unmounts on close, so this component owns no call state:
 * it starts the engine once (the open click doubles as the user gesture
 * browsers require before audio) and renders its snapshots. Dialing sends the
 * value to the account's voice application (`twilio/app`), which routes
 * extensions and external numbers exactly like a SIP endpoint's dial.
 */
export function PhoneDrawer(): React.ReactElement {
  const t = useTwilioT();
  const state = usePhone();
  const [dialed, setDialed] = React.useState("");
  const [mint] = useAuthoredResourceMutation(TwilioClientTokenDocument, {});

  const fetchToken = React.useCallback(async (): Promise<PhoneToken> => {
    const data = await mint({});
    const payload = data?.twilio_client_token;
    if (!payload?.token) throw new Error(t("phone.noToken"));
    return {
      token: String(payload.token),
      identity: String(payload.identity ?? ""),
      edge: String(payload.edge ?? ""),
      recordCalls: Boolean(payload.record_calls),
    };
  }, [mint, t]);

  React.useEffect(() => {
    void phoneEngine.ensureStarted(fetchToken);
  }, [fetchToken]);

  if (state.status === "unavailable") {
    return (
      <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
        <Glyph decorative name="twilio-phone" className="size-6 text-fg-subtle" />
        <div className="text-sm font-medium text-fg-2">{t("phone.status.unavailable")}</div>
        <div className="text-xs text-fg-muted">{state.message}</div>
      </div>
    );
  }

  const inCall = state.status === "active";
  const dialing = state.status === "dialing";
  const ringing = state.status === "incoming";
  const ready = state.status === "ready";

  const press = (key: string): void => {
    if (inCall) {
      phoneEngine.sendDigits(key);
      return;
    }
    setDialed((value) => value + key);
  };

  return (
    <div className="flex justify-center px-4 py-5">
      <div className="flex w-64 flex-col gap-4">
        <div className="flex items-center justify-between gap-2">
          <Badge shape="pill" tone={STATUS_TONE[state.status]}>
            {t(`phone.status.${state.status}`)}
          </Badge>
          {state.recordCalls && inCall ? (
            <Badge shape="pill" tone="danger">
              {t("phone.recording")}
            </Badge>
          ) : (
            <span className="min-w-0 truncate text-2xs text-fg-subtle">{state.identity}</span>
          )}
        </div>

        {/* The handset display: the dialed value, the ringing/active peer, or
            the in-call timer — one fixed-height surface so states don't jump. */}
        <div className="flex h-16 flex-col items-center justify-center gap-0.5 rounded-6 border border-border-subtle bg-inset px-3">
          {ringing || dialing || inCall ? (
            <>
              <div className="max-w-full truncate text-base font-medium text-fg">{state.peer}</div>
              {inCall ? (
                <CallTimer startedAt={state.startedAt} />
              ) : (
                <div className="text-xs text-fg-muted">
                  {ringing ? t("phone.incomingFrom") : t("phone.status.dialing")}
                </div>
              )}
            </>
          ) : (
            <Input
              value={dialed}
              onChange={(event) => setDialed(event.target.value)}
              placeholder={t("phone.dialPlaceholder")}
              disabled={!ready}
              className="h-9 border-0 bg-transparent text-center text-base font-medium tracking-wide shadow-none focus-visible:ring-0"
            />
          )}
        </div>

        {state.message && state.status === "error" ? (
          <div className="text-center text-xs text-danger">{state.message}</div>
        ) : null}

        <div className={cn("grid grid-cols-3 gap-1.5", ringing && "hidden")}>
          {KEYPAD.map((key) => (
            <Button
              key={key}
              type="button"
              variant="ghost"
              disabled={!inCall && !ready}
              onClick={() => press(key)}
              className="h-10 rounded-6 bg-inset text-sm font-medium text-fg hover:bg-sheet-2"
            >
              {key}
            </Button>
          ))}
        </div>

        {ringing ? (
          <div className="grid grid-cols-2 gap-2">
            <Button type="button" variant="primary" onClick={() => phoneEngine.accept()}>
              <Glyph decorative name="twilio-call" className="size-4" />
              {t("phone.accept")}
            </Button>
            <Button type="button" variant="danger" onClick={() => phoneEngine.reject()}>
              <Glyph decorative name="twilio-hangup" className="size-4" />
              {t("phone.reject")}
            </Button>
          </div>
        ) : inCall || dialing ? (
          <div className="grid grid-cols-2 gap-2">
            <Button
              type="button"
              variant="secondary"
              active={state.muted}
              disabled={!inCall}
              onClick={() => phoneEngine.toggleMute()}
            >
              <Glyph decorative name={state.muted ? "twilio-muted" : "twilio-mute"} className="size-4" />
              {state.muted ? t("phone.unmute") : t("phone.mute")}
            </Button>
            <Button type="button" variant="danger" onClick={() => phoneEngine.hangup()}>
              <Glyph decorative name="twilio-hangup" className="size-4" />
              {t("phone.hangup")}
            </Button>
          </div>
        ) : (
          <div className="flex gap-2">
            <Button
              type="button"
              variant="primary"
              className="flex-1"
              disabled={!ready || dialed.trim() === ""}
              onClick={() => void phoneEngine.connect(dialed)}
            >
              <Glyph decorative name="twilio-call" className="size-4" />
              {t("phone.call")}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="iconMd"
              aria-label={t("phone.backspace")}
              disabled={!ready || dialed === ""}
              onClick={() => setDialed((value) => value.slice(0, -1))}
            >
              <Glyph name="twilio-backspace" label={t("phone.backspace")} className="size-4" />
            </Button>
          </div>
        )}

      </div>
    </div>
  );
}

/** The in-call elapsed time, ticking locally off the engine's connect stamp. */
function CallTimer({ startedAt }: { startedAt: number | null }): React.ReactElement {
  const [now, setNow] = React.useState(() => Date.now());
  React.useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const elapsed = startedAt === null ? 0 : Math.max(0, Math.floor((now - startedAt) / 1000));
  const minutes = Math.floor(elapsed / 60);
  const seconds = String(elapsed % 60).padStart(2, "0");
  return (
    <div className="font-mono text-xs tabular-nums text-fg-muted">
      {minutes}:{seconds}
    </div>
  );
}
