import * as React from "react";
import { PreviewPane, type WidgetDefinition, type WidgetRenderProps } from "@angee/ui";

/** Adapt the authorized recording URL to storage's shared audio preview. */
function RecordingAudio({ value }: WidgetRenderProps): React.ReactElement {
  if (typeof value !== "string" || !value) return <span>-</span>;
  return <PreviewPane file={{ url: value, name: "recording.wav", mime: "audio/wav" }} />;
}

export const recordingAudioWidget: WidgetDefinition = { read: RecordingAudio };
