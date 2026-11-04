import * as React from "react";
import { Chip, Button, Glyph, Input, cn, useAuthoredResourceMutation } from "@angee/ui";
import { useAuthoredQuery } from "@angee/refine";
import { PhoneWorkspace } from "@connect/base";

import { PhoneCallDocument, TwilioClientTokenDocument } from "../documents.console";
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
 * The web phone: a compact handset and shared ledger/favorites workspace in
 * the console's right drawer over the session phone engine.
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
  const [keypad, setKeypad] = React.useState(false);
  const ledger = useAuthoredQuery(PhoneCallDocument, { externalId: state.callSid }, {
    enabled: Boolean(state.callSid), models: ["connect.CallLeg"],
    refetchInterval: state.callSid ? 3000 : false,
  });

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
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="flex flex-col gap-3 border-b border-border p-4">
        <div className="flex items-center justify-between gap-2">
          <Chip shape="pill" tone={STATUS_TONE[state.status]}>
            {t(`phone.status.${state.status}`)}
          </Chip>
          {state.recordCalls && inCall ? (
            <Chip shape="pill" tone="danger">
              {t("phone.recording")}
            </Chip>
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
              aria-label={t("phone.dialPlaceholder")}
              onKeyDown={(event) => {
                if (event.key === "Enter" && ready && dialed.trim()) void phoneEngine.connect(dialed);
              }}
              disabled={!ready}
              className="h-9 border-0 bg-transparent text-center text-base font-medium tracking-wide shadow-none focus-visible:ring-0"
            />
          )}
        </div>

        {state.message && (state.status === "error" || state.status === "unavailable") ? (
          <div className="text-center text-xs text-danger">{state.message}</div>
        ) : null}

        <Button type="button" variant="ghost" size="sm" aria-expanded={keypad} onClick={() => setKeypad(!keypad)}>
          {t("phone.keypad")}
        </Button>
        <div className={cn("grid grid-cols-3 gap-1.5", (!keypad || ringing) && "hidden")}>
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
      <PhoneWorkspace currentCallId={ledger.data?.call_legs[0]?.call?.id}
        number={dialed} canDial={ready} onDial={(number) => {
          setDialed(number);
          void phoneEngine.connect(number);
        }} />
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
