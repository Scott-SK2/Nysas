import { Tabs } from "expo-router";

import { t } from "@/i18n";
import { useUser } from "@/lib/session";
import { color } from "@/ui/theme";

export default function TabsLayout() {
  const { membership } = useUser();
  const assistant = Boolean(membership?.can_use_assistant);
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: color.night },
        headerTintColor: "#ffffff",
        tabBarActiveTintColor: color.accent,
        tabBarInactiveTintColor: color.muted,
        // Onglets en texte seul : le libellé occupe toute la largeur de l'onglet, sans être coupé.
        tabBarIcon: () => null,
        tabBarIconStyle: { display: "none" },
        tabBarLabelStyle: { fontSize: 12, fontWeight: "600", marginLeft: 0, marginStart: 0 },
        tabBarLabelPosition: "below-icon",
        tabBarItemStyle: { justifyContent: "center", paddingHorizontal: 0 },
        tabBarAllowFontScaling: true,
      }}
    >
      <Tabs.Screen name="index" options={{ href: null, title: t.app.name }} />
      {/* Le dirigeant arrive sur l'assistant ; le collaborateur et le prestataire sur leurs demandes (cahier 10). */}
      <Tabs.Screen name="assistant" options={{ title: t.mobile.tabs.assistant, href: assistant ? "/assistant" : null }} />
      <Tabs.Screen name="requests" options={{ title: t.mobile.tabs.requests, href: assistant ? null : "/requests" }} />
      <Tabs.Screen name="today" options={{ title: t.mobile.tabs.today }} />
      <Tabs.Screen name="agenda" options={{ title: t.mobile.tabs.agenda }} />
      <Tabs.Screen name="missions" options={{ title: t.mobile.tabs.missions }} />
      <Tabs.Screen name="more" options={{ title: t.mobile.tabs.more }} />
    </Tabs>
  );
}
