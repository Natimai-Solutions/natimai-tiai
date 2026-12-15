# Tia'i v1.3.0

Cette version livre les évolutions du plan ITIL (`dev/plan-evolutions-itil.md`), de C1 à C11 :

- C1, alertes par poste ;
- C2, matériels, garanties et étiquettes QR ;
- C3, planifications ;
- C4, signalements par QR et vérifications priorisées ;
- C5, conformité des postes et mises à jour tierces ;
- C6, licences logicielles ;
- C7, double authentification et connexion par l'annuaire (OIDC) ;
- C8, webhooks sortants et jetons d'API ;
- C9, tendances et indicateurs ;
- C10, approbation à deux des actions de masse ;
- C11, pièces jointes du journal et procédures par modèle.

Elle ajoute la lecture de l'annuaire par le serveur : postes lecteurs (mode `relay`) ou lecture LDAP directe (mode `ldap`), relais Wake-on-LAN vérifiés, et révocation en un clic des postes périmés. Voir § « Lecture de l'annuaire ».

Les e-mails passent en HTML, le résumé quotidien est enrichi et le rappel des maintenances devient un bilan hebdomadaire. Voir § « E-mails ».

Enfin, tout ce qui est technique passe en anglais : messages d'erreur de l'API, journaux des scripts de sauvegarde et d'installation, textes de l'installateur, commentaires du `.env.example`. La documentation existe aussi en anglais (`X.en.md` à côté de chaque guide). La console et les e-mails restent bilingues. Voir § « Anglais technique ».

Toutes les nouvelles fonctions qui changent la sécurité ou le réseau sont **désactivées par défaut** : OIDC, signalements sans compte, approbation à deux, lecture de l'annuaire. Aucune variable d'environnement nouvelle n'est obligatoire. Les alertes, elles, sont actives dès la mise à jour.

Elle contient dix-sept migrations de base (`0048` à `0064`).

---

## À faire avant de mettre à jour

### Serveur

