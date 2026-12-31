"use client";

import Link from "next/link";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert, errorText } from "@/components/states";
import { Field } from "@/components/ui";
import { t } from "@/i18n";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [needsOtp, setNeedsOtp] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await unwrap(api.POST("/api/v1/auth/token", { body: { email, password, otp: otp || undefined, use_cookies: true } }));
      const next = new URLSearchParams(window.location.search).get("next");
      // Uniquement un chemin interne : pas de redirection vers un autre site.
      window.location.assign(next && next.startsWith("/") && !next.startsWith("//") ? next : "/");
    } catch (cause) {
      const code = (cause as { code?: string }).code;
      if (code === "MFA_REQUIRED" && !needsOtp) {
        setNeedsOtp(true);
      } else {
        setError(errorText(cause));
      }
      setBusy(false);
    }
  }

  return (
    <main className="auth">
      <form className="card stack" onSubmit={submit}>
        <p className="brand">{t.app.name}</p>
        <h1>{t.auth.title}</h1>
        <Alert>{error}</Alert>
        <Field label={t.auth.email}>
          {(props) => <input {...props} type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />}
        </Field>
        <Field label={t.auth.password}>
          {(props) => (
            <input {...props} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
        </Field>
        {needsOtp ? (
          <Field label={t.auth.otp} help={t.auth.otpHelp}>
            {(props) => (
              <input {...props} type="text" inputMode="numeric" autoComplete="one-time-code" required autoFocus value={otp} onChange={(e) => setOtp(e.target.value)} />
            )}
          </Field>
        ) : null}
        <button type="submit" className="button" disabled={busy}>
          {t.auth.submit}
        </button>
        <p>
          <Link href="/auth/reset">{t.auth.forgot}</Link>
        </p>
      </form>
    </main>
  );
}
