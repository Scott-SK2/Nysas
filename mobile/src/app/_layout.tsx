import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ActivityIndicator, View } from "react-native";

import { t } from "@/i18n";
import { SessionProvider, useSession } from "@/lib/session";
import { Button, Notice, styles } from "@/ui/components";
import { color } from "@/ui/theme";

function Navigator() {
  const { me, bootError, reload } = useSession();
  if (me === undefined) {
    // Démarrage : session en cours de lecture, ou serveur injoignable.
    return (
      <View style={[styles.screen, styles.screenContent, { justifyContent: "center" }]}>
        {bootError ? (
          <>
            <Notice kind="warning">{`${t.states.offlineTitle}. ${t.mobile.apiHelp}`}</Notice>
            <Button label={t.common.retry} onPress={() => void reload()} />
          </>
        ) : (
          <ActivityIndicator accessibilityLabel={t.common.loading} color={color.accent} />
        )}
      </View>
    );
  }
  const signedIn = me !== null;
  const mfaPending = signedIn && me.mfa_required && !me.mfa_enabled;
  const header = { headerStyle: { backgroundColor: color.night }, headerTintColor: "#ffffff", headerBackTitle: t.common.back };
  return (
    <Stack screenOptions={header}>
      <Stack.Protected guard={signedIn && !mfaPending}>
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen name="missions/[id]" options={{ title: t.nav.missions }} />
        <Stack.Screen name="missions/new" options={{ title: t.mobile.newMission }} />
        <Stack.Screen name="event-new" options={{ title: t.mobile.newEvent }} />
        <Stack.Screen name="notifications" options={{ title: t.notifications.title }} />
        <Stack.Screen name="settings" options={{ title: t.settings.title }} />
      </Stack.Protected>
      <Stack.Protected guard={mfaPending}>
        <Stack.Screen name="mfa" options={{ title: t.mobile.mfaTitle }} />
      </Stack.Protected>
      <Stack.Protected guard={!signedIn}>
        <Stack.Screen name="sign-in" options={{ headerShown: false }} />
        <Stack.Screen name="invitations/[token]" options={{ title: t.mobile.invitationTitle }} />
      </Stack.Protected>
    </Stack>
  );
}

export default function RootLayout() {
  return (
    <SessionProvider>
      <StatusBar style="light" />
      <Navigator />
    </SessionProvider>
  );
}