1. **Suivre `DEPLOYMENT.md` § « Mettre à jour le serveur »**, de la v1.2.1 vers la v1.3.0 (`git checkout v1.3.0`, `TIAI_VERSION=1.3.0`). Comme pour la v1.2.1, une version, ce sont les images *et* les fichiers de `deploy/`.
2. **Reprendre le nouveau `docker-compose.yml` : il est obligatoire.** Il déclare le volume `attachments`, monté sur `backend` (`/data/attachments`) et en lecture seule sur `db-backup`. Avec l'ancien fichier, l'API démarre en l'écrivant dans son journal, mais tout dépôt de pièce jointe répond 503 `attachment.store_unavailable`. `docker compose up -d` crée le volume et recrée `backend` et `db-backup`.
3. **Faire un dump de la base avant** (étape 1 de la procédure). C'est le seul moyen de revenir en arrière : le retour en arrière des migrations supprime les données saisies dans les nouvelles tables (matériels, planifications, licences, procédures…).
4. **Prévoir la mise à jour hors des heures de service.** La migration `0060` crée trois index sur des tables déjà remplies (`commands`, `machine_checks`, `interventions`), sans `CONCURRENTLY` : les écritures sur ces tables attendent la fin de leur création, longue sur un gros historique de commandes. La migration `0054` lit toute la table `windows_updates`.
5. **PostgreSQL 15 au moins.** La migration `0060` utilise `NULLS NOT DISTINCT`. L'image fournie est PostgreSQL 16 ; seule une base externe plus ancienne est concernée, et la migration y échoue.
6. **Fichiers suivis modifiés sur place.** Tous les fichiers de `deploy/` ont changé, au moins leurs commentaires (passés en anglais) : `git checkout v1.3.0` refuse d'écraser une modification locale, par exemple un `Caddyfile` passé en `tls internal`. `git status --short .`, puis `git stash` et `git stash pop` après le checkout, en relisant le résultat. L'archive de la release, elle, écrase le fichier : le comparer avant.
7. **`TOTP_ENCRYPTION_KEY`, à poser avant que quiconque n'active la double authentification** (`openssl rand -hex 32`), puis à conserver. Vide, la clé est dérivée de `SECRET_KEY`, et changer `SECRET_KEY` rendrait illisibles tous les seconds facteurs. Une clé posée après coup reste compatible : un secret est rechiffré à sa prochaine utilisation. « Générer les secrets » de `DEPLOYMENT.md` en produit désormais six.
8. **`SECRET_KEY` a deux usages de plus.** La changer rend illisibles les secrets de signature des webhooks (envois en échec, « signing secret unreadable », jusqu'à « Nouveau secret ») et, sans `TOTP_ENCRYPTION_KEY`, les seconds facteurs. Les jetons d'API n'en dépendent pas.
9. **Sauvegarde des pièces jointes.** `backup.sh` copie désormais le volume `attachments` dans `deploy/backups/attachments/`, après chaque dump réussi : copie incrémentale, un fichier par SHA-256, chiffrée si `BACKUP_ENCRYPT_RECIPIENT` est posé. **Ajouter ce dossier à la copie hors serveur.** Vérifier la place disque : les pièces jointes sont plafonnées à 2 Gio par défaut (`ATTACHMENT_QUOTA_BYTES`), et leur copie s'ajoute sur le même disque.
10. **Journal de `db-backup` en anglais.** Une sonde qui cherche les anciennes lignes doit être adaptée :

    | Avant | Après |
    |---|---|
    | `sauvegarde OK : …` | `backup OK: …` |
    | `, chiffrée` | `, encrypted` |
    | `ECHEC …` | `FAILED: …` |
    | `ATTENTION : …` | `WARNING: …` |
    | (nouveau) | `attachments: N copied, M already present` |

11. **Procédure de restauration modifiée** (`DEPLOYMENT.md` § « Restaurer »). Le schéma est vidé (`DROP SCHEMA public CASCADE`) avant `pg_restore` : `pg_restore --clean` seul échoue dès que le dump vient d'un schéma plus ancien. Nouvelle étape « Remettre les pièces jointes ». Mettre à jour la procédure interne de reprise.
12. **Droits des groupes.** Les nouveaux droits ne sont accordés qu'aux administrateurs, qui les ont tous implicitement : matériels (`asset`), planifications (`schedule`), signalements (`report`), licences (`license`), webhooks (`webhook`), jetons d'API (`api_token`). Les accorder à la main dans la page **Groupes**. Seule exception : la migration `0062` donne au groupe intégré **Techniciens** les procédures par modèle (consulter et rédiger).
13. **Réseau sortant, seulement pour les fonctions activées.**
    - OIDC : le backend joint `login.microsoftonline.com` en HTTPS, directement ou par `OIDC_PROXY_URL`.
    - Webhooks : le worker joint chaque destination en HTTPS, directement, par `WEBHOOK_PROXY_URL` ou par le `HTTPS_PROXY` de l'environnement.
    - LDAP (`DIRECTORY_VERIFY=ldap`) : le serveur joint les contrôleurs de domaine en TCP 636 (LDAPS) ou 389 (StartTLS). LDAP ne passe pas par un proxy HTTP : il faut une route directe ou un VPN.
    - winget : les postes joignent `cdn.winget.microsoft.com` si `ReportWingetPackages` est activé (voir plus bas).
14. **Mode LDAP avec une autorité de certification interne.** Monter l'AC (PEM) dans `backend` **et** `worker` et poser `LDAP_CA_FILE`. Le `docker-compose.yml` livré ne contient pas ce montage : le déclarer dans un `docker-compose.override.yml`, pour ne pas modifier un fichier suivi. `DIRECTORY_VERIFY=ldap` sans `LDAP_URL`, `LDAP_BIND_DN`, `LDAP_BIND_PASSWORD` ou `LDAP_BASE_DN`, une `LDAP_URL` qui n'est ni `ldaps://` ni `ldap://`, ou un `LDAP_CA_FILE` absent du conteneur empêchent le backend de démarrer.
15. **Bornes des nouvelles variables.** Une valeur hors bornes empêche le démarrage, comme pour les autres. Les plus faciles à manquer : `TREND_RETENTION_DAYS` en dessous de 400, et `ATTACHMENT_MAX_BYTES` au-delà de 7 340 032 (la limite de 8 Mo de Caddy).
16. **Horloge du serveur.** Les codes de la double authentification supposent une heure juste : vérifier la synchronisation NTP de l'hôte.
17. **Compte de secours.** Avant de cocher « Double authentification obligatoire » sur le groupe Administrateurs, garder un compte administrateur hors de ce groupe, ou ses codes de secours imprimés. Le premier administrateur n'est pas exempté d'office.

### Agent : mettre à jour le parc

L'agent de la v1.3.0 est compilé avec Go 1.27.5, qui corrige GO-2026-7038, 7049, 7051 et 7052 (`net/http`, HTTP/2, `encoding/json`). La mise à jour est recommandée sur tout le parc.

- **Ce qu'il apporte.**
  - L'état du pare-feu Windows (profils domaine, privé et public), toujours remonté, pour la conformité (C5).
  - Deux remontées **désactivées par défaut** :
    - les membres du groupe Administrateurs locaux : données personnelles, à arbitrer avec le DPO ;
    - les mises à jour proposées par winget : l'agent lance `winget list` en SYSTEM, jusqu'à 3 minutes de plus par inventaire sur un cache froid. À valider d'abord sur un poste réel.
  - La commande `directory_read`, que seul le serveur met en file, pour un poste désigné lecteur d'annuaire (mode `relay`).
- **Activer les remontées facultatives.** Valeurs `REG_DWORD` sous `HKLM\SOFTWARE\Tiai` : `ReportLocalAdmins` et `ReportWingetPackages` (1 active, 0 coupe). Le MSI accepte les propriétés `REPORTLOCALADMINS` et `REPORTWINGETPACKAGES`. Le script GPO n'a pas de paramètre pour elles : passer par une préférence de registre de la GPO.
- **Lecteur d'annuaire.** Désigner comme lecteur un poste **déjà mis à jour**. La désignation ne vérifie pas la version : un agent 1.2.1 fait échouer la lecture (« type de commande directory_read non pris en charge par l'agent 1.2.1 : mettez l'agent à jour »).
- **Compatibilité.** Un agent 1.2.1 fonctionne avec le nouveau serveur ; ses contrôles pare-feu et administrateurs locaux restent « Non relevé », sans compter comme un échec. Un agent 1.3.0 fonctionne avec un serveur 1.2.1, qui ignore les nouveaux champs.
- **Script GPO.** `Install-TiaiAgent.ps1` n'a été que traduit : mêmes paramètres, mêmes valeurs de registre. Le recopier n'est pas nécessaire, sauf pour avoir les lignes de `deploy.log` en anglais ; attention alors à une sonde qui filtrerait les libellés français. Comme à chaque release, déposer le nouveau `tiai-agent.exe` et mettre à jour `-ExpectedHash`.
- **Script de signature.** `Sign-TiaiPackage.ps1` n'a été que traduit. L'invite affiche `(y/N)` ; « o » et « oui » restent acceptés.
- **Signature Authenticode.** La description des `.exe` et `.msi` signés devient « Tia'i - fleet management agent » (invite UAC, propriétés du fichier).

---

## Changements de comportement à annoncer aux utilisateurs

- **Alertes actives dès la mise à jour.** Les huit règles d'alerte sont actives et aucune n'ouvre de vérification : nouveau menu **Alertes**, carte « Postes en alerte » au tableau de bord, section « Alertes ouvertes » dans le résumé quotidien. Les comptes sur la cadence « Alerte immédiate à chaque menace » reçoivent aussi un **e-mail immédiat pour un disque en mauvaise santé**. Régler dans **Paramètres → Alertes**.
- **Redémarrages en attente.** Pour un poste qui attendait déjà un redémarrage, l'attente est comptée depuis la mise à jour (la vraie date est inconnue) : l'alerte « redémarrage en attente » ne se déclenche qu'après `ALERT_REBOOT_PENDING_DAYS` jours.
- **Postes réformés.** Un poste au statut « Réformé » sort des chiffres du tableau de bord, du résumé quotidien, de « Vos tâches », des alertes et des licences. Tant qu'il y en a, les cartes du tableau de bord ouvrent la liste avec la puce « Hors postes réformés ».
- **« À renouveler ».** L'âge d'un poste se compte depuis la date d'achat saisie, à défaut depuis la date du BIOS : le compteur change dès que des dates d'achat sont importées.
- **Vérifications.** Elles ont une priorité, une catégorie et une échéance facultative ; les vérifications existantes passent en priorité « Normale ». « Mes tâches » trie par priorité, puis échéance, puis ancienneté, et signale une échéance passée.
- **Fiche et liste des postes.**
  - Onglet « Conformité » avec badge d'échecs, et colonne « Conformité » dans la liste.
  - Onglet Identité : cartes « Actif » (avec le droit matériels) et « Annuaire ».
  - Onglet Matériel : carte « Windows 11 ».
  - Onglet Historique (ex-« Interventions ») : carte « Procédure pour ce modèle » et pièces jointes.
  - Tableau de bord : cartes « Bloqués pour Windows 11 », « Conformité », « Licences à revoir », et lien « Évolution » vers la page Tendances.
- **Page Logiciels.** Elle a des onglets, dont « Licences » et « Mises à jour tierces ».
- **Export de la liste des postes.** Cinq colonnes d'actif pour les comptes qui ont le droit de lire les matériels (pas le prix).
- **Plages interdites.** Une fois des plages configurées (**Paramètres → Planifications**, aucune par défaut), une planification à risque y est refusée, et une commande à risque envoyée à plusieurs postes y demande une confirmation de plus. Un seul poste reste libre.
- **Double authentification obligatoire.** Cocher la case sur un groupe agit **immédiatement** : les sessions ouvertes par ses membres qui ne l'ont pas activée deviennent des sessions d'enrôlement, limitées à « Mon compte », et leurs jetons d'API sont refusés.
- **Comptes de l'annuaire.** Avec OIDC, le dernier compte **local** qui gère les comptes ne peut être ni désactivé, ni privé de ce droit, ni supprimé.
- **Approbation à deux.** Une fois activée, une commande à risque envoyée à plus de 40 postes (`APPROVAL_THRESHOLD`) attend l'approbation d'un autre compte, déploiements de paquets et planifications compris.
- **Tendances.** L'historique commence le jour de la mise à jour : rien n'est repris d'avant. Le bilan hebdomadaire de la première semaine est partiel (« LE PARC DEPUIS LE … »).
- **E-mails.** Voir § « E-mails » : HTML, nouveau sujet du bilan hebdomadaire, sections du résumé renommées, lignes « Poste : » et « UUID : » retirées des alertes de menace.
- **Scripts et clients de l'API.**
  - Le champ `message` des erreurs est en anglais. Se fier à `code` et `details`, jamais au texte : l'ancienne phrase française reste provisoirement dans `details.reason`.
  - `POST /auth/login` peut répondre `{second_factor_required, challenge}`. Un script doit utiliser un jeton d'API plutôt qu'un mot de passe.
  - Avec l'approbation activée, `POST /commands` peut répondre **202** avec `approval_id` et `count` à 0 : lire `approval_id`.
- **Seulement si la lecture de l'annuaire est activée** (`DIRECTORY_VERIFY`).
  - Les salles suivent la lecture de l'annuaire, plus la déclaration des agents : le heartbeat ne range plus rien.
  - La clé d'une salle porte le SID du domaine ; les salles existantes sont reprises à la première lecture, sauf une salle créée à la main.
  - Au-delà de `DIRECTORY_CONFIRM_MOVES` déplacements, ceux-ci attendent une confirmation dans **Paramètres → Annuaire**.
  - Deux postes de même nom passent « Contesté ».
  - Avec `WOL_RELAY_ENABLED`, les relais situés sur le site de la cible passent en premier, et un poste périmé ne relaie plus.

---

## C1 — Alertes

- Une page **Alertes**, un onglet par règle, avec « Voir ces postes ». Toutes les cinq minutes, le serveur évalue huit règles :
  - disque système presque plein ;
  - disque en mauvaise santé ;
  - volume système non chiffré ;
  - redémarrage en attente ;
  - Windows hors support ;
  - logiciel interdit ;
  - sans contact ;
  - garantie bientôt terminée.
- Une alerte s'ouvre et se résout seule, avec sa date. Elle apparaît dans une carte « Alertes » de la fiche (avec l'historique), au tableau de bord et dans le résumé quotidien.
- En option, une règle ouvre une vérification sur le poste.
- **Droits** : aucun droit nouveau (« Postes : consulter » pour lire, « Paramètres : gérer » pour régler). La date de fin de garantie n'apparaît qu'avec le droit de lire les matériels.
- **Réglages** : **Paramètres → Alertes** (règles actives, seuils, logiciels interdits). Valeurs initiales : `ALERT_REBOOT_PENDING_DAYS`, `ALERT_UNENCRYPTED_SCOPE`, `ALERT_WARRANTY_DAYS`.

