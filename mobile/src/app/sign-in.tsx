import { useState } from "react";
import { KeyboardAvoidingView, Platform, View } from "react-native";

import { ApiError } from "@/api/client";
import { t } from "@/i18n";
import { useSession } from "@/lib/session";
import { Button, Card, errorText, Field, Muted, Notice, Screen, T, Title } from "@/ui/components";
import { color } from "@/ui/theme";

export default function SignIn() {
  const { signIn } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [needsOtp, setNeedsOtp] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    setError("");
    try {
      await signIn(email.trim(), password, otp.trim());
    } catch (cause) {
      const failure = cause as ApiError;
      if (failure.code === "MFA_REQUIRED") {
        // Premier passage : on demande le code. Ensuite : le code saisi était faux.
        setError(needsOtp ? failure.message || t.errors.MFA_REQUIRED! : "");
        setNeedsOtp(true);
      } else setError(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: color.night }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <Screen>
        <View style={{ height: 48 }} />
        <Card>
          <T style={{ fontWeight: "700", letterSpacing: 2, color: color.night }}>{t.app.name}</T>
          <Title>{t.auth.title}</Title>
          <Notice>{error}</Notice>
          <Field label={t.auth.email} value={email} onChangeText={setEmail} autoCapitalize="none" autoCorrect={false} keyboardType="email-address" textContentType="username" autoComplete="email" />
          <Field label={t.auth.password} value={password} onChangeText={setPassword} secureTextEntry textContentType="password" autoComplete="current-password" />
          {needsOtp ? <Field label={t.mobile.otp} help={t.mobile.otpHelp} value={otp} onChangeText={setOtp} autoCapitalize="none" autoCorrect={false} textContentType="oneTimeCode" autoFocus /> : null}
          <Button label={t.auth.submit} disabled={busy || !email || !password || (needsOtp && !otp)} onPress={() => void submit()} />
          <Muted>{t.mobile.resetOnWeb}</Muted>
        </Card>
      </Screen>
    </KeyboardAvoidingView>
  );
}
