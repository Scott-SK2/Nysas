import * as SecureStore from "expo-secure-store";

/** Jeton de renouvellement dans le stockage sécurisé de l'appareil (Keychain, Keystore) — cahier 7.1. */
const KEY = "nysas.refresh";

export const tokenStore = {
  read: () => SecureStore.getItemAsync(KEY),
  write: (value: string) => SecureStore.setItemAsync(KEY, value, { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY }),
  clear: () => SecureStore.deleteItemAsync(KEY),
};
