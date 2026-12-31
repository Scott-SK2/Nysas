"use client";

import QRCode from "qrcode";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert, errorText } from "@/components/states";
import { Field } from "@/components/ui";
import { t } from "@/i18n";

/** Enrôlement TOTP : code QR, vérification, puis codes de secours affichés une seule fois. */
export function MfaSetup({ onDone }: { onDone: () => void }) {
  const [enrollment, setEnrollment] = useState<{ qr: string; key: string }>();
  const [code, setCode] = useState("");
  const [backup, setBackup] = useState<string[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (cause) {
      setError(errorText(cause));
    }
    setBusy(false);
  }

  const start = () =>
    run(async () => {
      const { otpauth_url } = await unwrap(api.POST("/api/v1/auth/mfa/enroll"));
      setEnrollment({
        qr: await QRCode.toDataURL(otpauth_url, { margin: 1, width: 220 }),
        key: new URL(otpauth_url).searchParams.get("secret") ?? "",
      });
    });

  const verify = (event: React.FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const result = await unwrap(api.POST("/api/v1/auth/mfa/verify", { body: { code } }));
      setBackup(result.backup_codes);
    });
  };

  if (backup) {
    return (
      <div className="stack">
        <h2>{t.mfa.backupTitle}</h2>
        <p>{t.mfa.backupText}</p>
        <ul className="codes">
          {backup.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <button type="button" className="button" onClick={onDone}>
          {t.mfa.done}
        </button>
      </div>
    );
  }
  if (!enrollment) {
    return (
      <div className="stack">
        <Alert>{error}</Alert>
        <button type="button" className="button" disabled={busy} onClick={() => void start()}>
          {t.mfa.start}
        </button>
      </div>
    );
  }
  return (
    <form className="stack" onSubmit={verify}>
      <p>{t.mfa.scan}</p>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={enrollment.qr} alt={t.mfa.qrAlt} width={220} height={220} />
      <p>
        {t.mfa.key} : <code>{enrollment.key}</code>
      </p>
      <Alert>{error}</Alert>
      <Field label={t.mfa.code}>
        {(props) => (
          <input {...props} type="text" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required value={code} onChange={(e) => setCode(e.target.value)} />
        )}
      </Field>
      <button type="submit" className="button" disabled={busy}>
        {t.mfa.verify}
      </button>
    </form>
  );
}
