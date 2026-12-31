"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { errorText } from "@/components/states";
import { t } from "@/i18n";

const MAX_SECONDS = 60;
const FORMATS = ["audio/webm", "audio/mp4"];

function cookie(name: string): string {
  const found = document.cookie.split("; ").find((row) => row.startsWith(`${name}=`));
  return found ? decodeURIComponent(found.slice(name.length + 1)) : "";
}

async function transcribe(organizationId: string, audio: Blob): Promise<string> {
  const body = new FormData();
  body.set("organization_id", organizationId);
  body.set("audio", audio, audio.type.includes("mp4") ? "dictee.m4a" : "dictee.webm");
  let response: Response;
  try {
    response = await fetch("/api/v1/assistant/transcriptions", { method: "POST", body, credentials: "same-origin", headers: { "X-CSRF-Token": cookie("nysas_csrf") } });
  } catch {
    throw new ApiError(0, "OFFLINE", "");
  }
  const data = (await response.json().catch(() => ({}))) as { text?: string; error?: { code?: string; message?: string; fields?: Record<string, unknown> } };
  if (!response.ok) throw new ApiError(response.status, data.error?.code ?? "ERROR", data.error?.message ?? "", data.error?.fields ?? {});
  return data.text ?? "";
}

/** Dictée (US-16) : enregistre 60 secondes au plus, puis rend un texte à corriger avant l'envoi. */
export function Dictation({ organizationId, disabled, onText }: { organizationId: string; disabled?: boolean; onText: (text: string) => void }) {
  const [state, setState] = useState<"idle" | "recording" | "sending">("idle");
  const [seconds, setSeconds] = useState(0);
  const [message, setMessage] = useState("");
  const [supported, setSupported] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const timer = useRef(0);

  useEffect(() => {
    setSupported(typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia));
    return () => {
      window.clearInterval(timer.current);
      recorder.current?.stream.getTracks().forEach((track) => track.stop());
    };
  }, []);

  async function start() {
    setMessage("");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setMessage(t.assistant.micDenied);
      return;
    }
    const mimeType = FORMATS.find((format) => MediaRecorder.isTypeSupported(format));
    const instance = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const chunks: Blob[] = [];
    instance.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data);
    };
    instance.onstop = () => {
      window.clearInterval(timer.current);
      stream.getTracks().forEach((track) => track.stop());
      setState("sending");
      const audio = new Blob(chunks, { type: (instance.mimeType || mimeType || "audio/webm").split(";")[0] });
      transcribe(organizationId, audio)
        .then((text) => {
          if (text) onText(text);
          setMessage(text ? t.assistant.micDone : t.assistant.micEmpty);
        })
        .catch((cause: unknown) => {
          setMessage(errorText(cause));
        })
        .finally(() => {
          setState("idle");
        });
    };
    recorder.current = instance;
    instance.start();
    setSeconds(0);
    setState("recording");
    const began = Date.now();
    timer.current = window.setInterval(() => {
      const elapsed = Math.floor((Date.now() - began) / 1000);
      setSeconds(elapsed);
      if (elapsed >= MAX_SECONDS - 1 && instance.state === "recording") instance.stop();
    }, 250);
  }

  if (!supported) return null;
  return (
    <>
      <button
        type="button"
        className={`button ${state === "recording" ? "button-danger" : "button-secondary"}`}
        disabled={disabled || state === "sending"}
        aria-pressed={state === "recording"}
        onClick={() => {
          if (state === "recording") recorder.current?.stop();
          else void start();
        }}
      >
        {state === "recording" ? t.assistant.micStop(seconds, MAX_SECONDS) : state === "sending" ? t.assistant.micSending : t.assistant.micStart}
      </button>
      <span className="muted small" role="status">
        {message}
      </span>
    </>
  );
}
