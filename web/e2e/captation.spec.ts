import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

/**
 * Scénario de référence du cahier (2.1), sur le web, avec et sans IA.
 * L'assistant est ici le fournisseur de démonstration (règles écrites à la main) : ces tests vérifient
 * l'interface et l'enchaînement, pas la compréhension d'un modèle.
 */

const PASSWORD = process.env.E2E_PASSWORD!;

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

// Une exception dans la page fait échouer le test avec son message, au lieu d'un simple délai dépassé.
test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw new Error(`Exception dans la page : ${error.message}`);
  });
});

test("la session web ne laisse aucun jeton lisible par la page", async ({ page }) => {
  await page.goto("/today");
  await expect(page).toHaveURL(/\/auth\?next=%2Ftoday/); // non connecté : retour à la connexion
  await expectAccessible(page);
  await login(page, "dirigeant@demo.test");
  const cookies = await page.context().cookies();
  expect(cookies.find((c) => c.name === "nysas_access")?.httpOnly).toBe(true);
  expect(cookies.find((c) => c.name === "nysas_refresh")?.httpOnly).toBe(true);
  expect(await page.evaluate(() => document.cookie)).not.toContain("nysas_access");
  expect(await page.evaluate(() => JSON.stringify(window.localStorage))).not.toMatch(/eyJ/);
});

