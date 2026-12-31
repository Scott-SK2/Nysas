"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert, errorText } from "@/components/states";
import { Field } from "@/components/ui";
import { t } from "@/i18n";

/** Sans jeton : demande du lien. Avec ?token= (lien reçu par e-mail) : choix du nouveau mot de passe. */
export default function ResetPage() {
  const [token, setToken] = useState<string | null>();
  const [value, setValue] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setToken(new URLSearchParams(window.location.search).get("token"));
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (token) await unwrap(api.POST("/api/v1/auth/password/confirm", { body: { token, password: value } }));
      else await unwrap(api.POST("/api/v1/auth/password/reset", { body: { email: value } }));
      setDone(true);
    } catch (cause) {
      const failure = cause as { code?: string; fields?: Record<string, unknown> };
      setError(token && failure.code === "VALIDATION_ERROR" && !failure.fields?.password ? t.auth.resetInvalid : errorText(cause));
    }
    setBusy(false);
  }

  if (token === undefined) return <main className="auth" />;
  return (
    <main className="auth">
      <form className="card stack" onSubmit={submit}>
        <p className="brand">{t.app.name}</p>
        <h1>{t.auth.resetTitle}</h1>
        {done ? (
          <Alert kind="success">{token ? t.auth.resetDone : t.auth.resetSent}</Alert>
        ) : (
          <>
            <Alert>{error}</Alert>
            {token ? (
              <Field label={t.auth.newPassword} help={t.auth.passwordHelp}>
                {(props) => (
                  <input {...props} type="password" autoComplete="new-password" minLength={12} required value={value} onChange={(e) => setValue(e.target.value)} />
                )}
              </Field>
            ) : (
              <>
                <p>{t.auth.resetIntro}</p>
                <Field label={t.auth.email}>
                  {(props) => <input {...props} type="email" autoComplete="username" required value={value} onChange={(e) => setValue(e.target.value)} />}
                </Field>
              </>
            )}
            <button type="submit" className="button" disabled={busy}>
              {token ? t.auth.resetConfirm : t.auth.resetSubmit}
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
