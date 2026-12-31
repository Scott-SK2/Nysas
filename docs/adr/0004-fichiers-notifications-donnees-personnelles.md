# ADR 0004 — Fichiers, push, dictée, export et suppression de compte

Lots S2 (pièces jointes), S4 et S5 côté serveur. Chaque point est une interprétation du cahier des charges ou un
ajout ; à valider.

## Fichiers

1. **Trois temps** : `POST /files` réserve le dépôt et renvoie une URL d'envoi signée (taille et type compris dans
   la signature) ; le navigateur envoie le contenu au stockage ; `POST /files/{id}/complete` vérifie la taille et
   le type **sur le contenu** (signature binaire), puis planifie l'antivirus. Tant que le verdict n'est pas
   « sain », `GET /files/{id}/download` répond 409 `FILE_NOT_READY` (ou `FILE_REJECTED`).
2. **Types admis** : PDF, PNG, JPEG, GIF, WebP, HEIC, documents Office et OpenDocument, texte et CSV, MP3, WAV,
   OGG, M4A, MP4, MOV, WebM, MKV. SVG, HTML et exécutables sont refusés. Les formats « zip » (docx…) ne sont pas
   ouverts : seule l'enveloppe est vérifiée.
3. **Droits** : un fichier suit l'objet auquel il est joint (mission, événement, commentaire). Suppression par son
   auteur ou un administrateur. Ajouts au cahier : `GET /missions/{id}/files`, `GET /events/{id}/files`,
   `DELETE /files/{id}`.
4. **Fournisseurs** : `FILE_STORAGE=local|r2`, `FILE_SCANNER=clamd|signature`. Le stockage local et le faux
   antivirus (qui ne connaît que le fichier de test EICAR) sont refusés en production. Sans antivirus joignable,
   les fichiers restent en attente et l'analyse est relancée toutes les dix minutes.

## Notifications

5. **Catégories** de préférences : demandes, missions, événements, rappels, système. Canaux réglables : push et
   e-mail. La notification interne est toujours créée. Par défaut : push seul.
6. **Contenu** : push et e-mail de notification ne portent qu'une phrase générique par type, jamais de titre, de
   client ni de lieu. Les données du push se limitent à l'identifiant de la notification et à son type.
7. **Plage silencieuse** : une par utilisateur, dans son fuseau. Le push est différé à la fin de la plage, sauf
   `reminder.due`. L'e-mail n'est pas différé.
8. **Appareils** : un jeton n'appartient qu'à un compte ; il suit la dernière personne qui l'enregistre.

## Dictée

9. `POST /assistant/transcriptions` (multipart) rend un texte que l'utilisateur corrige ; rien n'est envoyé à
   l'assistant. L'audio reste en mémoire, n'est écrit ni sur disque ni en base ni dans les journaux. 60 secondes
   et 2 Mo au plus ; la durée d'un m4a est lue avant l'appel, celle d'un webm est celle que mesure le fournisseur.
   Mêmes rôles et même limite de débit que l'assistant. Le fournisseur reste à choisir (`STT_PROVIDER`).

## Données personnelles

10. **Export** : archive JSON des données de la personne (pas celles d'autrui), construite hors requête, déposée
    dans le stockage privé ; lien à jeton haché envoyé par e-mail, valable 7 jours, 3 demandes par jour. Le lien
    fonctionne sans session, pour qu'un compte clôturé puisse retirer son export.
11. **Suppression** : `DELETE /me` avec le mot de passe. Le compte est clôturé aussitôt (accès, sessions, push
    coupés ; adhésions révoquées), un export est envoyé, et l'effacement a lieu 30 jours plus tard par la tâche
    quotidienne. Il n'y a pas de route d'annulation pendant ces 30 jours.
12. **Effacement** : le compte devient une coquille anonyme (« Utilisateur supprimé ») pour que missions et
    commentaires restent à l'organisation. **Le texte des commentaires et des missions est conservé** : il
    appartient à l'organisation, même s'il peut citer la personne. Les entrées du journal qui contiennent son
    adresse ou son nom sont vidées de leurs valeurs.
13. **Propriétaire** : ajout de `POST /tenants/{id}/transfer` (vers un administrateur actif) et
    `POST /tenants/{id}/close` (toutes les organisations passent en lecture seule, sans retour), sans quoi un
    propriétaire ne pourrait jamais supprimer son compte.
14. **Conservation** : conversations 12 mois, journal 12 mois, invitations expirées 90 jours, dépôts jamais
    confirmés 1 jour. Le journal est en ajout seul, sauf cette purge.
15. `consent_record` existe en base mais aucun écran ne recueille encore de consentement.

## Web

16. Le navigateur envoie le fichier directement à l'URL signée. Avec R2, le bucket doit donc autoriser en CORS
    l'origine du site pour `PUT` avec les en-têtes `Content-Type` et `Content-Length` ; à régler au déploiement.
17. La dictée utilise l'enregistreur du navigateur (webm, ou mp4 sur Safari), s'arrête seule à 60 secondes, et
    ajoute le texte au champ de saisie sans rien envoyer. Le bouton n'apparaît pas si le navigateur n'a pas
    d'enregistreur.
18. `DELETE /me` porte le mot de passe dans son corps. Le générateur de contrat n'en décrit pas pour DELETE : il
    est ajouté par `common/openapi.py`.