## C2 — Matériels

- Une page **Matériels** liste les postes et le matériel sans agent (imprimante, vidéoprojecteur, écran, équipement réseau, autre) : n° d'inventaire, achat, fournisseur, garantie, prix, statut (En stock, En service, En réparation, Prêté, Réformé) et prêt.
- **Import** CSV ou Excel en deux temps (« Vérifier », puis « Importer »), rapproché sur le n° de série : au plus 5 000 lignes et 8 Mo.
- **Étiquettes QR** imprimables, depuis une sélection ou une salle (« Créer les fiches qui manquent »). « Renouveler le QR » rend une étiquette imprimée inutilisable.
- **Windows 11** : verdict de compatibilité matérielle sur la fiche et carte « Bloqués pour Windows 11 ». Le processeur reste « à vérifier » : la liste de Microsoft n'est pas dans le produit.
- **Droits** : nouveau droit « Actifs (achat, garantie, prêts) », Consulter / Gérer. Scanner une étiquette ne demande que « Postes : consulter ». Un compte qui n'a que la lecture des matériels arrive sur « Matériels ».

## C3 — Planifications

- Une page **Planifications**, et un bouton **Planifier** sur la page d'une salle et dans la barre de sélection de la liste des postes.
- Une commande part une fois ou chaque semaine, sur une salle, un bâtiment, une sélection, un domaine, un emplacement ou tout le parc, à l'heure du fuseau de la console (`CONSOLE_TIMEZONE`, Pacific/Tahiti par défaut).
- « Réveiller d'abord les postes éteints » et « Éteindre ensuite les postes réveillés » : seuls les postes réveillés par l'exécution sont éteints, au moins 15 minutes après le réveil, jamais avec une session ouverte.
- **Déployer par étapes** (`wu_install`, `wu_install_full`, `package_install`) : 2 à 5 étapes, une observation de 1 à 336 h et un seuil d'échec. Le déploiement s'arrête au-delà du seuil, ou si aucun poste de l'étape n'a répondu ; l'auteur reçoit un e-mail.
- **Plages interdites** dans **Paramètres → Planifications**.
- À chaque exécution, le serveur revérifie le compte de l'auteur, ses droits et sa portée ; sinon la planification est suspendue et l'auteur prévenu.
- **Droits** : nouveau droit « Planifications », Consulter / Gérer, plus « Commandes : exécuter » et, pour une commande à risque ou « Éteindre ensuite », « Commandes à risque : exécuter ».
- Une échéance manquée de plus d'une heure (worker arrêté) n'est pas rattrapée.

