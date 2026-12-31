"use client";

import { useEffect, useRef, useState } from "react";

import { api, ApiError, unwrap } from "@/api/client";
import { Alert, Empty, Resource } from "@/components/states";
import { Badge, Section } from "@/components/ui";
import { useAction } from "@/components/useAction";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { isAdmin, useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

const MAX_BYTES = 25 * 1024 * 1024;
const TONES: Record<string, string> = { pending: "waiting", clean: "success", rejected: "danger" };

function size(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} Ko` : `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} Mo`;
}

/** Fichiers d'une mission. Le contenu part directement au stockage par une URL signée, pas par l'API. */
export function MissionFiles({ missionId }: { missionId: string }) {
  const { me, membership } = useSession();
  const files = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/files", { params: { path: { mission_id: missionId } } })), [missionId]);
  const { run, notice, busy } = useAction(files.reload);
  const [sending, setSending] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const reload = files.reload;
  const waiting = files.data?.results.some((file) => file.uploaded && file.scan_status === "pending") ?? false;

  useEffect(() => {
    // Tant qu'une analyse est en cours, l'état est relu régulièrement.
    if (!waiting) return;
    const timer = window.setTimeout(() => {
      void reload();
    }, 3000);
    return () => {
      window.clearTimeout(timer);
    };
  }, [waiting, reload, files.data]);

  async function upload(file: File) {
    if (file.size > MAX_BYTES) throw new ApiError(400, "VALIDATION_ERROR", t.missions.fileTooBig);
    setSending(file.name);
    try {
      const mime = file.type || "application/octet-stream";
      const reserved = await unwrap(api.POST("/api/v1/files", { body: { name: file.name, mime, size: file.size, mission_id: missionId } }));
      let sent: Response;
      try {
        sent = await fetch(reserved.upload.url, { method: reserved.upload.method, headers: reserved.upload.headers, body: file });
      } catch {
        throw new ApiError(0, "OFFLINE", "");
      }
      if (!sent.ok) throw new ApiError(sent.status, "ERROR", "");
      await unwrap(api.POST("/api/v1/files/{file_id}/complete", { params: { path: { file_id: reserved.file.id } } }));
    } finally {
      setSending("");
      if (input.current) input.current.value = "";
    }
  }

  async function download(fileId: string) {
    const link = await unwrap(api.GET("/api/v1/files/{file_id}/download", { params: { path: { file_id: fileId } } }));
    window.location.assign(link.url);
  }

  return (
    <Section title={t.missions.files}>
      {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
      <Resource query={files}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.missions.filesEmpty}</Empty>
          ) : (
            <ul className="list">
              {page.results.map((file) => (
                <li key={file.id} className="row-between">
                  <div>
                    <p>
                      {file.name} <Badge value={file.scan_status ?? "pending"} labels={t.missions.scan} tone={TONES[file.scan_status ?? "pending"]} />
                    </p>
                    <p className="muted small">{t.missions.fileBy(file.uploader_name, moment(file.created_at, me.timezone), size(file.size))}</p>
                  </div>
                  <div className="row">
                    {file.scan_status === "clean" ? (
                      <button type="button" className="button button-secondary" aria-label={`${t.missions.fileDownload} ${file.name}`} onClick={() => void run(() => download(file.id))}>
                        {t.missions.fileDownload}
                      </button>
                    ) : null}
                    {file.uploader_id === me.id || isAdmin(membership) ? (
                      <button
                        type="button"
                        className="button button-danger"
                        aria-label={`${t.missions.fileDelete} ${file.name}`}
                        disabled={busy}
                        onClick={() => {
                          if (window.confirm(t.missions.fileDeleteConfirm(file.name))) {
                            void run(() => unwrap(api.DELETE("/api/v1/files/{file_id}", { params: { path: { file_id: file.id } } })), t.missions.fileDeleted);
                          }
                        }}
                      >
                        {t.missions.fileDelete}
                      </button>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )
        }
      </Resource>
      <div className="field">
        <label htmlFor="mission-file">{t.missions.fileAdd}</label>
        <input
          id="mission-file"
          ref={input}
          type="file"
          disabled={busy}
          aria-describedby="mission-file-help"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void run(() => upload(file), t.missions.fileSent);
          }}
        />
        <p id="mission-file-help" className="muted small" aria-live="polite">
          {sending ? t.missions.fileSending(sending) : t.missions.fileHelp}
        </p>
      </div>
    </Section>
  );
}
