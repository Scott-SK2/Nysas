"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert } from "@/components/states";
import { t } from "@/i18n";

/** Lien reçu par e-mail. Sans session : un compte clôturé doit pouvoir retirer son export. */
export default function ExportPage() {
  const { token } = useParams<{ token: string }>();
  const [state, setState] = useState<"idle" | "busy" | "started" | "invalid">("idle");

  async function download() {
    setState("busy");
    try {
      const link = await unwrap(api.POST("/api/v1/me/export/{token}", { params: { path: { token } } }));
      setState("started");
      window.location.assign(link.url);
    } catch {
      setState("invalid");
    }
  }

  return (
    <main className="auth">
      <div className="card stack">
        <p className="brand">{t.app.name}</p>
        <h1>{t.exportPage.title}</h1>
        {state === "invalid" ? <Alert>{t.exportPage.invalid}</Alert> : <p>{t.exportPage.intro}</p>}
        {state === "started" ? <Alert kind="success">{t.exportPage.started}</Alert> : null}
        {state === "invalid" ? null : (
          <div>
            <button type="button" className="button" disabled={state === "busy"} onClick={() => void download()}>
              {t.exportPage.button}
            </button>
          </div>
        )}
      </div>
    </main>
  );
}
