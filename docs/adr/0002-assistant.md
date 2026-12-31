# ADR 0002 : assistant IA

Date : 30 décembre 2026. État : appliqué, points 3 à 7 à confirmer par le porteur du projet.

## 1. Le modèle propose, le serveur décide

Le fournisseur est derrière `LLMProvider.complete` et ne reçoit que du texte et des schémas d'outils. Les
messages circulent dans une forme neutre ; changer de fournisseur revient à écrire un adaptateur. Chaque outil
appelle le service métier que les vues appellent déjà, avec l'utilisateur comme acteur : l'assistant n'a aucun
droit propre.

## 2. Répétition générale avant toute proposition

Avant de proposer un groupe d'actions, le serveur l'exécute dans une transaction qu'il annule. Les droits, les
identifiants, les dates, les conflits et le récapitulatif viennent ainsi des mêmes services que l'exécution
réelle, sans validation écrite en double. À l'approbation, tout est exécuté à nouveau : droits et versions
sont donc vérifiés une seconde fois (8.5). Une erreur à la répétition est renvoyée au modèle, qui reformule
ou pose une question ; rien n'est créé.

## 3. Contenu non fiable (8.6)

- Résultats d'outils et contexte sont du JSON placé entre balises `<donnees>`, avec `</` échappé : la balise
  fermante ne peut pas apparaître dans une donnée. Les noms d'utilisateur et d'organisation y figurent aussi.
- Choix ajouté au cahier : si le modèle a lu du texte libre écrit par d'autres pendant le message (agenda,
  missions, état d'une mission), toute écriture qui suit demande une confirmation, même au niveau 2. Une
  instruction cachée dans un titre ne peut donc rien déclencher seule. Contrepartie : au niveau 2, « lis puis
  agis » dans le même message demande toujours une confirmation.
- Ces protections sont structurelles. La résistance du modèle lui-même aux injections reste à mesurer avec le
  vrai fournisseur (test « Injection » du chapitre 14).

## 4. Empreinte et remplacement d'une proposition

`args_hash` est l'empreinte du groupe entier (outils et arguments, dans l'ordre). Une nouvelle proposition
dans la même conversation remplace les précédentes : les approuver renvoie 409 `APPROVAL_STALE`. Une
proposition refusée ne peut plus être approuvée.

## 5. Plafond d'autonomie de l'organisation

« Si les réglages de l'utilisateur et de l'organisation divergent, le plus strict s'applique » suppose un
réglage d'organisation que le modèle de données ne prévoyait pas : ajout de
`organization.assistant_max_autonomy_level`, 1 par défaut, modifiable par le dirigeant et l'administrateur.

## 6. Question à l'utilisateur

Le modèle signale une donnée manquante par un pseudo-outil `ask_user(question, missing)`. C'est ce qui permet
de renvoyer `status: needs_input` et la liste `missing` de l'exemple 7.5 sans analyser du texte libre.

## 7. Divers

- Rappel « la veille » : l'outil `schedule_reminder` accepte `day_before_time`, pour que le rappel suive
  l'événement s'il est déplacé. Heure par défaut : `REMINDER_DAY_BEFORE_TIME`, 18:00.
- Réponse : chaque action porte un `id` (pour `/assistant/actions/{id}`) et une `ref` (`act1`…), là où
  l'exemple 7.5 n'avait qu'un `id` valant `act1`. Elle porte aussi un `summary` en toutes lettres.
- `POST /assistant/messages` n'est pas enveloppé dans une transaction, puisqu'il appelle le fournisseur ;
  l'idempotence y repose sur un verrou consultatif de session.
- Quota mensuel par tenant : table `assistant_quota`, sinon `ASSISTANT_MONTHLY_REQUESTS_PER_TENANT`. L'alerte
  à 80 % est une notification au propriétaire du tenant.

## 8. Non fait dans ce lot

Adaptateur d'un vrai fournisseur, jeu de 100 commandes annotées et sa mesure (85 % attendus), dictée et
transcription (lot S4).

## 9. Fournisseur de démonstration (ajout du lot web)

`LLM_PROVIDER=demo` branche `apps/assistant/demo.py` : quelques expressions régulières, aucune IA. Il sert à
essayer l'interface et à faire tourner les tests de bout en bout sans clé. Il ne dit rien de la qualité d'un
vrai modèle, et `get_provider` le remplace par « non configuré » en production.