## C4 — Signalements et vérifications priorisées

- Le QR des étiquettes devient une page publique. Le personnel connecté arrive sur la fiche. Un visiteur sans compte voit le formulaire « Signaler un problème » (catégorie, texte, contact facultatif ; sur téléphone, en français et en anglais) **si le formulaire est ouvert**, la connexion sinon.
- Les signalements arrivent sur la page **Signalements**, avec un badge « À trier » dans le menu : « Ouvrir une vérification », « Rattacher à la vérification en cours », « Clore », « Rejeter ».
- Les vérifications gagnent une priorité (Basse, Normale, Haute), une catégorie et une échéance.
- **Désactivé par défaut** : `REPORTS_ENABLED`, puis **Paramètres → Signalements des utilisateurs**. Le contact saisi est une donnée personnelle, à porter au registre des traitements ; il est purgé avec le signalement traité (`REPORT_RETENTION_DAYS`, 90 jours).
- Envois bornés par adresse : `TRUSTED_PROXIES` doit nommer le proxy pour que l'adresse du visiteur soit la bonne.
- **Droits** : nouveau droit « Signalements des utilisateurs », Consulter / Trier ; ouvrir ou rattacher une vérification demande aussi « Vérifications : gérer ».

## C5 — Conformité et mises à jour tierces

- Dix contrôles par poste, lus « N sur M » : volume système chiffré, démarrage sécurisé, TPM 2.0, antivirus actif et à jour, correctifs critiques et importants installés, pas de redémarrage en retard, Windows encore pris en charge, agent à jour, pare-feu actif (3 profils), administrateurs locaux maîtrisés. Un contrôle non relevé ne compte ni pour ni contre.
- Onglet **Conformité** de la fiche, colonne et filtre dans la liste, carte au tableau de bord.
- Page **Logiciels**, onglet **Mises à jour tierces** : par identifiant winget, les postes à mettre à jour, la dernière version et la part à jour.
- **Réglages** : **Paramètres → Conformité des postes** (délai des correctifs, `COMPLIANCE_PATCH_GRACE_DAYS` ; administrateurs locaux acceptés).
- Pare-feu, administrateurs locaux et winget demandent l'agent de cette version (voir « Agent : mettre à jour le parc »).
- On ne déploie pas une mise à jour depuis l'onglet : il faut toujours un paquet winget.

## C6 — Licences logicielles

- Page **Logiciels**, onglet **Licences** : une licence couvre des motifs (un morceau du nom du programme, un éditeur facultatif), avec un nombre de postes, une échéance et un fournisseur. La page affiche par exemple « 32 installations pour 30 licences », et ce nombre mène aux postes concernés.
- Licence de site (sans nombre de postes) et licence perpétuelle (sans échéance).
- Les licences dépassées, bientôt échues (`LICENSE_EXPIRY_DAYS`, 60 jours) ou échues apparaissent dans la carte « Licences à revoir » et dans le résumé quotidien.
- **La clé de licence n'est jamais saisie ni gardée.**
- **Droits** : nouveau droit « Licences logicielles », Consulter / Gérer. Gérer demande un compte sans limite de lieux.

## C7 — Double authentification et connexion par l'annuaire

### Double authentification

