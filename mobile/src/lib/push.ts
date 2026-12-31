import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import { Platform } from "react-native";

import { api, unwrap } from "@/api/client";

export type PushState = "on" | "off" | "denied" | "unavailable";

let deviceId: string | undefined;

// Notification reçue application ouverte : affichée en bandeau. Son texte est générique (cahier 9.2).
if (Platform.OS !== "web") {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldPlaySound: false, shouldSetBadge: false, shouldShowBanner: true, shouldShowList: true }),
  });
}

function projectId(): string | undefined {
  const extra = Constants.expoConfig?.extra as { eas?: { projectId?: string } } | undefined;
  return extra?.eas?.projectId ?? Constants.easConfig?.projectId;
}

/**
 * Enregistre cet appareil auprès de l'API. `ask` : demander l'autorisation si elle n'a pas encore été donnée.
 * Sans appareil réel, sans projet Expo configuré ou dans un navigateur, le push est simplement indisponible.
 */
export async function registerPush(ask: boolean): Promise<PushState> {
  if (Platform.OS === "web" || !Device.isDevice || !projectId()) return "unavailable";
  try {
    if (Platform.OS === "android") {
      // eslint-disable-next-line import/namespace -- énumération bien exportée ; la règle ne suit pas ce ré-export
      await Notifications.setNotificationChannelAsync("default", { name: "NYSAS", importance: Notifications.AndroidImportance.DEFAULT });
    }
    let permission = await Notifications.getPermissionsAsync();
    if (!permission.granted && permission.canAskAgain && ask) permission = await Notifications.requestPermissionsAsync();
    if (!permission.granted) return permission.canAskAgain ? "off" : "denied";
    const token = (await Notifications.getExpoPushTokenAsync({ projectId: projectId() })).data;
    const device = await unwrap(api.POST("/api/v1/devices", { body: { platform: Platform.OS === "ios" ? "ios" : "android", token } }));
    deviceId = device.id;
    return "on";
  } catch {
    return "unavailable";
  }
}

/** À la déconnexion : ce téléphone ne reçoit plus les notifications du compte. */
export async function unregisterPush() {
  if (!deviceId) return;
  await api.DELETE("/api/v1/devices/{device_id}", { params: { path: { device_id: deviceId } } }).catch(() => undefined);
  deviceId = undefined;
}
