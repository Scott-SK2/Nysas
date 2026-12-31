import { expect, type Page, test } from "@playwright/test";

/**
 * Scénario de référence (cahier 2.1) sur l'application mobile, avec et sans IA.
 * Assistant et transcription de démonstration : ces tests vérifient l'interface et l'enchaînement.
 */

const PASSWORD = process.env.E2E_PASSWORD!;

async function login(page: Page, email: string) {
  await page.goto("/");
  await page.evaluate(() => window.sessionStorage.clear());
  await page.goto("/");
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(PASSWORD);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("tab", { name: "Aujourd'hui" })).toBeVisible();
}

test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw new Error(`Exception dans la page : ${error.message}`);
  });
});

test("connexion : mauvais mot de passe refusé, jeton de renouvellement à rotation", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Adresse e-mail").fill("dirigeant@demo.test");
  await page.getByLabel("Mot de passe").fill("mauvais-mot-de-passe");
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByText("Identifiants invalides.")).toBeVisible();

  await login(page, "dirigeant@demo.test");
  await expect(page).toHaveURL(/\/assistant$/); // le dirigeant arrive sur l'assistant
  const first = await page.evaluate(() => window.sessionStorage.getItem("nysas.refresh"));
  expect(first).toMatch(/^eyJ/);
  // Rechargement : le jeton d'accès (en mémoire) est perdu, la session reprend par renouvellement.
  await page.reload();
  await expect(page.getByRole("tab", { name: "Aujourd'hui" })).toBeVisible();
  const second = await page.evaluate(() => window.sessionStorage.getItem("nysas.refresh"));
  expect(second).toMatch(/^eyJ/);
  expect(second).not.toBe(first); // rotation : l'ancien jeton ne sert plus
});

test("captation avec IA et dictée, puis Scott accepte depuis ses demandes", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  await expect(page.getByText(/est une intelligence artificielle/)).toBeVisible();

  // Dictée : le texte arrive dans le champ, rien n'est envoyé tout seul.
  await page.getByRole("button", { name: "Dicter" }).click();
  const stop = page.getByRole("button", { name: /Arrêter/ });
  await expect(stop).toBeVisible();
  await page.waitForTimeout(1200);
  await stop.click();
  const input = page.getByLabel("Votre demande");
  await expect(input).toHaveValue(/J'ai une conférence le 20 mai 2027/);
  await expect(page.getByText("Ce que je vais faire", { exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByText("Jusqu'à quelle heure dure-t-il ?")).toBeVisible();
  await input.fill("jusqu'à 17h");
  await page.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByText("Ce que je vais faire", { exact: true })).toBeVisible();
  await expect(page.getByText(/Mission « Captation : conférence », demandée à l'équipe Genius Harmony\./)).toBeVisible();
  await expect(page.getByText("En attente de confirmation")).toBeVisible();
  await page.getByRole("button", { name: "Confirmer" }).click();
  await expect(page.getByText("Exécutée").first()).toBeVisible();
  await expect(page.getByText("En attente de confirmation")).toHaveCount(0);

  // L'événement est dans « Aujourd'hui » ou l'agenda selon la date ; la mission est dans la liste.
  await page.getByRole("tab", { name: "Missions" }).click();
  const mission = page.getByRole("link", { name: /Captation|conférence/i }).first();
  await expect(mission).toBeVisible();

  // Scott (prestataire) arrive sur ses demandes et accepte en un geste.
  await login(page, "scott@demo.test");
  await expect(page).toHaveURL(/\/requests$/);
  await expect(page.getByRole("tab", { name: "Assistant" })).toHaveCount(0);
  await page.getByRole("button", { name: /^Accepter/ }).first().click();
  await expect(page.getByText("Demande acceptée.")).toBeVisible();
  await expect(page.getByText("Aucune demande en attente. Vous êtes à jour.")).toBeVisible();
});

test("captation sans IA : événement et mission par formulaire, refus motivé de Scott", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  await page.getByRole("tab", { name: "Agenda" }).click();
  await page.getByRole("button", { name: "Nouvel événement" }).click();
  await page.getByLabel("Titre").fill("Salon mobile");
  await page.getByLabel("Début").fill("pas une date");
  await page.getByLabel("Fin", { exact: true }).fill("2027-06-10 17:00");
  await page.getByRole("button", { name: "Créer" }).click();
  await expect(page.getByText(/Date invalide/)).toBeVisible();
  await page.getByLabel("Début").fill("2027-06-10 14:00");
  await page.getByLabel("Lieu").fill("Namur");
  await page.getByRole("button", { name: "Créer" }).click();
  await expect(page.getByText("Événement créé.")).toBeVisible();
  await page.getByRole("button", { name: "Fermer" }).click();

  await page.getByRole("tab", { name: "Missions" }).click();
  await page.getByRole("button", { name: "Nouvelle mission" }).click();
  await page.getByLabel("Titre").fill("Photos du salon mobile");
  await page.getByLabel("Brief").fill("Couvrir le stand toute la journée.");
  await page.getByRole("radio", { name: "Genius Harmony", exact: true }).click();
  await page.getByRole("button", { name: "Envoyer la demande" }).click();
  await expect(page.getByRole("heading", { name: "Photos du salon mobile" })).toBeVisible();
  // Les écrans précédents restent dans la page, masqués : on ne regarde que ce qui est visible.
  await expect(page.getByText("En attente de réponse").filter({ visible: true }).first()).toBeVisible();

  // Commentaire et sous-tâche depuis le détail.
  await page.getByLabel("Nouvelle sous-tâche").fill("Charger les batteries");
  await page.getByRole("button", { name: "Ajouter" }).click();
  await expect(page.getByRole("switch", { name: "Charger les batteries" })).toBeVisible();
  await page.getByLabel("Votre commentaire").fill("Merci de confirmer vite.");
  await page.getByRole("button", { name: "Envoyer", exact: true }).click();
  await expect(page.getByText("Merci de confirmer vite.")).toBeVisible();

  await login(page, "scott@demo.test");
  const card = page.getByLabel("Photos du salon mobile").first();
  await card.getByRole("button", { name: "Refuser" }).click();
  await card.getByLabel("Motif du refus").fill("Déjà pris ce jour-là.");
  await card.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByText("Demande refusée.")).toBeVisible();

  // Le dirigeant voit le refus, distinct d'un retard ou d'une absence de réponse (US-08).
  await login(page, "dirigeant@demo.test");
  await page.getByRole("tab", { name: "Missions" }).click();
  await page.getByRole("link", { name: "Photos du salon mobile" }).click();
  await expect(page.getByText("Déjà pris ce jour-là.")).toBeVisible();
});

test("paramètres, notifications et déconnexion", async ({ page }) => {
  await login(page, "collab@demo.test");
  await page.getByRole("tab", { name: "Plus" }).click();
  await page.getByRole("button", { name: "Paramètres" }).click();
  const email = page.getByRole("switch", { name: "E-mail : Demandes de mission" });
  await expect(email).not.toBeChecked();
  await email.click();
  await page.getByRole("button", { name: "Enregistrer" }).last().click();
  await expect(page.getByText("Enregistré.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("switch", { name: "E-mail : Demandes de mission" })).toBeChecked();
  await expect(page.getByText("Les notifications ne sont pas disponibles dans cette version de l'application.")).toBeVisible();

  await page.goBack();
  await page.getByRole("tab", { name: "Plus" }).click();
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  expect(await page.evaluate(() => window.sessionStorage.getItem("nysas.refresh"))).toBeNull();
  // Une adresse protégée ramène à la connexion.
  await page.goto("/missions");
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
});
