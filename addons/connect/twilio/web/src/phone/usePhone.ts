import * as React from "react";

import { phoneEngine, type PhoneState } from "./engine";

/** Subscribe to the session phone engine's state snapshots. */
export function usePhone(): PhoneState {
  return React.useSyncExternalStore(phoneEngine.subscribe, phoneEngine.getState, phoneEngine.getState);
}
