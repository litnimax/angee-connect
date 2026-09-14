import * as React from "react";
import { Button, Glyph, Input, useAuthoredResourceMutation } from "@angee/ui";

import { TwilioClientTokenDocument } from "../documents.console";
import { useTwilioT } from "../i18n";
import { phoneEngine, type PhoneToken } from "./engine";
import { usePhone } from "./usePhone";

const KEYPAD = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"] as const;

/**
 * The web phone — a right-edge console drawer over the session phone engine.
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

  const inCall = state.status === "active";
  const ringing = state.status === "incoming";

  const press = (key: string): void => {
    if (inCall) {
      phoneEngine.sendDigits(key);
      return;
    }
    setDialed((value) => value + key);
  };

  const call = (): void => {
    void phoneEngine.connect(dialed);
  };

  return (
    <div className="flex w-72 flex-col gap-3 p-3">
      <div className="flex items-center justify-between text-sm text-fg-muted">
        <span>{t(`phone.status.${state.status}`)}</span>
        {state.recordCalls && inCall ? (
          <span className="text-danger">{t("phone.recording")}</span>
        ) : null}
      </div>
      {state.identity ? (
        <div className="truncate text-xs text-fg-muted">{state.identity}</div>
      ) : null}
      {state.message ? <div className="text-sm text-danger">{state.message}</div> : null}

      {ringing ? (
        <div className="flex flex-col gap-2">
          <div className="text-sm">{t("phone.incomingFrom")}</div>
          <div className="truncate font-medium">{state.peer}</div>
          <div className="flex gap-2">
            <Button type="button" onClick={() => phoneEngine.accept()}>
              <Glyph decorative name="twilio-phone" className="size-4" />
              {t("phone.accept")}
            </Button>
            <Button type="button" variant="ghost" onClick={() => phoneEngine.reject()}>
              {t("phone.reject")}
            </Button>
          </div>
        </div>
      ) : null}

      {inCall ? (
        <div className="flex flex-col gap-2">
          <div className="truncate font-medium">{state.peer}</div>
          <div className="flex gap-2">
            <Button type="button" variant="ghost" onClick={() => phoneEngine.toggleMute()}>
              {state.muted ? t("phone.unmute") : t("phone.mute")}
            </Button>
            <Button type="button" variant="ghost" onClick={() => phoneEngine.hangup()}>
              {t("phone.hangup")}
            </Button>
          </div>
        </div>
      ) : null}

      {!ringing && !inCall ? (
        <div className="flex gap-2">
          <Input
            value={dialed}
            onChange={(event) => setDialed(event.target.value)}
            placeholder={t("phone.dialPlaceholder")}
            disabled={state.status !== "ready"}
          />
          <Button type="button" onClick={call} disabled={state.status !== "ready" || dialed.trim() === ""}>
            {t("phone.call")}
          </Button>
        </div>
      ) : null}

      <div className="grid grid-cols-3 gap-1">
        {KEYPAD.map((key) => (
          <Button
            key={key}
            type="button"
            variant="ghost"
            disabled={!inCall && state.status !== "ready"}
            onClick={() => press(key)}
          >
            {key}
          </Button>
        ))}
      </div>
    </div>
  );
}
