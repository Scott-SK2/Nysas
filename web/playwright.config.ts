import { existsSync } from "node:fs";

import { defineConfig } from "@playwright/test";

// Mot de passe des comptes fictifs, créés à chaque lancement dans une base dédiée. Ce n'est pas un secret.
process.env.E2E_PASSWORD ??= "E2e-Nysas-2027-demo!";
const localChromium = "/opt/pw-browsers/chromium";
const api = "http://127.0.0.1:8010";

export default defineConfig({
  testDir: "e2e",
  workers: 1, // les scénarios partagent une base et s'enchaînent
  fullyParallel: false,
  timeout: 60_000,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:3100",
    locale: "fr-BE",
    timezoneId: "Europe/Brussels",
    trace: "off",
    launchOptions: {
      ...(existsSync(localChromium) ? { executablePath: localChromium } : {}),
      // Micro factice pour la dictée : aucun vrai périphérique, aucune demande d'autorisation.
      args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
    },
  },
  webServer: [
    { command: "bash e2e/api-server.sh", url: `${api}/healthz`, reuseExistingServer: false, timeout: 120_000 },
    {
      command: "npm run build && npx next start -p 3100 -H 127.0.0.1",
      url: "http://127.0.0.1:3100/auth",
      env: { API_ORIGIN: api },
      reuseExistingServer: false,
      timeout: 300_000,
    },
  ],
});
