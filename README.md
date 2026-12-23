# Tia'i

*English version: [README.en.md](README.en.md)*

[![CI](https://github.com/Natimai-Solutions/natimai-Tiai/actions/workflows/ci.yml/badge.svg)](https://github.com/Natimai-Solutions/natimai-tiai/actions/workflows/ci.yml)
[![Couverture backend](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/jburckel/80b72bc52448a36bc1a08370a68c88a1/raw/tiai-coverage-backend.json)](https://github.com/Natimai-Solutions/natimai-Tiai/actions/workflows/ci.yml)
[![Couverture frontend](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/jburckel/80b72bc52448a36bc1a08370a68c88a1/raw/tiai-coverage-frontend.json)](https://github.com/Natimai-Solutions/natimai-Tiai/actions/workflows/ci.yml)

> **Console de gestion de parc informatique** — pilotage centralisé d'un parc de postes Windows.
>
> *« Tīa'i »* — en reo tahiti : *gardien, vigile, garder, protéger.*

Tia'i collecte l'état des postes Windows d'un parc, déclenche des actions à
distance et présente le tout dans une console web. Un agent léger, déployé par
GPO, interroge le serveur à intervalle régulier : le serveur ne se connecte
jamais aux postes, ce qui traverse NAT et pare-feu sans ouvrir de flux entrant et
gère naturellement les postes éteints.

## Aperçu visuel

![Tableau de bord Tia'i](images/Dashboard.png)

![Liste des postes Tia'i](images/Postes.png)

![Mes tâches : vérifications affectées et maintenances à faire](images/MesTaches.png)

![Une salle : ses postes, son cycle et son responsable de maintenance](images/Salle.png)

![Fiche d'un poste, onglet Historique : maintenance et journal des interventions](images/FichePosteHistorique.png)

![Groupes de droits, dont un limité à un bâtiment](images/Groupes.png)

![Un paquet winget et le suivi de son déploiement sur une salle](images/Paquet.png)

## Fonctionnalités

- **Microsoft Defender** — état des signatures et de la protection temps réel,
  historique des menaces, scan rapide ou complet et mise à jour des signatures
  déclenchables à distance, sur un poste ou sur tout le parc.
- **Windows Update** — mises à jour en attente poste par poste, installation à
  distance (pilotes inclus ou non), redémarrage requis signalé puis déclenché sur
  décision explicite — jamais automatiquement. Réinitialisation des composants
  Windows Update (procédure Microsoft) pour un poste qui ne se met plus à jour
  du tout.
- **Maintenance & diagnostic** — un catalogue fermé de commandes Windows
  courantes (stratégies de groupe, cache DNS, horloge, spouleur d'impression,
  vérification d'intégrité et de disque) et deux diagnostics en lecture seule
  dont la sortie s'affiche dans la console.
- **Alimentation** — redémarrage et arrêt à distance, chacun derrière une
  confirmation, annoncés à l'utilisateur connecté soixante secondes à l'avance et
  rationnés par l'agent lui-même. Et le retour : un réveil **Wake-on-LAN** émis
  par le serveur — le poste est éteint, il n'a plus d'agent à qui parler — vers
  l'adresse de diffusion de son propre sous-réseau, sur un poste ou sur toute une
  salle. Serveur hébergé loin des postes ? Le réveil est **relayé par un poste
  voisin** : le premier poste allumé du même emplacement à contacter le serveur
  émet le paquet magique à sa place.
- **Emplacements, bâtiments et salles** — chaque agent peut déclarer où se
  trouve son poste (« Lycée de Tamanui »), par sa configuration ou par le
  registre, donc par GPO. La liste des postes se filtre et se trie par
  emplacement, une commande peut viser tout un site, et c'est ce qui dit au
  relais Wake-on-LAN quel poste est sur le bon fil. La console range ensuite
  les postes par **bâtiment et salle** : un bâtiment porte l'emplacement, une
  salle en hérite, et un poste dont l'agent déclare un autre emplacement que sa
  salle est **signalé** — une GPO mal ciblée ou un poste déménagé sans sa
  salle — jamais refusé. À la main, ou **depuis l'annuaire** : l'agent remonte
  l'unité d'organisation de son objet ordinateur et son attribut Emplacement,
  et le serveur en fait des salles (`ROOM_SOURCE`).
- **Vérifications demandées** — « va voir ce poste » : une demande avec des
  consignes, affectée à quelqu'un ou laissée à prendre, une seule ouverte par
  poste, close avec une note datée qui reste sur la demande et s'inscrit dans
  l'historique du poste. Chacun retrouve les siennes dans « Mes tâches ».
- **Maintenance** — un cycle par défaut pour le parc, à surcharger par salle ou
  par poste (ou à exclure), un responsable aux mêmes trois niveaux, et pour
  chacun sa liste de salles et de postes à faire, en retard ou à échéance. Une
  séance se saisit d'un coup pour toute une salle : une observation générale,
  une case et une note par poste, et chaque poste repart pour un cycle avec sa
  ligne dans son historique. Transmettre une maintenance, c'est changer son
  responsable.
- **Historique des interventions** — chaque poste porte son journal : panne,
  installation logicielle, mise à niveau, maintenance, vérification, saisi
  depuis sa fiche avec une date qui peut être antérieure à la console, lu de
  haut en bas comme un cahier. Les suppressions sont tracées.
- **Alertes** — huit règles évaluées par le serveur toutes les cinq minutes
  sur ce que les postes remontent déjà : disque système presque plein, disque
  en mauvaise santé, volume système non chiffré (portables par défaut),
  redémarrage en attente depuis trop longtemps, **Windows hors support**
  (selon la version et l'édition : Pro, Éducation, LTSC), logiciel interdit
  installé, poste sans contact, garantie bientôt terminée. Une alerte s'ouvre
  et se résout toute seule, avec sa date ; elle est sur la fiche du poste, sur
  une page qui les range par règle, dans le résumé quotidien, et peut ouvrir
  une vérification sur le poste. Un disque en mauvaise santé est signalé par
  e-mail sur le moment. Règles, seuils et liste des logiciels interdits se
  règlent dans les Paramètres.
- **Actifs** — ce que le poste ne sait pas de lui-même : n° d'inventaire,
  date d'achat, date de mise en service, fournisseur, fin de garantie, prix, statut (en stock, en
  service, en réparation, prêté, réformé) et prêts. Saisis sur la fiche, ou
  **importés** d'un CSV ou d'un classeur Excel rapproché sur les numéros de
  série, avec un aperçu avant écriture. Le matériel sans agent —
  vidéoprojecteurs, imprimantes, écrans — a sa place dans les salles, ou se
  **rattache à un poste** comme périphérique (écran, station d'accueil,
  webcam…) : il en suit alors la salle, et garde son étiquette et son
  historique s'il change de poste. Les **écrans externes** que l'agent voit
  branchés (marque, modèle, n° de série, année de fabrication) se rattachent
  d'eux-mêmes ; ils ne sont jamais détachés automatiquement. Chaque matériel
  porte un **état physique** (bon état, usé, défectueux) en plus de son
  statut. Des
  **étiquettes QR** s'impriment par lot ou par salle ; scannées, elles ouvrent
  la fiche du poste ou du matériel. L'âge du parc se compte depuis la date de mise en service, à défaut
  la date d'achat, à défaut une estimation lue sur le poste (au plus tôt : date
  du BIOS, installation de Windows, premier contact) ; un poste réformé sort
  des compteurs et des alertes, et la fiche dit si le matériel peut passer à
  **Windows 11**. Droit à part (`asset`), pour que le prix d'achat ne soit pas
  lu de tous.
- **Signalements** — l'étiquette QR d'un poste ouvre, à qui la scanne sans
  compte, un formulaire en deux langues pour signaler une panne (catégorie,
  texte, contact facultatif). Les signalements arrivent dans une file : un
  technicien les ouvre en vérification, les rattache à celle en cours ou les
  clôt. Désactivé par défaut, borné, sans rien dire du poste. Les vérifications
  ont désormais une priorité, une catégorie et une échéance.
- **Planifications** — une commande lancée plus tard ou chaque semaine, sur
  une salle, un bâtiment, une sélection ou tout le parc, à l'heure du fuseau
  de la console. Option « réveiller d'abord » et « éteindre ensuite » (seuls
  les postes réveillés, jamais une session ouverte), plages interdites pendant
  les heures de cours, et **déploiement par étapes** (salle pilote, observation,
  seuil d'échec) pour les mises à jour et les paquets. Chaque exécution
  revérifie le compte et les droits de son auteur : planifier ne permet pas de
  garder un droit perdu.
- **Conformité** — dix contrôles fermés par poste, lus « 7 sur 9 » plutôt
  qu'en note : chiffrement, Secure Boot, TPM 2.0, antivirus, correctifs
  critiques, redémarrage, Windows pris en charge, agent à jour, pare-feu,
  administrateurs locaux. Colonne et filtre de la liste, carte du tableau de
  bord, détail sur la fiche. Les **mises à jour tierces** connues de winget
  ont leur onglet sur la page Logiciels, avec la part des postes à jour. Les
  administrateurs locaux et winget ne sont relevés que si l'agent y est
  autorisé (désactivés par défaut).
- **Licences logicielles** — ce que l'établissement a le droit d'installer :
  logiciels couverts (un morceau de leur nom, toutes versions comprises),
  nombre de postes, échéance, fournisseur et référence de commande — jamais
  la clé. La page Logiciels dit « 32 installations pour 30 licences » et mène
  aux postes concernés ; les licences dépassées ou bientôt échues ont leur
  carte au tableau de bord et leur section dans le résumé quotidien.
- **Tendances** — l'évolution des compteurs du tableau de bord sur 3, 12 ou
  24 mois (photographiés chaque jour, gardés par lieu : un compte limité voit
  la somme des siens), des indicateurs mois par mois (délai de clôture des
  vérifications, maintenances à l'heure, réussite des commandes et des
  déploiements), les pannes qui reviennent par modèle ou par salle, rapportées
  au nombre de postes, et un rapport Excel. L'historique commence au
  déploiement : rien n'est inventé.
- **Approbation à deux** — en option, au-delà d'un nombre de postes (40 par
  défaut), une commande à risque (redémarrage, extinction, mises à jour,
  déploiement d'un paquet) ou une planification à risque n'est pas envoyée :
  elle attend l'accord d'un second compte qui détient les mêmes droits et voit
  tous les postes visés, sur la page « Approbations » (badge dans le menu,
  e-mail, webhook `approval.requested`). Ce qui est approuvé est la liste figée
  à la demande, revérifiée au moment d'approuver. Paramètres refuse de
  l'activer avec un seul compte capable d'approuver (activée par
  l'environnement, elle refuse alors les actions à risque au-delà du seuil).
- **Pièces jointes et procédures** — une ligne du journal d'un poste porte
  ses photos et ses PDF (dix au plus, reconnus au contenu, toujours servis en
  téléchargement) : les photos sont réduites et perdent leurs métadonnées
  (position GPS comprise) avant l'envoi ; elles sont bornées en taille, en
  quota et en durée de conservation, et entrent dans la sauvegarde
  quotidienne. Chaque modèle de poste a sa **note de procédure** (« le BIOS
  s'ouvre par F2 »), en tête de l'onglet « Historique » de chacun de ses
  postes, écrite par les techniciens qui voient tout le parc, son texte
  remplacé gardé au journal d'audit.
- **Annuaire vérifié** — en option, le serveur lit lui-même l'annuaire en LDAP
  (compte de service en lecture seule), ou des postes désignés lisent les
  objets ordinateurs de leur domaine avec leur compte machine ; les salles
  suivent cette lecture et non plus la déclaration des agents, un poste qui
  déclare autre chose que l'annuaire est signalé, et les relais Wake-on-LAN
  que le serveur situe sur le site de la cible passent en premier.
- **Vue du parc** — antivirus réellement actif sur chaque poste, y compris un
  produit tiers, adresse IP et session utilisateur ouverte : de quoi savoir qui
  est protégé, où joindre un poste et lequel est libre pour une intervention.
- **Utilisation des postes** — combien d'heures chaque poste a été allumé sur
  une fenêtre glissante, sept jours par défaut. Le tableau de bord compte les
  postes **peu utilisés** et ceux **toujours allumés**, la liste se filtre et
  se trie sur ces heures, et la fiche d'un poste montre un histogramme jour par
  jour, dans le fuseau du lecteur. La fenêtre et les deux seuils se règlent
  dans les Paramètres. Rien à déployer sur les postes : le serveur déduit
  l'allumage des battements de l'agent. Deux limites connues : environ une
  minute perdue par démarrage, et une panne du serveur de plus de trois minutes
  n'est comptée pour aucun poste.
- **Supervision** — tableau de bord, recherche et filtres, repérage des postes
  disparus : sans contact depuis 30 jours (réglable), un poste passe
  « inactif », filtrable, compté au tableau de bord et dans le résumé
  quotidien. Le tableau de bord, la liste et la fiche d'un poste se
  rafraîchissent seuls, au rythme des remontées des agents.
- **E-mails, au rythme de chacun** — chaque compte choisit ce qu'il reçoit :
  rien, une alerte immédiate à chaque menace détectée, un résumé quotidien les
  jours où il y a à traiter, ou un résumé chaque matin — état du parc, antivirus
  périmés, correctifs critiques en attente. Un « rien à signaler » est aussi une
  information : c'est le réglage par défaut. Le résumé se termine par ce qui
  est *à vous* : les vérifications qu'on vous a affectées, les maintenances
  dont vous êtes responsable. Une vérification affectée est annoncée sur le
  moment. Une fois par semaine, un bilan compare le parc à la semaine
  précédente et rappelle à chaque responsable ses maintenances dues. Les
  e-mails partent en HTML avec leur version texte. Chaque e-mail passe par une file en base et est réessayé
  en cas d'incident d'envoi : un courrier décidé n'est jamais perdu. L'envoi
  (Mailgun ou n'importe quel serveur SMTP) se règle depuis la page Paramètres,
  identifiants chiffrés en base, avec un bouton d'e-mail de test.
- **Inventaire matériel et logiciel** — ce que chaque poste *est* : constructeur,
  modèle, châssis, carte mère, BIOS, processeur, barrettes et emplacements
  libres, disques (type, santé, chiffrement), volumes avec leur occupation,
  cartes réseau, cartes graphiques, écrans externes. Et ce qu'il *porte* : les logiciels
  installés, lus dans le registre comme « Applications et fonctionnalités » —
  jamais via `Win32_Product`, dont l'énumération déclenche une vérification MSI
  de chaque paquet sur chaque poste. Un catalogue à l'échelle du parc répond à
  « qui a encore Java 8 » en un clic. La liste des postes se filtre par
  constructeur, modèle, processeur, type de poste et quantité de mémoire, et
  s'exporte en **Excel** ou en CSV avec les colonnes de son choix — un jeu par
  défaut, et tout le reste de la fiche à ajouter ou retirer, à la manière d'un
  export Odoo. Collecté une fois par jour, et **envoyé seulement quand quelque
  chose a changé**.
- **Déploiement de logiciels** — installer ou désinstaller un logiciel sur un
  poste, une sélection, une salle ou tout le parc, avec le suivi poste par poste.
  Trois méthodes, chacune fermée tant qu'une GPO ne l'ouvre pas sur le poste :
  winget (liste d'identifiants autorisés en option), paquet signé par
  l'administrateur hors du serveur, ou exécutable d'un éditeur approuvé.
  L'agent vérifie l'empreinte de chaque fichier et la signature avant de lancer
  quoi que ce soit ; voir `deploy/packages/README.md`.
- **Déploiement sans friction** — un binaire unique poussé par GPO,
  auto-enrôlement des postes, HTTPS de bout en bout.

## Architecture

```
   POSTES WINDOWS                     SERVEUR (docker compose)
 ┌──────────────────┐                 ┌──────────────────────────────┐
 │  Agent Tia'i     │      HTTPS      │  Caddy (TLS + proxy)         │
 │  (service Go)    │ ──────────────► │  Backend FastAPI + worker    │
 │                  │ ◄────────────── │  PostgreSQL                  │
 └──────────────────┘    commandes    │  Console web (Quasar / Vue)  │
           ▲                          └──────────────────────────────┘
           │ déploiement GPO
```

L'agent remonte l'état du poste à chaque appel ; la **même réponse** lui rend les
commandes en attente, qu'il exécute avant d'en poster le résultat. Aucun argument
ne traverse le réseau : le serveur n'envoie qu'un identifiant de commande, dont
l'exécution est figée dans le binaire de l'agent.

## Stack technique

| Couche | Choix |
|---|---|
| **Agent** | Go — binaire statique unique, service Windows, faible empreinte |
| **Backend** | FastAPI (async) + SQLAlchemy, API REST versionnée |
| **Base de données** | PostgreSQL — y compris la file d'e-mails (outbox) et les tâches de fond |
| **Console** | Quasar / Vue 3 |
| **Infra** | docker-compose + Caddy (reverse-proxy et terminaison TLS) |

## Feuille de route

| Module | État |
|---|---|
| Microsoft Defender | 🟢 Livré |
| Maintenance & diagnostic | 🟢 Livré |
| Windows Update | 🟢 Livré |
| Déploiement logiciel (winget, paquets signés, éditeurs approuvés) | 🟢 Livré — validation sur poste réel en cours |
| Inventaire matériel / logiciel | 🟢 Livré |
| Groupes de droits | 🟢 Livré |
| Groupes limités à des emplacements, bâtiments ou salles | 🟢 Livré |
| Bâtiments, salles, classement depuis l'annuaire | 🟢 Livré |
| Historique des interventions | 🟢 Livré |
| Vérifications demandées | 🟢 Livré |
| Maintenance (cycles, responsables, séances) | 🟢 Livré |
| Alertes (règles fermées, résumé, e-mail, vérification automatique) | 🟢 Livré |
| Actifs (achat, garantie, prêts, import, étiquettes QR, Windows 11) | 🟢 Livré |
| Planifications (fenêtres, réveil et extinction, déploiement par étapes) | 🟢 Livré |
| Signalement par l'utilisateur (QR sans compte, file de tri), priorités des vérifications | 🟢 Livré |
| Conformité des postes, mises à jour tierces (winget) | 🟢 Livré |
| Lecture de l'annuaire, par le serveur (LDAP) ou par des postes désignés (salles et relais vérifiés) | 🟢 Livré — à valider sur un domaine réel |
| Licences logicielles (décompte, dépassement, échéances) | 🟢 Livré |
| Second facteur, connexion par l'annuaire (OpenID Connect) | 🟢 Livré |
| Webhooks (JSON signé, Teams, Mattermost), jetons d'API personnels | 🟢 Livré |
| Tendances, indicateurs, pannes récurrentes, rapport Excel | 🟢 Livré |
| Approbation à deux des actions de masse | 🟢 Livré |
| Pièces jointes du journal, procédures par modèle | 🟢 Livré |
| Connecteur GLPI | ⏸️ Reporté |

## Téléchargement

Chaque release publie **quatre fichiers, toujours nommés pareil**, plus leurs
empreintes. La version est dans le tag de la release, dans le binaire
(`tiai-agent.exe version`) et dans le champ *Version agent* de la console.

| | x64 (la quasi-totalité des postes) | ARM64 (Snapdragon, Surface Pro X…) |
|---|---|---|
| Agent `.exe` | [tiai-agent-windows-amd64.exe](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-amd64.exe) | [tiai-agent-windows-arm64.exe](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-arm64.exe) |
| Installateur `.msi` | [tiai-agent-windows-amd64.msi](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-amd64.msi) | [tiai-agent-windows-arm64.msi](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-arm64.msi) |

**Quel fichier prendre ?**

- **Déploiement par script de démarrage GPO** (recommandé) : le `.exe`, voir
  [deploy/gpo/](deploy/gpo/README.md). Le script le copie, l'enregistre en
  service et le met à jour à chaque redémarrage. Le script lui-même
  (`deploy/gpo/Install-TiaiAgent.ps1`) n'est pas un fichier de la release : il
  se prend dans le dépôt, au tag de la release.
- **GPO *Software Installation*, ou installation à la main sur quelques
  postes** : le `.msi`, voir [deploy/msi/](deploy/msi/README.md).
- **x64** sauf poste ARM (processeur Snapdragon) : dans le doute, `Paramètres →
  Système → Informations système → Type du système`.

Vérifier l'empreinte téléchargée contre
[SHA256SUMS.txt](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/SHA256SUMS.txt).
Les liens ci-dessus pointent toujours vers la dernière version ; chaque
version antérieure reste téléchargeable sous son tag sur la page
[Releases](https://github.com/Natimai-Solutions/natimai-tiai/releases).

## Démarrage rapide

Le serveur s'installe via [Docker](https://www.docker.com/), disponible sur
Windows, macOS et Linux
([instructions d'installation](https://docs.docker.com/get-started/get-docker/)).
Il n'est pas nécessaire de connaître Docker : une fois installé, il télécharge et démarre
tous les composants — base de données, serveur, console web — en une seule
commande, sans rien d'autre à installer sur la machine.

```bash
git clone https://github.com/Natimai-Solutions/natimai-tiai.git
cd natimai-tiai
git checkout v1.2.0         # le tag de la release visée, celle de TIAI_VERSION
cd deploy
cp .env.example .env        # renseigner les secrets et TIAI_VERSION, placer le certificat dans deploy/certs/
chmod 600 .env              # les secrets du serveur, lisibles du seul propriétaire
mkdir -p backups && chmod 700 backups   # dumps quotidiens de la base, non chiffrés
docker compose up -d        # db + backend + worker + console + caddy
```

Les images du serveur sont publiées à chaque release sur ghcr.io
(`tiai-backend`, `tiai-frontend`), sous le même numéro de version que l'agent ;
`TIAI_VERSION` choisit laquelle tourner. Le dossier `deploy/` fait partie du
serveur — le Caddyfile et le script de sauvegarde sont lus sur l'hôte, pas dans
les images — et se prend à la même version : une mise à jour change les deux.
Mise à jour et retour arrière :
[DEPLOYMENT.md](DEPLOYMENT.md#mettre-à-jour-le-serveur).

Une variante dev/tests lève la même stack sans certificat. L'agent, lui, se
déploie par GPO sur les postes et s'enrôle tout seul au premier démarrage.

Les modes TLS, les variables d'environnement du serveur et les paramètres de
l'agent sont détaillés dans [DEPLOYMENT.md](DEPLOYMENT.md).

**Prérequis** : côté serveur, [Docker](https://www.docker.com/) et un certificat
émis par une AC approuvée des postes ; côté poste, Windows avec Defender actif
et un accès réseau au serveur.

## Sécurité

- **TLS de bout en bout** entre les postes et le serveur.
- **Auto-enrôlement contrôlé** : un secret partagé ne sert qu'à s'enregistrer,
  chaque poste reçoit ensuite un token qui lui est propre, révocable, chiffré sur
  le poste.
- **Console authentifiée** (JWT), **groupes de droits** composés dans la console
  — lecture seule, techniciens, administrateurs, ou n'importe quel assemblage,
  les commandes à risque (arrêt, redémarrage, installation de mises à jour)
  étant un droit à part —, journal d'audit et limitation de débit. Un groupe
  peut être **limité à des emplacements, bâtiments ou salles** : ses membres ne
  voient et ne pilotent que ces postes, partout dans la console et dans les
  e-mails (un poste hors de portée répond « introuvable »).
- **Sessions révocables** : une connexion est une session tenue par le serveur.
  Le jeton d'accès vit un quart d'heure, en mémoire de la page ; le jeton de
  session, dans un cookie que la page ne peut pas lire, change à chaque usage, et
  sa réutilisation ferme la session. Déconnexion, fermeture d'une session depuis
  « Mon compte », changement ou réinitialisation du mot de passe, désactivation :
  l'accès est coupé à la requête suivante, pas à l'expiration d'un jeton.
- **Pas d'escalade de privilèges** : un compte n'accorde que les droits qu'il
  détient lui-même. Gérer les comptes ne permet ni de se fabriquer un
  administrateur, ni de toucher — modifier, désactiver, réinitialiser — un compte
  plus puissant que soi ; seuls les administrateurs ont la main sur tout.
- **Connexion sans fuite d'information** : même réponse et même temps de calcul
  pour une adresse inconnue, un compte désactivé ou un mauvais mot de passe ;
  adresses e-mail insensibles à la casse.
- **Double authentification** (TOTP) depuis « Mon compte », avec dix codes de
  secours ; imposable par groupe. Elle n'est demandée qu'après un mot de passe
  exact, et le mot de passe seul n'ouvre rien ; codes à usage unique, verrou
  après cinq codes faux, secrets chiffrés en base.
- **Connexion par l'annuaire** (OpenID Connect, Entra ID d'abord), désactivée
  par défaut : les groupes de l'annuaire donnent les groupes de la console, un
  compte local reste toujours là pour le cas où l'annuaire est injoignable.
- **Jetons d'API personnels** pour les scripts : droits et portée du compte, en
  lecture seule par défaut, à durée bornée, révocables, jamais sur le compte
  lui-même. **Webhooks sortants** signés, dont les adresses du réseau interne
  sont refusées : le serveur ne sert pas de rebond.
- **Catalogue de commandes fermé** : aucun exécuteur de scripts, aucune
  modification du registre, des fichiers, du pare-feu ou des comptes — un serveur
  compromis ne peut déclencher que les actions prévues.
- **Une commande à la fois par poste** : une même commande n'est pas remise en
  file tant que la précédente n'a pas rendu son verdict, et l'arrêt comme le
  redémarrage — les seules actions qui puissent coûter son travail à un
  utilisateur — sont en outre rationnés par l'agent lui-même, sur le poste, hors
  de portée du serveur.
- **Commandes périssables** : une commande non distribuée expire au bout d'une
  heure — délai réglable — et n'est plus jamais remise à un agent. Un poste
  rallumé après trois semaines ne rejoue pas ce qu'on lui avait demandé
  entre-temps ([cycle de vie](backend/README.md#cycle-de-vie-dune-commande)).
- **Binaire agent et installateur signés** (Authenticode, horodatés) par la
  chaîne de release, avec le certificat de signature de code fourni au dépôt —
  celui de l'AC interne pour un parc en domaine
  ([DEPLOYMENT.md](DEPLOYMENT.md#signature-de-lagent-authenticode)).
- **Charges utiles bornées** : chaque requête est plafonnée à 8 Mo par le
  reverse-proxy, et le serveur borne chaque liste et chaque chaîne qu'un agent
  remonte — un agent défaillant ou hostile ne peut pas remplir la base.
- **Journal d'audit consultable** dans la console : comptes, droits, salles,
  fusions de postes, réinitialisations de mot de passe — qui, quand, sur quoi.

Pour signaler une vulnérabilité, contactez
[Natimai Solutions](https://www.natimai.solutions/contact) plutôt que d'ouvrir
une issue publique.

## Documentation

- [DEPLOYMENT.md](DEPLOYMENT.md) — déploiement, TLS, configuration du serveur et
  de l'agent.
- [deploy/packages/README.md](deploy/packages/README.md) — déploiement
  logiciel : activation par GPO, création et signature des paquets, suivi.
- Chaque composant a son propre README : [agent/](agent/README.md),
  [backend/](backend/README.md), [frontend/](frontend/README.md).
- Le dossier [dev/](dev/) rassemble les documents de conception et de suivi du
  projet, pour qui veut le détail des choix techniques — dont
  [plan-salles-maintenance-interventions.md](dev/plan-salles-maintenance-interventions.md)
  pour les groupes de droits, les salles, les vérifications, la maintenance et
  l'historique des interventions. Les rapports d'audit, les chantiers non
  livrés et le reste à faire n'y sont pas : ils sont tenus dans un dépôt
  privé (`internal-docs`, dossier `tiai/`), que ces documents citent par
  son chemin.

## Licence

Distribué sous licence **Apache 2.0**. Voir [LICENSE](LICENSE) pour le texte complet.

```
Copyright 2026 Natimai

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0
```
