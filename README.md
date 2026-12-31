# NYSAS

Nyota Smart Assistance System. MVP (phase P1) : organisations, agenda, missions, notifications et assistant IA.
La référence est le cahier des charges développeurs v1.0 ; les numéros entre parenthèses y renvoient.

## État d'avancement

| Lot | Contenu | État |
| --- | --- | --- |
| S0 | Dépôt, CI, environnement local, schéma, contrat OpenAPI | Fait. Staging décrit et essayé en local (image, blueprint Render) ; mise en ligne à faire dans les consoles Render, Vercel et Cloudflare. |
| S1 | Comptes, MFA, organisations, invitations, équipes, permissions, audit, e-mails | Fait. |
| S2 | Agenda, missions, affectations, états, commentaires, sous-tâches | Fait. Pièces jointes : stockage local en développement ; R2 et ClamAV restent à essayer sur de vrais services. |
| S3 | Assistant texte, outils, politique, approbations, groupes d'actions | Fait avec un fournisseur factice. Reste à brancher un vrai fournisseur et à mesurer le jeu de 100 commandes. |
| S4 | Dictée, push, préférences, plages silencieuses | Fait côté serveur, avec des faux fournisseurs. Restent à choisir un fournisseur de transcription et à essayer Expo Push avec l'application mobile. |
| S5 | Export, suppression de compte, durcissement, tests de bout en bout | Export, clôture et effacement du compte, conservation, bout en bout web : faits. Durcissement et test d'intrusion à faire. |
| Web | Les dix écrans du chapitre 10 | Fait, y compris fichiers d'une mission, dictée, préférences de notification, export et suppression de compte. Restent : participants d'un événement existant, journal d'audit, fichiers d'un événement ou d'un commentaire. |
| Mobile | Expo (SDK 58), iOS et Android | Écrans faits et testés dans un navigateur en taille téléphone. Jamais lancée sur un vrai téléphone : reste l'essai sur appareil, le projet EAS (push) et la distribution de test. |

Le scénario de référence (2.1) fonctionne de bout en bout par l'API, sans IA
(`backend/tests/test_scenario_captation.py`) et avec IA (`backend/tests/test_assistant.py`).

### Brancher un fournisseur de modèle

L'assistant répond 503 `ASSISTANT_UNAVAILABLE` tant que `LLM_PROVIDER` est vide ; l'interface propose alors
les formulaires. Pour brancher un fournisseur, écrire une classe qui hérite de `LLMProvider`
(`backend/apps/assistant/llm.py`, une seule méthode `complete`) et donner son chemin d'import dans
`LLM_PROVIDER`. Rien d'autre ne change : outils, politique et approbations sont côté serveur.

## Démarrer en local

Avec Docker :

```bash
docker compose up --build
```

Sans Docker (PostgreSQL 16 et Redis installés) :

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
celery -A config worker --beat --loglevel=info   # dans un second terminal
```

L'API répond sous `http://localhost:8000/api/v1`, son contrat sous `/api/v1/schema`.

