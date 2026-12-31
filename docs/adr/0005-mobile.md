# ADR 0005 — Application mobile

Expo SDK 58, React Native, TypeScript, Expo Router. Chaque point est une interprétation du cahier des charges
ou un choix ; à valider.

1. **Session (7.1)** : connexion par `POST /auth/token` sans cookies. Le jeton de renouvellement est dans le
   stockage sécurisé (Keychain, Keystore ; lisible appareil déverrouillé, non transféré à un autre appareil).
   Le jeton d'accès de 15 minutes ne vit qu'en mémoire. Sur 401, un seul renouvellement à la fois, puis la
   requête est rejouée avec la même clé d'idempotence. Un renouvellement refusé ferme la session ; une panne
   réseau ne la ferme pas.
2. **Même contrat que le web** : `src/api/schema.d.ts` est la copie du fichier généré pour le web ; la CI
   vérifie qu'ils sont identiques. Textes (`src/i18n/fr.ts`), formats de date et `useQuery` sont repris du web
   par copie. Un paquet partagé entre `web/` et `mobile/` éviterait cette copie ; à faire si elle dérive.
3. **Écrans** : connexion (avec code MFA), enrôlement MFA quand le rôle l'exige, acceptation d'invitation
   (`nysas://invitations/<jeton>`), Assistant avec dictée, Demandes, Aujourd'hui, Agenda (30 prochains jours,
   création), Missions (liste filtrée, création, détail avec états, sous-tâches et commentaires),
   Notifications, Paramètres (profil, préférences, export, suppression). Le dirigeant arrive sur Assistant, le
   collaborateur et le prestataire sur Demandes.
4. **Laissé au site web** : gestion des membres, équipes et invitations ; vues semaine et mois de l'agenda ;
   modification d'un événement ou d'une mission ; dépôt et téléchargement de fichiers (la liste est affichée) ;
   mot de passe oublié ; transfert ou fermeture d'un espace client.
5. **Dates** : saisies au format `AAAA-MM-JJ HH:MM`, dans le fuseau du téléphone. Un sélecteur de date natif
   serait plus confortable ; non ajouté pour ne pas introduire un module natif non essayé sur appareil.
6. **Dictée** : `expo-audio`, m4a sur iOS et Android, arrêt automatique à 60 secondes, texte ajouté au champ
   sans envoi.
7. **Push** : l'appareil s'enregistre (`POST /devices`) après autorisation, à chaque ouverture de session, et
   se désenregistre à la déconnexion. Toucher une notification n'ouvre pas encore l'objet concerné : le contenu
   du push est générique (9.2) et le détail se lit dans le centre de notifications.
8. **Navigateur** : l'application s'exporte aussi pour navigateur, uniquement pour le développement et les
   tests. Le jeton y est gardé dans `sessionStorage`, ce qui ne convient pas à un usage réel : le site web a
   sa propre session par cookies.
9. **Vérifié** : types, lint, compilation des paquets iOS et Android, et quatre scénarios de bout en bout dans
   un navigateur en taille téléphone. **Non vérifié** : exécution sur un téléphone ou un simulateur, stockage
   sécurisé, micro et push réels, lecteurs d'écran VoiceOver et TalkBack, clavier et zones sûres.