test("captation avec IA : question, proposition, confirmation, puis réponse de Scott", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  await expect(page).toHaveURL(/\/assistant$/); // le dirigeant arrive sur « Assistant »
  await expect(page.getByText("est une intelligence artificielle")).toBeVisible(); // signalé dès le premier échange
  await expectAccessible(page);

  const input = page.getByLabel("Votre demande");
  await input.fill(
    "J'ai une conférence le 20 mai 2027 à 14h à Bruxelles. J'aimerais que Scott et son équipe viennent filmer. Prévois aussi un rappel la veille.",
  );
  await input.press("Enter"); // tout se fait au clavier
  await expect(page.getByText("Jusqu'à quelle heure dure-t-il ?")).toBeVisible();

  await input.fill("jusqu'à 17h");
  await input.press("Enter");
  const proposal = page.getByRole("list", { name: "Ce que je vais faire" });
  await expect(proposal.getByRole("listitem")).toHaveText([
    /Événement « Conférence » : jeudi 20 mai 2027, de 14h à 17h, Bruxelles\./,
    /Mission « Captation : conférence », demandée à l'équipe Genius Harmony\./,
    /Rappel le mercredi 19 mai 2027 à 18h\./,
  ]);
  await expect(page.getByText("En attente de confirmation")).toBeVisible();
  await expect(page.getByText("C'est fait")).toHaveCount(0); // pas de « fait » avant la réponse du serveur
  await expectAccessible(page);

  await page.getByRole("button", { name: "Confirmer" }).click();
  await expect(page.getByText(/^C'est fait\./)).toBeVisible();
  await expect(proposal.getByText("Exécutée")).toHaveCount(3);
  await expect(page.getByRole("button", { name: "Confirmer" })).toHaveCount(0);

  await page.getByRole("link", { name: "Ouvrir la mission" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Captation : conférence" })).toBeVisible();
  await expect(page.getByText("via l'assistant").first()).toBeVisible(); // l'historique dit d'où vient l'action
  await expectAccessible(page);

  // Scott, prestataire, arrive sur « Demandes » et accepte en un geste.
  await login(page, "scott@demo.test");
  await expect(page).toHaveURL(/\/requests$/);
  await expect(page.getByRole("link", { name: "Assistant" })).toHaveCount(0);
  const request = page.getByRole("article", { name: "Captation : conférence" });
  await expect(request).toContainText("20 mai 2027 à 14h, Bruxelles");
  await expectAccessible(page);
  await request.getByRole("button", { name: "Accepter" }).click();
  await expect(page.getByText("Demande acceptée.")).toBeVisible();
  await expect(page.getByText("Aucune demande en attente")).toBeVisible();

  await login(page, "dirigeant@demo.test");
  await page.getByRole("link", { name: "Missions" }).click();
  const row = page.getByRole("row", { name: /Captation : conférence/ });
  await expect(row).toContainText("Confirmée");
  await expect(row).toContainText("Scott");
  // L'événement et son rappel sont bien dans l'agenda.
  await page.goto("/agenda");
  await page.getByRole("button", { name: "Mois" }).click();
  for (let month = 0; month < 12 && !(await page.getByText("Conférence").count()); month++) {
    await page.getByRole("button", { name: "Période suivante" }).click();
    await page.waitForTimeout(250);
  }
  await expect(page.getByText("jeudi 20 mai 2027")).toBeVisible();
  await expect(page.getByText("14h – 17h")).toBeVisible();
});

test("captation sans IA : formulaires, puis refus motivé de Scott", async ({ page }) => {
  await login(page, "dirigeant@demo.test");
  await page.getByRole("link", { name: "Agenda" }).click();
  await page.getByRole("button", { name: "Nouvel événement" }).click();
  await page.getByLabel("Titre").fill("Assemblée générale");
  await page.getByLabel("Début").fill("2027-06-10T10:00");
  await page.getByLabel("Fin").fill("2027-06-10T12:00");
  await page.getByLabel(/^Lieu/).fill("Namur");
  await page.getByLabel("Me le rappeler la veille à 18h").check();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Créer" }).click();
  await expect(page.getByText("Événement créé.")).toBeVisible();

  await page.getByRole("link", { name: "Missions" }).click();
  await page.getByRole("link", { name: "Nouvelle mission" }).click();
  await page.getByLabel("Titre").fill("Captation de l'assemblée");
  await page.getByLabel("Brief").fill("Filmer l'assemblée générale du 10 juin, de 10h à 12h.");
  await page.getByLabel("Demander à").selectOption({ label: "Genius Harmony" });
  await page.getByLabel(/^Événement lié/).selectOption({ label: "Assemblée générale (10 juin 2027 à 10h)" });
  await expectAccessible(page);
  await page.getByRole("button", { name: "Envoyer la demande" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Captation de l'assemblée" })).toBeVisible();
  await expect(page.getByText("En attente de réponse").first()).toBeVisible();
  await expect(page.getByText("Assemblée générale, 10 juin 2027 à 10h, Namur")).toBeVisible();

  await login(page, "scott@demo.test");
  const request = page.getByRole("article", { name: "Captation de l'assemblée" });
  await request.getByRole("button", { name: "Refuser" }).click();
  await request.getByLabel("Motif du refus").fill("Équipe déjà engagée ce jour-là.");
  await request.getByRole("button", { name: "Envoyer" }).click();
  await expect(page.getByText("Demande refusée.")).toBeVisible();

  // Le dirigeant voit le refus, distinct d'une absence de réponse, et son motif.
  await login(page, "dirigeant@demo.test");
  await page.getByRole("link", { name: "Notifications" }).click();
  await expect(page.getByText("Une demande a été refusée")).toBeVisible();
  await page.getByRole("link", { name: "Missions" }).click();
  await expect(page.getByRole("row", { name: /Captation de l'assemblée/ })).toContainText("Refusée");
  await page.getByRole("link", { name: "Captation de l'assemblée" }).click();
  await expect(page.getByText("Motif : Équipe déjà engagée ce jour-là.")).toBeVisible();
});

test("un collaborateur n'a pas l'assistant, et une page inconnue le dit clairement", async ({ page }) => {
  await login(page, "collab@demo.test");
  await expect(page).toHaveURL(/\/requests$/);
  await page.goto("/assistant");
  await expect(page.getByRole("heading", { name: "Accès refusé" })).toBeVisible();
  await page.goto("/missions/00000000-0000-4000-8000-000000000000");
  await expect(page.getByRole("heading", { name: "Introuvable" })).toBeVisible();
  await page.getByRole("link", { name: "Aujourd'hui" }).click();
  await expect(page.getByRole("heading", { name: "Rendez-vous du jour" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page).toHaveURL(/\/auth$/);
  await page.goto("/today");
  await expect(page).toHaveURL(/\/auth\?next/);
});

test("le dirigeant gère l'organisation, puis modifie une mission et un événement", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  await login(page, "dirigeant@demo.test");

  // Organisation : équipe, membre, responsable, rôle, droit délégué, contact, plafond de l'assistant.
  await page.getByRole("link", { name: "Organisation" }).click();
  await page.getByLabel("Nom de l'équipe").fill("Montage");
  await page.getByRole("button", { name: "Créer" }).click();
  await page.getByLabel("Ajouter un membre à Montage").selectOption({ label: "Charlie Collab" });
  const teams = page.getByRole("region", { name: "Équipes" });
  await teams.getByRole("button", { name: "Ajouter" }).last().click();
  const charlie = teams.getByRole("listitem").filter({ hasText: /^Charlie Collab/ });
  await charlie.getByRole("button", { name: "Nommer responsable" }).click();
  await expect(charlie.getByText("responsable", { exact: true })).toBeVisible();

  const members = page.getByRole("region", { name: "Membres" });
  const row = members.getByRole("row", { name: /Charlie Collab/ });
  await row.getByLabel("Créer des missions").click(); // la case ne se coche qu'à la réponse du serveur
  await expect(members.getByText("Enregistré.")).toBeVisible();
  await expect(row.getByLabel("Créer des missions")).toBeChecked();
  await row.getByLabel("Rôle de Charlie Collab").selectOption({ label: "Responsable d'équipe" });
  await expect(members.getByText("Rôle modifié.")).toBeVisible();
  await expect(row.getByLabel("Inviter des membres")).toBeVisible(); // les droits proposés suivent le rôle
  // Ni son propre rôle ni celui d'un autre dirigeant ne se modifient ici.
  await expect(members.getByRole("row", { name: /Dominique Dirigeant/ }).getByRole("combobox")).toHaveCount(0);

  await page.getByLabel("Nom", { exact: true }).fill("Régie de la salle");
  await page.getByRole("button", { name: "Ajouter le contact" }).click();
  await expect(page.getByRole("region", { name: "Contacts externes" }).getByText("Régie de la salle")).toBeVisible();
  await page.getByLabel("Autonomie maximale de l'assistant").selectOption("2");
  await expect(page.getByRole("region", { name: "Assistant" }).getByText("Enregistré.")).toBeVisible();
  await expectAccessible(page);

  // Mission : modification, puis sollicitation d'une autre personne et retrait.
  await page.getByRole("link", { name: "Missions" }).click();
  await page.getByRole("link", { name: "Captation de l'assemblée" }).click();
  await page.getByRole("button", { name: "Modifier" }).click();
  await page.getByLabel(/^Lieu/).fill("Namur, salle des fêtes");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByText("Mission modifiée.")).toBeVisible();
  await expect(page.getByText("Namur, salle des fêtes").first()).toBeVisible();
  await page.getByLabel("Solliciter quelqu'un d'autre").selectOption({ label: "Sam Cadreur" });
  const asked = page.getByRole("region", { name: "Personnes et équipes sollicitées" });
  await asked.getByRole("button", { name: "Ajouter" }).click();
  const sam = asked.getByRole("listitem").filter({ hasText: "Sam Cadreur" });
  await expect(sam.getByText("Sans réponse")).toBeVisible();
  await sam.getByRole("button", { name: "Retirer" }).click();
  await expect(sam).toHaveCount(0);

  // Agenda : création avec rappel, suppression et remise du rappel, modification.
  const start = new Date(Date.now() + 10 * 86_400_000);
  const dayOf = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Brussels" }).format(start);
  await page.getByRole("link", { name: "Agenda" }).click();
  await page.getByRole("button", { name: "Nouvel événement" }).click();
  await page.getByLabel("Titre").fill("Point d'équipe");
  await page.getByLabel("Début").fill(`${dayOf}T10:00`);
  await page.getByLabel("Fin").fill(`${dayOf}T11:00`);
  await page.getByLabel("Me le rappeler la veille à 18h").check();
  await page.getByRole("button", { name: "Créer" }).click();
  await expect(page.getByText("Événement créé.")).toBeVisible();
  await page.getByRole("button", { name: "Jour", exact: true }).click();
  for (let i = 0; i < 10; i++) await page.getByRole("button", { name: "Période suivante" }).click();
  const event = page.getByRole("listitem").filter({ hasText: "Point d'équipe" });
  await expect(event.getByText(/Rappel le .* à 18h/)).toBeVisible();
  await event.getByRole("button", { name: "Supprimer le rappel" }).click();
  await expect(event.getByText(/Rappel le/)).toHaveCount(0);
  await event.getByRole("button", { name: "Me le rappeler la veille" }).click();
  await expect(event.getByText(/Rappel le .* à 18h/)).toBeVisible();
  await event.getByRole("button", { name: "Modifier" }).click();
  await page.getByLabel(/^Lieu/).fill("Liège");
  await page.getByLabel("Fin").fill(`${dayOf}T12:00`);
  await page.getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByText("Événement modifié.")).toBeVisible();
  await expect(event).toContainText("10h – 12h");
  await expect(event).toContainText("Liège");
  await expect(event.getByText(/Rappel le .* à 18h/)).toBeVisible(); // le rappel suit l'événement
  await expectAccessible(page);
});
