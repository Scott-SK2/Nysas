"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert, errorText } from "@/components/states";
import { Field } from "@/components/ui";
import { t } from "@/i18n";

export default function InvitationPage() {
  const { token } = useParams<{ token: string }>();
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await unwrap(
        api.POST("/api/v1/invitations/{token}/accept", { params: { path: { token } }, body: { full_name: fullName, password } }),
      );
      setDone(true);
    } catch (cause) {
      setError((cause as { status?: number }).status === 404 ? t.auth.invitationInvalid : errorText(cause));
    }
    setBusy(false);
  }

  return (
    <main className="auth">
      <form className="card stack" onSubmit={submit}>
        <p className="brand">{t.app.name}</p>
        <h1>{t.auth.invitationTitle}</h1>
        {done ? (
          <Alert kind="success">{t.auth.invitationDone}</Alert>
        ) : (
          <>
            <p>{t.auth.invitationIntro}</p>
            <Alert>{error}</Alert>
            <Field label={t.auth.fullName}>
              {(props) => <input {...props} type="text" autoComplete="name" required value={fullName} onChange={(e) => setFullName(e.target.value)} />}
            </Field>
            <Field label={t.auth.password} help={t.auth.passwordHelp}>
              {(props) => (
                <input {...props} type="password" autoComplete="new-password" minLength={12} required value={password} onChange={(e) => setPassword(e.target.value)} />
              )}
            </Field>
            <button type="submit" className="button" disabled={busy}>
              {t.auth.invitationSubmit}
            </button>
          </>
        )}
        <p>
          <Link href="/auth">{t.auth.toLogin}</Link>
        </p>
      </form>
    </main>
  );
}