Données fictives du cas pilote (un client, ses collaborateurs, l'équipe partenaire « Genius Harmony ») :

```bash
python manage.py seed_demo --password 'un-mot-de-passe-long'
```

Les comptes de démonstration n'ont pas de MFA : posez `MFA_ENFORCED=false` dans `.env`, en local uniquement.

Ouvrir un vrai espace client (l'inscription se fait ensuite sur invitation) :

```bash
python manage.py create_tenant --email dirigeant@exemple.be --full-name "Prénom Nom" --tenant "Client" --organization "Client SA"
```

## Application web

```bash
cd web
npm ci
API_ORIGIN=http://localhost:8000 npm run dev      # http://localhost:3000
```

Le navigateur ne parle qu'à l'origine du web : Next.js relaie `/api/v1` vers `API_ORIGIN` (lu à la
compilation pour `npm run build`). Les jetons vivent dans des cookies httpOnly ; chaque écriture porte un
en-tête `X-CSRF-Token`. Les textes sont dans `web/src/i18n/fr.ts`, le client d'API est généré depuis
`docs/openapi.yaml` (`npm run api:types`).

Pour essayer l'assistant sans clé d'API, lancer l'API avec `LLM_PROVIDER=demo` : un faux assistant à règles
fixes, qui ne comprend que des phrases proches du scénario de référence. Il est refusé en production.

Tests de bout en bout (Playwright, avec contrôle d'accessibilité axe) : créer une fois la base
`nysas_e2e`, puis `npx playwright test`. Le script remet cette base à zéro, charge les données fictives,
compile le web et joue le scénario captation avec et sans IA.

## Application mobile

```bash
cd mobile
npm ci
cp .env.example .env        # EXPO_PUBLIC_API_URL : l'adresse de l'API vue depuis le téléphone
npx expo start              # puis scanner le QR code avec Expo Go, ou touche i / a pour un simulateur
```

Sur un téléphone réel, `EXPO_PUBLIC_API_URL` doit être l'adresse de votre ordinateur sur le réseau local, pas
`localhost`. Le jeton de renouvellement est dans le stockage sécurisé de l'appareil ; le jeton d'accès ne vit
qu'en mémoire. Les types d'API sont ceux du web (`npm run api:types` les recopie).

Le push demande un projet Expo (`eas init`, qui inscrit `extra.eas.projectId` dans `app.json`), une
compilation de développement sur Android, et `PUSH_PROVIDER=expo` côté API. Sans cela l'application
fonctionne, sans notifications sur le téléphone.

Tests de bout en bout : `npx playwright test` dans `mobile/` exporte l'application pour navigateur et joue le
scénario captation en taille téléphone contre l'API. Cela ne remplace pas un essai sur iOS et Android.

## Staging

`render.yaml` décrit l'API, le worker, Beat, PostgreSQL et Redis sur Render (région UE) ; le web va sur Vercel,
l'application mobile passe par EAS (`mobile/eas.json`). La marche à suivre, ce qui reste simulé et le retour
arrière sont dans [docs/exploitation/staging.md](docs/exploitation/staging.md).

```bash
python scripts/smoke.py https://<adresse de l'API>     # sondes, contrat, puis parcours connecté si SMOKE_EMAIL est défini
```

## Vérifier

```bash
cd backend
ruff format --check . && ruff check .
pytest
python manage.py spectacular --validate --fail-on-warn --file ../docs/openapi.yaml
```

| Fichier de tests | Couvre |
| --- | --- |
| `test_mission_transitions.py` | Les 64 couples d'états de 6.1, autorisés et interdits |
| `test_mission_responses.py` | Les réponses de 6.2 et le changement important (6.3) |
| `test_deadlines.py` | Délais et relances (6.4), rappels, changements d'heure de mars et d'octobre |
| `test_isolation.py` | Chaque route, pour quatre intrus : autre organisation, autre tenant, membre révoqué, prestataire non affecté |
| `test_concurrency.py` | Acceptations, modifications, rappels et requêtes rejouées en simultané |
| `test_scenario_captation.py` | Le scénario 2.1 et les stories US-03 à US-08, US-18 |
| `test_accounts.py`, `test_organizations.py`, `test_agenda.py` | US-01, US-09, US-11, US-15, connexion et MFA |
| `test_assistant.py` | US-02, US-03, US-10, US-12 : outils, politique 8.4, approbations, contenu non fiable, pannes, quotas |
| `test_files.py` | Pièces jointes : dépôt signé, type vérifié sur le contenu, antivirus, droits de l'objet joint |
| `test_push_preferences.py` | Préférences, plage silencieuse, appareils, push sans détail métier, reçus |
| `test_dictation.py` | US-16 : dictée, limites, audio conservé nulle part |
| `test_privacy.py` | US-17 : export, clôture puis effacement, transfert d'espace client, durées de conservation |
| `test_api_conventions.py` | Format d'erreur, corrélation, idempotence, pagination, contrat OpenAPI |

Le test d'isolation lit les routes dans la configuration des URL : une route ajoutée sans y être déclarée
le fait échouer.

## Organisation

```
backend/
  config/            réglages, urls, celery
  apps/
    accounts/        utilisateurs, connexion, MFA, mot de passe
    organizations/   tenants, organisations, memberships, équipes, invitations ; access.py porte les droits
    agenda/          événements, participants, disponibilités, rappels
    missions/        missions, affectations, commentaires, sous-tâches, projets, vue du jour
    notifications/   centre de notifications, outbox, e-mails
    audit/           journal en ajout seul
    assistant/       conversations, outils, politique de confirmation, approbations, adaptateur LLM
  common/            erreurs, idempotence, pagination, temps, corrélation
  tests/
docs/
  openapi.yaml       contrat généré depuis le code
  adr/               décisions d'architecture
```

Règles de conception (3.3) : chaque app expose `services.py`, par lequel passe toute écriture métier ; les
services reçoivent l'acteur et vérifient eux-mêmes les droits ; les vues ne font que valider et sérialiser.

Les choix d'interprétation pris là où le cahier laissait une marge sont dans
[docs/adr/0001-socle-et-interpretations.md](docs/adr/0001-socle-et-interpretations.md) et
[docs/adr/0002-assistant.md](docs/adr/0002-assistant.md). Ils sont à confirmer.
