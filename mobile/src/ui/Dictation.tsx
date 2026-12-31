import { AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder, useAudioRecorderState } from "expo-audio";
import { useEffect, useState } from "react";
import { Platform } from "react-native";

import { API_URL, authFetch, toApiError } from "@/api/client";
import { t } from "@/i18n";

import { Button, errorText, Muted } from "./components";

const MAX_SECONDS = 60;

async function transcribe(organizationId: string, uri: string): Promise<string> {
  const body = new FormData();
  body.append("organization_id", organizationId);
  if (Platform.OS === "web") {
    body.append("audio", await (await fetch(uri)).blob(), "dictee.webm");
  } else {
    // Sur iOS et Android, un fichier s'envoie par son adresse locale.
    body.append("audio", { uri, name: "dictee.m4a", type: "audio/m4a" } as unknown as Blob);
  }
  const response = await authFetch(`${API_URL}/api/v1/assistant/transcriptions`, { method: "POST", body });
  const data: unknown = await response.json().catch(() => ({}));
  if (!response.ok) throw toApiError(response.status, data);
  return (data as { text?: string }).text ?? "";
}

/** Dictée (US-16) : 60 secondes au plus ; le texte revient dans le champ, à relire avant l'envoi. */
export function Dictation({ organizationId, disabled, onText }: { organizationId: string; disabled?: boolean; onText: (text: string) => void }) {
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const state = useAudioRecorderState(recorder, 250);
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState("");
  const seconds = Math.floor(state.durationMillis / 1000);

  async function start() {
    setMessage("");
    const permission = await AudioModule.requestRecordingPermissionsAsync();
    if (!permission.granted) {
      setMessage(t.assistant.micDenied);
      return;
    }
    await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: true });
    await recorder.prepareToRecordAsync();
    recorder.record();
  }

  async function stop() {
    setSending(true);
    try {
      await recorder.stop();
      await setAudioModeAsync({ allowsRecording: false });
      const text = recorder.uri ? await transcribe(organizationId, recorder.uri) : "";
      if (text) onText(text);
      setMessage(text ? t.assistant.micDone : t.assistant.micEmpty);
    } catch (cause) {
      setMessage(errorText(cause));
    }
    setSending(false);
  }

  useEffect(() => {
    if (state.isRecording && seconds >= MAX_SECONDS - 1) void stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seconds, state.isRecording]);

  return (
    <>
      <Button
        kind={state.isRecording ? "danger" : "secondary"}
        label={state.isRecording ? t.assistant.micStop(seconds, MAX_SECONDS) : sending ? t.assistant.micSending : t.assistant.micStart}
        disabled={disabled || sending}
        onPress={() => void (state.isRecording ? stop() : start().catch(() => setMessage(t.assistant.micDenied)))}
      />
      {message ? <Muted accessibilityLiveRegion="polite">{message}</Muted> : null}
    </>
  );
}
