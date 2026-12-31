import { existsSync } from "node:fs";

import { defineConfig } from "@playwright/test";

// L'application mobile est exportée pour navigateur (react-native-web) et pilotée en taille téléphone, contre
// la vraie API. Cela vérifie les écrans, la session par jetons et les parcours ; pas le rendu natif iOS/Android.
process.env.E2E_PASSWORD ??= "E2e-Nysas-2027-demo!";
const localChromium = "/opt/pw-browsers/chromium";
const api = "http://127.0.0.1:8010";
const app = "http://127.0.0.1:3200";

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  fullyParallel: false,
  timeout: 60_000,
  reporter: [["list"]],
  use: {
    baseURL: app,
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    locale: "fr-BE",
    timezoneId: "Europe/Brussels",
    trace: "off",
    launchOptions: {
      ...(existsSync(localChromium) ? { executablePath: localChromium } : {}),
      args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
    },
  },
  webServer: [
    { command: "bash ../web/e2e/api-server.sh", url: `${api}/healthz`, env: { E2E_WEB_ORIGIN: app }, reuseExistingServer: false, timeout: 120_000 },
    {
      command: "npx expo export --platform web && node e2e/serve.mjs",
      url: app,
      env: { EXPO_PUBLIC_API_URL: api, CI: "1" },
      reuseExistingServer: false,
      timeout: 300_000,
    },
  ],
});
