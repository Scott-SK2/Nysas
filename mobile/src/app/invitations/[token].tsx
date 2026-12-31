import { useLocalSearchParams, useRouter } from "expo-router";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { Button, Card, errorText, Field, Notice, Screen, T } from "@/ui/components";

/** Lien d'invitation ouvert dans l'application (nysas://invitations/<jeton>). */
export default function Invitation() {
  const { token } = useLocalSearchParams<{ token: string }>();
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function accept() {
    setBusy(true);
    setError("");
    try {
      await unwrap(api.POST("/api/v1/invitations/{token}/accept", { params: { path: { token } }, body: { full_name: fullName || undefined, password } }));
      setDone(true);
    } catch (cause) {
      const failure = cause as { status?: number };
      setError(failure.status === 404 || failure.status === 410 ? t.auth.invitationInvalid : errorText(cause));
    }
    setBusy(false);
  }

  return (
    <Screen>
      <Card>
        {done ? (
          <>
            <Notice kind="success">{t.auth.invitationDone}</Notice>
            <Button label={t.auth.toLogin} onPress={() => router.replace("/sign-in")} />
          </>
        ) : (
          <>
            <T>{t.mobile.invitationIntro}</T>
            <Notice>{error}</Notice>
            <Field label={t.auth.fullName} value={fullName} onChangeText={setFullName} autoComplete="name" />
            <Field label={t.auth.password} help={t.auth.passwordHelp} value={password} onChangeText={setPassword} secureTextEntry autoComplete="new-password" />
            <Button label={t.auth.invitationSubmit} disabled={busy || password.length < 12} onPress={() => void accept()} />
          </>
        )}
      </Card>
    </Screen>
  );
}