- **Mon compte → Double authentification** : application d'authentification (code QR), puis dix codes de secours montrés une seule fois.
- À la connexion, écran « Code de vérification », avec « Utiliser un code de secours ».
- Page **Groupes** : « Double authentification obligatoire ». Page **Utilisateurs** : « Réinitialiser la double authentification ».
- Après 5 codes faux (`SECOND_FACTOR_MAX_FAILED_ATTEMPTS`), le second facteur du compte est verrouillé ; chaque nouvelle série double la durée du verrou, jusqu'à 24 h.

### Connexion par l'annuaire (OIDC, Entra ID)

- **Désactivée par défaut** (`OIDC_ENABLED`). Activée, la page de connexion affiche « Se connecter avec Microsoft » (`OIDC_LABEL`).
- Un compte est créé à sa première connexion s'il appartient à un groupe de l'annuaire relié à un groupe Tia'i (page **Groupes**, champ « Groupes de l'annuaire », ID d'objet Entra). Ses groupes reliés sont recalculés à chaque connexion ; ceux donnés à la main restent.
- Un compte local de même adresse n'est jamais rattaché d'office : son titulaire l'associe depuis **Mon compte**, avec son mot de passe et un code.
- URI de redirection (type Web) à déclarer dans Entra : `https://<serveur>/api/v1/auth/oidc/callback`. Émetteur d'un locataire, jamais `common` ni `organizations`. Noter l'échéance du secret client : expiré, il coupe la connexion par l'annuaire, pas celle par mot de passe.
- Un compte de l'annuaire n'a ni mot de passe ni double authentification dans la console : le second facteur s'impose chez Entra (accès conditionnel).
- Pas de synchronisation en tâche de fond : un compte retiré de l'annuaire garde sa session jusqu'à `REFRESH_TOKEN_EXPIRE_DAYS`.

Détail : `DEPLOYMENT.md` § « Connexion par l'annuaire (OIDC) ».

## C8 — Webhooks et jetons d'API

### Webhooks

- **Paramètres → Webhooks** : JSON signé (`X-Tiai-Signature`, HMAC-SHA256), Microsoft Teams, ou Mattermost / Slack.
- Évènements : menace détectée, alerte ouverte ou résolue, vérification demandée ou close, commande échouée, approbation demandée.
- Envois en file, réessayés pendant environ une journée (`WEBHOOK_MAX_ATTEMPTS`, 30).
- Destinations : `https://` seulement ; adresses privées, de bouclage, lien-local ou réservées refusées, à l'enregistrement et à chaque envoi ; aucune redirection suivie. Un hôte interne (Mattermost) se déclare dans `WEBHOOK_ALLOWED_HOSTS`.
- **Droits** : nouveau droit « Webhooks », Consulter / Gérer, avec un compte sans limite de lieux, même pour lire.

### Jetons d'API personnels

