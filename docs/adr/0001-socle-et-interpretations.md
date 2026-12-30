# ADR 0001 : socle technique et interprétations du cahier

Date : 30 décembre 2026. État : appliqué, points 2 à 9 à confirmer par le porteur du projet.

## 1. Socle

- Django 5.2 (LTS en cours), DRF, PostgreSQL 16, Celery et Redis, comme demandé en 3.1.
- Authentification : `djangorestframework-simplejwt` (jeton d'accès de 15 minutes, jeton de renouvellement à
  rotation, liste noire), `django-otp` pour la MFA (TOTP, dix codes de secours à usage unique), Argon2.
  Le jeton ne contient que l'identifiant de l'utilisateur : le rôle est lu en base à chaque requête, donc une
  révocation prend effet à la requête suivante (4.4).
- OpenAPI généré par `drf-spectacular` ; la CI échoue si `docs/openapi.yaml` n'est plus à jour.
- Effets entre apps : signaux Django émis dans la transaction (`event_important_change`, `event_cancelled`,
  `membership_revoked`). L'agenda ne dépend ainsi pas des missions, et aucune app n'écrit dans les tables
  d'une autre.
- Outbox : l'événement est réservé sous `SKIP LOCKED` dans une transaction courte, puis envoyé hors
  transaction. Sa charge est vidée après l'envoi, car elle peut contenir un lien à usage unique.

## 2. Champs ajoutés au modèle de données (5)

- `mission_assignment.sent_at`, `due_at`, `removed_at`. Le délai de réponse « repart à zéro » après un
  changement important (6.3) : il est donc porté par l'affectation, pas seulement par la mission.
  `removed_at` donne son sens à « une seule affectation cible active ».
- `reminder.day_before_time`. Un rappel « la veille à 18h » doit être recalculé en heure locale quand
  l'événement est déplacé ; `offset_minutes` seul ne peut pas l'exprimer à travers un changement d'heure.
- `user.is_platform_admin`, `password_reset_token`, `outbox_event.dedup_key` et `last_error`.

## 3. Équipe cible (6.2)

Le cahier dit que le premier membre actif qui accepte devient responsable. Il ne dit pas qui peut refuser ou
demander des précisions au nom de l'équipe. Choix : accepter est ouvert à tout membre actif (au seul
responsable pour une équipe partenaire) ; refuser ou demander des précisions est réservé au responsable de
l'équipe s'il y en a un. Sinon un seul membre pourrait fermer la demande pour toute l'équipe.

## 4. Refus définitif

Une affectation refusée ne peut plus être acceptée. Le demandeur désigne une nouvelle cible, qui remplace
l'affectation refusée ou expirée. Une affectation cible encore en attente doit d'abord être retirée.

## 5. `mission.assign` pour un collaborateur

Le tableau 4.2 donne `mission.create` « si autorisé » mais `mission.assign` « non » au rôle `member`. Appliqué
tel quel : un collaborateur autorisé crée un brouillon, mais ne peut pas désigner de cible ni donc l'envoyer.
C'est probablement un oubli du tableau ; à trancher.

## 6. Changement important sur une mission en validation

Le tableau 6.1 ne ramène à `awaiting_response` que depuis `confirmed`, `in_progress` et `blocked`. Pour une
mission `in_review`, les affectations acceptées passent bien à `reconfirm` et sont notifiées, mais l'état ne
change pas.

## 7. Visibilité

- Un brouillon n'est visible que de son demandeur et des administrateurs.
- Un événement est lisible par qui voit une mission qui lui est liée : le prestataire doit connaître la date
  et le lieu de la conférence qu'il filme.
- Un prestataire externe ne voit, dans une mission, que les affectations qui touchent lui-même ou ses
  coéquipiers.
- Les notifications d'une organisation disparaissent pour un membre révoqué (US-11).

## 8. Version périmée

Le cahier demande 409 `VERSION_CONFLICT` « avec l'état actuel ». Le format d'erreur de 7.2 étant fixe, la
version et l'état courants sont renvoyés dans `fields` (`current_version`, `current_state`).

## 9. Hors du cahier, ajouté car nécessaire

- `GET /assignments` : demandes en attente de l'utilisateur, pour l'écran « Demandes » (10).
- `POST` et `DELETE /availability` : le MVP inclut les « disponibilités déclarées » (2.2) mais 7.3 ne liste
  que la lecture.
- Acceptation d'une invitation par un compte existant : le mot de passe du compte est exigé, pour qu'un lien
  intercepté ne suffise pas à rattacher ce compte.
- Le transfert de propriété d'un tenant (4.4) n'a pas de route dans le cahier ; il n'est pas développé.
