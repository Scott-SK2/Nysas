import { readFile } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

/**
 * Lots S2 (pièces jointes), S4 (dictée, préférences) et S5 (export, suppression de compte), sur le web.
 * Stockage local, faux antivirus (il ne connaît que le fichier de test EICAR) et transcription de démonstration.
 */

const PASSWORD = process.env.E2E_PASSWORD!;
const PDF = Buffer.from("%PDF-1.7\n" + "contenu de test ".repeat(50));
// Fichier de test antivirus standard, assemblé ici pour qu'aucun antivirus ne bloque le dépôt lui-même.
const EICAR = ["X5O!P%@AP[4\\PZX54(P^)7CC)7}$", "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"].join("");

async function login(page: Page, email: string) {
  await page.context().clearCookies();
  await page.goto("/auth");
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(PASSWORD);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("navigation", { name: "Navigation principale" })).toBeVisible();
}

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" | ")}`)).toEqual([]);
}

test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw new Error(`Exception dans la page : ${error.message}`);
  });
});

test("fichiers d'une mission : dépôt, analyse, téléchargement, refus, suppression", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  const missionId = await page.evaluate(async () => {
    const csrf = decodeURIComponent(document.cookie.split("; ").find((row) => row.startsWith("nysas_csrf="))!.slice(11));
    const me = await (await fetch("/api/v1/me")).json();
    const created = await fetch("/api/v1/missions", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ organization_id: me.memberships[0].organization_id, title: "Mission avec fichiers" }),
    });
    return (await created.json()).id as string;
  });
  await page.goto(`/missions/${missionId}`);
  await expect(page.getByText("Aucun fichier.")).toBeVisible();

  const input = page.getByLabel("Ajouter un fichier");
  await input.setInputFiles({ name: "brief.pdf", mimeType: "application/pdf", buffer: PDF });
  await expect(page.getByText("Fichier envoyé. Il sera téléchargeable après l'analyse de sécurité.")).toBeVisible();
  const line = page.getByRole("listitem").filter({ hasText: "brief.pdf" });
  await expect(line.getByText("Vérifié")).toBeVisible();
  await expect(line).toContainText("Dominique Dirigeant");
  await expectAccessible(page);

  const [download] = await Promise.all([page.waitForEvent("download"), line.getByRole("button", { name: "Télécharger brief.pdf" }).click()]);
  expect(download.suggestedFilename()).toBe("brief.pdf");
  expect((await readFile(await download.path())).equals(PDF)).toBe(true);

  // Un fichier infecté est refusé : pas de téléchargement possible.
  // Le fichier de test EICAR seul, tel que ClamAV le reconnaît (E2E_FILE_SCANNER=clamd) comme le faux antivirus.
  await input.setInputFiles({ name: "piege.txt", mimeType: "text/plain", buffer: Buffer.from(EICAR) });
  const infected = page.getByRole("listitem").filter({ hasText: "piege.txt" });
  await expect(infected.getByText("Refusé")).toBeVisible();
  await expect(infected.getByRole("button", { name: /Télécharger/ })).toHaveCount(0);

  // Un exécutable renommé en PDF est écarté : le type est vérifié sur le contenu.
  await input.setInputFiles({ name: "faux.pdf", mimeType: "application/pdf", buffer: Buffer.from("MZ\u0090\u0000" + "x".repeat(200), "latin1") });
  await expect(page.getByRole("alert").filter({ hasText: "ne correspond pas au type" })).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "faux.pdf" })).toHaveCount(0);

  page.once("dialog", (dialog) => void dialog.accept());
  await line.getByRole("button", { name: "Supprimer brief.pdf" }).click();
  await expect(page.getByText("Fichier supprimé.")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "brief.pdf" })).toHaveCount(0);

  // Scott n'est pas sollicité sur cette mission : il ne la voit pas, ses fichiers non plus.
  await login(page, "scott@demo.test");
  await page.goto(`/missions/${missionId}`);
  await expect(page.getByText("Mission avec fichiers")).toHaveCount(0);
});

test("dictée : le texte transcrit arrive dans le champ, à relire avant l'envoi", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  await page.goto("/assistant");
  await page.getByRole("button", { name: "Dicter" }).click();
  const stop = page.getByRole("button", { name: /Arrêter/ });
  await expect(stop).toBeVisible();
  await page.waitForTimeout(1200);
  await stop.click();
  await expect(page.getByText("Texte ajouté. Relisez-le avant d'envoyer.")).toBeVisible();
  await expect(page.getByLabel("Votre demande")).toHaveValue(/J'ai une conférence le 20 mai 2027/);
  // Rien n'est parti tout seul : la conversation est toujours vide.
  await expect(page.getByText("Ce que je vais faire")).toHaveCount(0);
  await expectAccessible(page);
});

test("préférences de notification, plage silencieuse et demande d'export", async ({ page }) => {
  await login(page, "collab@demo.test");
  await page.goto("/settings");
  const push = page.getByRole("group", { name: "Notification sur le téléphone" });
  const email = page.getByRole("group", { name: "E-mail" });
  await expect(push.getByLabel("Demandes de mission")).toBeChecked(); // défaut : push seul
  await expect(email.getByLabel("Demandes de mission")).not.toBeChecked();
  await email.getByLabel("Demandes de mission").check();
  await push.getByLabel("Suivi des missions").uncheck();
  await page.getByLabel("Activer une plage silencieuse").check();
  await page.getByLabel("Début").fill("21:30");
  const section = page.locator("section").filter({ has: page.getByRole("heading", { name: "Notifications" }) });
  await section.getByRole("button", { name: "Enregistrer" }).click();
  await expect(section.getByText("Enregistré.")).toBeVisible();
  await expectAccessible(page);

  await page.reload();
  await expect(email.getByLabel("Demandes de mission")).toBeChecked();
  await expect(push.getByLabel("Suivi des missions")).not.toBeChecked();
  await expect(page.getByLabel("Début")).toHaveValue("21:30");
  await expect(page.getByLabel("Fin", { exact: true })).toHaveValue("07:00");

  await page.getByRole("button", { name: "Demander un export" }).click();
  await expect(page.getByText("Demande enregistrée. Le lien arrivera à collab@demo.test dans quelques minutes.")).toBeVisible();
});

test("un lien d'export invalide le dit clairement", async ({ page }) => {
  await page.goto("/export/jeton-invente");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Télécharger mon export" }).click();
  await expect(page.getByText("Ce lien n'est plus valable.")).toBeVisible();
});

test("suppression de compte : le propriétaire doit d'abord céder l'espace, un membre part tout de suite", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  await page.goto("/settings");
  await expect(page.getByText(/Vous êtes propriétaire de l'espace client/)).toBeVisible();
  await expect(page.getByLabel("Nouveau propriétaire").getByRole("option", { name: "Alex Admin" })).toBeAttached();
  await expect(page.getByRole("button", { name: "Supprimer mon compte" })).toHaveCount(0);

  await login(page, "cadreur@demo.test");
  await page.goto("/settings");
  await page.getByRole("button", { name: "Supprimer mon compte" }).click();
  await page.getByLabel("Votre mot de passe").fill("pas-le-bon");
  await page.getByRole("button", { name: "Confirmer la suppression" }).click();
  await expect(page.getByText("Mot de passe incorrect.")).toBeVisible();
  await expectAccessible(page);
  await page.getByLabel("Votre mot de passe").fill(PASSWORD);
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Confirmer la suppression" }).click();
  await expect(page).toHaveURL(/\/auth$/);
  // Le compte est fermé : la connexion est refusée.
  await page.getByLabel("Adresse e-mail").fill("cadreur@demo.test");
  await page.getByLabel("Mot de passe").fill(PASSWORD);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByText("Identifiants invalides.")).toBeVisible();
});
