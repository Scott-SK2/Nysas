import * as Linking from "expo-linking";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { useSession } from "@/lib/session";
import { Button, Card, errorText, Field, Heading, Muted, Notice, Screen, T } from "@/ui/components";

/** Enrôlement MFA exigé par le rôle (dirigeant, administrateur) avant tout autre écran. */
export default function MfaScreen() {
  const { reload, signOut } = useSession();
  const [url, setUrl] = useState("");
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
  const key = /[?&]secret=([^&]+)/.exec(url)?.[1] ?? "";

  if (backup) {
    return (
      <Screen>
        <Card>
          <Heading>{t.mfa.backupTitle}</Heading>
          <T>{t.mfa.backupText}</T>
          {backup.map((item) => (
            <T key={item} selectable style={{ fontFamily: "monospace" }}>
              {item}
            </T>
          ))}
          <Button label={t.mfa.done} onPress={() => void reload()} />
        </Card>
      </Screen>
    );
  }
  return (
    <Screen>
      <Card>
        <T>{t.mobile.mfaIntro}</T>
        <Notice>{error}</Notice>
        {url ? (
          <>
            <Button kind="secondary" label={t.mobile.mfaOpen} onPress={() => void Linking.openURL(url).catch(() => setError(t.mobile.mfaNoApp))} />
            <Muted>{t.mobile.mfaKey}</Muted>
            <T selectable style={{ fontFamily: "monospace" }}>
              {key}
            </T>
            <Field label={t.mobile.mfaCode} value={code} onChangeText={setCode} keyboardType="number-pad" textContentType="oneTimeCode" maxLength={6} />
            <Button label={t.mobile.mfaVerify} disabled={busy || code.length < 6} onPress={() => void run(async () => setBackup((await unwrap(api.POST("/api/v1/auth/mfa/verify", { body: { code } }))).backup_codes))} />
          </>
        ) : (
          <Button label={t.mobile.mfaStart} disabled={busy} onPress={() => void run(async () => setUrl((await unwrap(api.POST("/api/v1/auth/mfa/enroll"))).otpauth_url))} />
        )}
        <Button kind="secondary" label={t.mobile.logout} onPress={() => void signOut()} />
      </Card>
    </Screen>
  );
}