- **Mon compte → Jetons d'API** : un jeton `tiai_pat_…` s'envoie dans `Authorization: Bearer`. Il agit avec les droits et la portée du compte au moment de l'appel.
- Lecture seule par défaut (« Autoriser l'écriture »), valable 1 à 365 jours (90 par défaut), 20 au plus par compte. Montré une seule fois ; seul son hachage est gardé.
- Un jeton n'agit jamais sur son propre compte et ne peut ni approuver ni refuser une demande. Désactiver un compte, ou réinitialiser son mot de passe ou sa double authentification, révoque ses jetons.
- **Droits** : nouveau droit « Jetons d'API : créer des jetons ».

## C9 — Tendances

- Page **Tendances**, sous « Tableau de bord » :
  - évolution du parc sur 3, 12 ou 24 mois ;
  - indicateurs : délai de clôture des vérifications, maintenances faites à l'heure, réussite des commandes et des déploiements ;
  - pannes récurrentes par modèle et par salle, pour 100 postes ;
  - bouton « Rapport Excel ».
- Le worker prend une photo du parc chaque heure et garde la dernière du jour, pendant `TREND_RETENTION_DAYS` (760 jours).
- **Droits** : aucun droit nouveau ; chaque bloc demande le droit de lecture de sa source.

## C10 — Approbation à deux des actions de masse

- **Désactivée par défaut** : **Paramètres → Approbation à deux** (« Exiger une seconde approbation », seuil, validité d'une demande).
- Une commande à risque envoyée à plus de N postes (40 par défaut, compté par envoi) devient une demande ; déploiements de paquets et planifications à risque compris. Un **autre** compte, qui a les mêmes droits et voit tous les postes visés, l'approuve ou la refuse.
- Page **Approbations** : « À approuver » (badge dans le menu) et « Mes demandes ». E-mails aux approbateurs et à l'auteur ; webhook « approbation demandée ».
- La console refuse de l'activer avec moins de deux comptes capables d'approuver. `APPROVAL_ENABLED=true` posé dans le `.env` s'applique tel quel : avec un seul approbateur, toute action au-delà du seuil est refusée (`approval.no_approver`).
- Ce qu'elle ne protège pas : des envois en lots sous le seuil, une même personne avec deux comptes, un compte qui peut gérer les paramètres et coupe l'approbation (c'est journalisé).

## C11 — Pièces jointes et procédures par modèle

- Une ligne du journal d'un poste (onglet **Historique**) porte jusqu'à dix photos ou PDF (JPEG, PNG, WebP, PDF, reconnus au contenu, 5 Mio chacun par défaut). La console redessine les photos avant l'envoi, ce qui retire l'EXIF et la position GPS. Les fichiers sont servis en téléchargement, avec un aperçu pour les images.
- Rétention dans **Paramètres → Pièces jointes** (0 = conserver, la valeur initiale) : à fixer avec le DPO.
- Carte **Procédure pour ce modèle** en tête de l'onglet Historique : texte brut, 5 000 caractères au plus. Le texte remplacé est gardé au journal d'audit.
- **Droits** : pièces jointes, ceux de l'historique des interventions ; procédures, nouveau droit « Procédures par modèle », Consulter / Rédiger, accordé au groupe Techniciens.

---

## Lecture de l'annuaire

Jusqu'ici, le domaine, l'OU et l'emplacement d'un poste étaient déclarés par son agent (limites S19 et S20 de l'audit). Le serveur peut désormais les lire lui-même dans Active Directory. **Désactivé par défaut** (`DIRECTORY_VERIFY=off`). Détail : `DEPLOYMENT.md` § « Organisation du parc ».

- **Mode `relay`.** Des postes désignés lecteurs (fiche, onglet Identité, carte Annuaire) lisent les objets ordinateurs de leur domaine avec leur compte machine, en lecture seule. Avec deux lecteurs, leurs lectures sont comparées ; un désaccord gèle le domaine. Seuls les lecteurs ont besoin du nouvel agent.
- **Mode `ldap`.** Le worker lit lui-même **un** domaine, en LDAPS ou StartTLS, certificat vérifié, avec un compte de service en lecture seule (`LDAP_*`). **Paramètres → Annuaire** montre les contrôleurs, la dernière lecture et l'erreur, et offre « Tester la connexion ».
- Chaque poste reçoit un statut : Vérifié, Écart, Inconnu, Périmé, Contesté (puce et filtre de la liste). La fiche montre côte à côte « Déclaré par l'agent » et « Lu dans l'annuaire ».
- **Relais Wake-on-LAN vérifiés.** Les relais que le serveur situe sur le site de la cible (sous-réseaux AD en mode `ldap`, adresse de sortie d'un lecteur en mode `relay`) passent en premier. Les autres attendent `WOL_RELAY_UNVERIFIED_GRACE_SECONDS` (180 s), ou sont écartés avec `WOL_RELAY_VERIFIED_ONLY=true`.
- **Révocation en un clic.** Dans le filtre « Annuaire : périmé », chaque ligne propose « Révoquer le jeton », avec confirmation.
- **Droits** : désigner un lecteur, confirmer les déplacements ou tester la connexion demande « Paramètres : gérer » et un compte sans limite de lieux ; révoquer, « Postes : modifier ».
- **Pas encore éprouvé sur un domaine réel** : à valider avant de s'y fier (§ « Écarts connus »).

---

## E-mails

- Chaque e-mail part en HTML, avec sa version texte, par SMTP comme par Mailgun. La couleur du bandeau suit la cadence : urgent, action, quotidien, hebdomadaire, compte. Les e-mails déjà en file au moment de la mise à jour partent en texte seul.
- **Alertes immédiates** (menace, disque) : ce qui s'est passé, puis « À faire maintenant », puis le lien. Les lignes « Poste : » et « UUID : » disparaissent : une règle de tri qui les lisait est à revoir.
- **Résumé quotidien** : « À TRAITER » devient « PRIORITÉS DU JOUR », classées ; nouvelle section « DEPUIS HIER » (menaces, alertes ouvertes et résolues, nouveaux postes), variations des chiffres, alertes par règle et licences à revoir.
- **Bilan hebdomadaire.** Il remplace le rappel des maintenances et va aux mêmes destinataires (les responsables d'une maintenance due) : « LE PARC EN UNE SEMAINE », « CE QUI S'EST PASSÉ », puis leurs tâches.
  - Le sujet devient « {projet} — bilan de la semaine au {date} » : **un filtre de messagerie sur l'ancien sujet (« vos maintenances au ») ne fonctionnera plus.**
  - Dans **Paramètres**, « Jour du rappel des maintenances (UTC) » devient « Jour du bilan hebdomadaire (UTC) ».
- **Nouveaux e-mails** : approbations (C10), arrêt d'un déploiement par étapes et suspension d'une planification (C3).

---

## Anglais technique

- **Erreurs de l'API.** Le champ `message` est en anglais technique partout (il restait en français pour les paquets, le caractère nul refusé et le JSON trop imbriqué). L'ancienne phrase française reste dans `details.reason` (ou `details.errors[].msg`) jusqu'à une version qui l'annoncera. `code` et `details` font foi ; `message` peut changer (`DEPLOYMENT.md` § « Erreurs de l'API »).
- **Documentation.** Un fichier `X.en.md` à côté de chaque guide : `README`, `DEPLOYMENT`, `agent/`, `backend/`, `frontend/`, `deploy/gpo`, `deploy/msi`, `deploy/packages`. Anglais britannique, comme la console. Le français reste la référence ; les documents de `dev/` restent en français.
- **Scripts et fichiers de déploiement.**
  - Journaux de `backup.sh` (§ « À faire avant de mettre à jour », point 10).
  - Commentaires du `.env.example`, du `docker-compose.yml` et du `Caddyfile` (noms et valeurs inchangés).
  - Sorties de `app-role.sh` et `enable-directed-broadcast.sh`, message d'erreur de la migration `0024`.
  - Scripts PowerShell (`deploy.log` d'`Install-TiaiAgent.ps1`, `Sign-TiaiPackage.ps1`, `build.ps1`), désormais en ASCII pur.
  - Textes de l'installateur MSI.
  - Noms des jobs et étapes de CI ; le job « CI verte » garde son nom, contrôle exigé par la règle de la branche `main`.
- **Inchangé** : la console et les e-mails restent bilingues, et les messages de l'agent restent codés, affichés dans la langue du lecteur.

---

## Nouvelles variables d'environnement

Toutes facultatives. Aucune variable existante n'est retirée, renommée, ni ne change de défaut ou de bornes. Celles marquées « valeur initiale » se règlent ensuite dans **Paramètres**.

| Variable | Défaut | Rôle |
|---|---|---|
| `TOTP_ENCRYPTION_KEY` | vide | Clé qui chiffre les secrets de double authentification ; vide = dérivée de `SECRET_KEY`. Recommandée |
| `SECOND_FACTOR_MAX_FAILED_ATTEMPTS` | `5` | Codes faux de suite avant le verrouillage du second facteur (1 à 100) |
| `SECOND_FACTOR_CHALLENGE_MINUTES` | `5` | Temps laissé pour saisir le code après le mot de passe (1 à 30) |
| `OIDC_ENABLED` | `false` | Active la connexion par l'annuaire (OpenID Connect) |
| `OIDC_ISSUER` | vide | Émetteur : `https://login.microsoftonline.com/<ID de locataire>/v2.0` |
| `OIDC_CLIENT_ID` | vide | ID d'application (client) |
| `OIDC_CLIENT_SECRET` | vide | Secret client |
| `OIDC_LABEL` | `Microsoft` | Libellé du bouton « Se connecter avec … » |
| `OIDC_REDIRECT_URI` | dérivée | Vide = `<URL de la console>/api/v1/auth/oidc/callback` |
| `OIDC_GROUPS_CLAIM` | `groups` | Revendication du jeton qui porte les groupes |
| `OIDC_PROXY_URL` | vide | Proxy HTTP des seuls appels au fournisseur |
| `OIDC_TIMEOUT_SECONDS` | `10` | Délai d'attente des appels au fournisseur (1 à 60) |
| `WEBHOOK_ALLOWED_HOSTS` | vide | Hôtes admis bien qu'internes, `http://` compris |
| `WEBHOOK_PROXY_URL` | vide | Proxy HTTP des seuls envois de webhooks |
| `WEBHOOK_TIMEOUT_SECONDS` | `10` | Délai d'attente d'un envoi (1 à 60) |
| `WEBHOOK_MAX_ATTEMPTS` | `30` | Tentatives avant abandon, environ une journée (1 à 100) |
| `WEBHOOK_DELIVERY_RETENTION_DAYS` | `30` | Conservation de l'historique des envois |
| `TREND_RETENTION_DAYS` | `760` | Conservation des photos quotidiennes du parc (400 à 3 650) |
| `ALERT_REBOOT_PENDING_DAYS` | `7` | Jours avant l'alerte « redémarrage en attente ». Valeur initiale |
| `ALERT_UNENCRYPTED_SCOPE` | `laptops` | Postes visés par l'alerte « volume non chiffré » (`laptops` ou `all`). Valeur initiale |
| `ALERT_WARRANTY_DAYS` | `30` | Jours avant la fin de garantie pour l'alerte. Valeur initiale |
| `ALERT_RETENTION_DAYS` | `400` | Conservation des alertes résolues |
| `COMPLIANCE_PATCH_GRACE_DAYS` | `14` | Délai avant qu'un correctif critique ou important en attente fasse échouer le contrôle. Valeur initiale |
| `LICENSE_EXPIRY_DAYS` | `60` | Jours avant l'échéance où une licence est « bientôt échue ». Valeur initiale |
| `CONSOLE_TIMEZONE` | `Pacific/Tahiti` | Fuseau des planifications. Valeur initiale |
| `SCHEDULE_COMMAND_TTL_MINUTES` | `180` | Attente par défaut d'une commande planifiée (10 à 1 440) |
| `SCHEDULE_RUN_RETENTION_DAYS` | `180` | Conservation de l'historique des exécutions |
| `REPORTS_ENABLED` | `false` | Ouvre le formulaire de signalement sans compte. Valeur initiale |
| `REPORT_RETENTION_DAYS` | `90` | Conservation d'un signalement traité, contact compris |
| `APPROVAL_ENABLED` | `false` | Approbation à deux des actions de masse. Valeur initiale |
| `APPROVAL_THRESHOLD` | `40` | Nombre de postes au-delà duquel l'approbation s'applique. Valeur initiale |
| `APPROVAL_TTL_HOURS` | `24` | Validité d'une demande (1 à 168). Valeur initiale |
| `APPROVAL_RETENTION_DAYS` | `180` | Conservation d'une demande close |
| `DIRECTORY_VERIFY` | `off` | Lecture de l'annuaire : `off`, `relay` ou `ldap` |
| `DIRECTORY_SYNC_MINUTES` | `60` | Intervalle entre deux lectures (5 à 1 440) |
| `DIRECTORY_STALE_HOURS` | `72` | Au-delà, un domaine non relu est « périmé » |
| `DIRECTORY_CONFIRM_MOVES` | `20` | Déplacements de postes au-delà desquels une confirmation est demandée |
| `DIRECTORY_SITE_WINDOW_MINUTES` | `30` | Mode `relay` : durée pendant laquelle l'adresse d'un lecteur désigne son site |
| `LDAP_URL` | vide | Contrôleurs d'un domaine, séparés par des virgules (`ldaps://` ou `ldap://` + StartTLS) |
| `LDAP_BIND_DN` | vide | Compte de service en lecture seule |
| `LDAP_BIND_PASSWORD` | vide | Son mot de passe |
| `LDAP_BASE_DN` | vide | Racine des objets ordinateurs lus |
| `LDAP_CA_FILE` | vide | AC des contrôleurs (PEM, montée dans `backend` et `worker`) ; vide = AC du système |
| `LDAP_ALLOW_PLAINTEXT` | `false` | Autorise `ldap://` sans StartTLS (déconseillé) |
| `LDAP_TIMEOUT_SECONDS` | `15` | Délai par opération LDAP (1 à 300) |
| `WOL_RELAY_UNVERIFIED_GRACE_SECONDS` | `180` | Attente d'un relais Wake-on-LAN non situé sur le site de la cible (0 à 3 600) |
| `WOL_RELAY_VERIFIED_ONLY` | `false` | `true` : un relais non situé ne relaie pas |
| `ATTACHMENTS_DIR` | `/data/attachments` | Stockage des pièces jointes (volume `attachments`) |
| `ATTACHMENT_MAX_BYTES` | `5242880` | Taille maximale d'une pièce jointe (65 536 à 7 340 032) |
| `ATTACHMENT_QUOTA_BYTES` | `2147483648` | Total des pièces jointes conservées ; 0 = sans plafond |
| `ATTACHMENT_RETENTION_DAYS` | `0` | Conservation des pièces jointes, 0 = illimitée. Valeur initiale |

Clés de registre de l'agent : `ReportLocalAdmins` et `ReportWingetPackages` (`REG_DWORD`, désactivées si absentes) ; propriétés MSI `REPORTLOCALADMINS` et `REPORTWINGETPACKAGES`.

## Écarts connus

- **Lecture de l'annuaire non éprouvée sur un domaine réel** (recette L5 à faire). Mode `ldap` : un seul domaine, pas de lecture incrémentale. Un lecteur compromis peut mentir pour tout son domaine. En mode `relay`, un site qui sort par plusieurs accès Internet, ou une adresse de sortie partagée (CGNAT), fausse la reconnaissance des relais Wake-on-LAN ; derrière un VPN qui traduit les adresses, le mode `ldap` ne peut plus les vérifier.
- **Remontée winget à valider sur un poste réel** avant de l'activer sur le parc. winget tronque les noms longs : les lignes à identifiant coupé sont ignorées.
- **Windows 11** : le processeur reste « à vérifier » ; un Windows Server n'a pas de verdict. **Fin de support Windows** : la table est tenue dans le code, un système non reconnu n'est jamais signalé et les ESU payantes sont inconnues.
- **Restauration des pièces jointes** décrite mais pas encore rejouée sur un serveur Docker.
- **Coût de la photo horaire des tendances** à mesurer sur un parc réel.
- **Signalements** : aucun e-mail ni section du résumé pour un nouveau signalement (le badge du menu en tient lieu) ; le formulaire ne marche que depuis un réseau qui voit la console.
- **Non livré** : WebAuthn, SAML ; synchronisation des comptes de l'annuaire ; rapport de tendances périodique (PDF, e-mail) ; export et historique des licences ; carte adaptative Teams ; webhook pour l'issue d'une approbation ; pièces jointes ailleurs que sur une ligne du journal ; intégration GLPI (reportée).

## Migrations

| Migration | Contenu |
|---|---|
| `0048` | Alertes par poste (`machine_alerts`) ; début du redémarrage en attente (`machines.wu_reboot_required_since`), fixé à l'heure de la mise à jour pour les postes déjà en attente ; consignes codées des vérifications (`machine_checks.instructions_code`, `instructions_params`) |
| `0049` | Matériels (`assets`) : achat, garantie, statut, prêt, jeton de l'étiquette QR |
| `0050` | Planifications (`schedules`, `schedule_runs`) ; exécution d'origine d'une commande (`commands.schedule_run_id`, `schedule_stage`) |
| `0051` | Priorité, catégorie et échéance des vérifications (« normal » pour les existantes) ; signalements (`reports`) |
| `0052` | Conformité : pare-feu, administrateurs locaux, synthèse (`machines.firewall_*`, `local_admins`, `compliance_*`, `winget_reported_at`) ; mises à jour winget (`inventory_winget_packages`) |
| `0053` | Lecture de l'annuaire (`directory_domains`, `directory_records`, `machines.directory_*`, `dir_*`) ; aucun poste lecteur |
| `0054` | Date depuis laquelle un correctif critique attend (`machines.wu_critical_pending_since`), remplie depuis `windows_updates` |
| `0055` | Domaine et SID d'un poste lecteur ; un seul domaine par nom NetBIOS, à la casse près |
| `0056` | Licences logicielles (`licenses`) |
| `0057` | Double authentification : secret et échecs (`users`), codes de secours (`user_backup_codes`), étape de connexion (`login_challenges`), obligation par groupe (`groups.mfa_required`, faux), méthode de connexion des sessions (`auth_sessions.auth_method`, « password ») |
| `0058` | Connexion OIDC : origine du compte (`users.auth_source`, « local »), identité dans l'annuaire (`oidc_issuer`, `oidc_subject`), connexions en cours (`oidc_logins`), groupes reliés (`group_idp_links`) |
| `0059` | Webhooks (`webhooks`, `webhook_deliveries`) et jetons d'API hachés (`api_tokens`) |
| `0060` | Tendances (`trend_days`, `trend_snapshots`) ; trois index sur `commands`, `machine_checks` et `interventions`, qui bloquent les écritures pendant leur création ; PostgreSQL 15 au moins |
| `0061` | Approbations (`approval_requests`, `approval_request_machines`) ; trace de l'approbation sur `schedules`. Au retour en arrière, les planifications « à approuver » sont désactivées |
| `0062` | Pièces jointes (`intervention_attachments`) et procédures (`procedures`) ; procédures accordées au groupe Techniciens. Le retour en arrière supprime procédures et pièces jointes (les fichiers restent sur le volume) |
| `0063` | Version HTML des e-mails en file (`email_outbox.html`) |
| `0064` | Dernière adresse IP d'un poste (`machines.last_client_ip`, `last_client_ip_at`) ; relais de réveil vérifié (`commands.relay_verified`) |

La migration `0055` échoue seulement sur une base passée par une version intermédiaire qui aurait enregistré deux domaines de même nom NetBIOS à la casse près ; en venant de la v1.2.1, la table est vide.

Le backend applique les migrations à son démarrage.
