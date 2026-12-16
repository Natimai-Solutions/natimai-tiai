# Tia'i — Agent (Windows)

*English version: [README.en.md](README.en.md)*

Service Windows léger, déployé par GPO, qui interroge le serveur (polling),
remonte l'état Defender, l'antivirus enregistré (tiers compris), la session
utilisateur ouverte, l'adresse IP et l'état **Windows Update** du poste, et
exécute les commandes demandées depuis la console : scan / mise à jour des
signatures Defender, recherche et installation des mises à jour Windows,
redémarrage, et un catalogue fermé de commandes de maintenance et de diagnostic
Windows.

## Layout

```
main.go                    commandes CLI (run / init-config / install / repair / uninstall / start / stop / status / version)
internal/
  config/    config ProgramData (config.yaml) + surcharge registre (HKLM\SOFTWARE\Tiai) ; token chiffré DPAPI (token.dat) ; emplacement du poste ; proxy
  dpapi/     wrapper DPAPI (CryptProtectData, scope machine) ; passthrough hors Windows
  identity/  résolution identité (SMBIOS UUID via WMI / repli UUID agent) + empreinte (MachineGuid registre, TPM EK best-effort)
  sysinfo/   hostname / domaine AD / version OS
  api/       client HTTP (enroll / heartbeat / result)
  collector/ Defender : état + menaces via WMI (ROOT\Microsoft\Windows\Defender) ; scans + MAJ via PowerShell
             antivirus enregistré (tiers compris) via WMI (root\SecurityCenter2), lecture seule
             session utilisateur ouverte via l'API WTS (wtsapi32)
             adresse IP principale via GetAdaptersAddresses (iphlpapi)
             maintenance/diagnostic : catalogue fermé d'outils System32 (maintenance*.go)
             Windows Update : API COM WUA pilotée en PowerShell, sortie JSON (wu*.go)
             redémarrage : shutdown.exe /r /t 60 (system*.go)
             relais Wake-on-LAN : paquet magique diffusé sur les sous-réseaux du poste (wol.go)
  queue/     file locale durable (résultats de commandes non remis) + back-off
  logging/   log fichier (agent.log, rotation simple) + niveau INFO/DEBUG
  service/   service Windows (golang.org/x/sys/windows/svc) ; install/repair restreignent aussi les ACL (via acl/)
  acl/       DACL SYSTEM + Administrateurs sur HKLM\SOFTWARE\Tiai et %ProgramData%\Tiai (mêmes SDDL que MSI/GPO)
  winpath/   chemins absolus des binaires système (System32, powershell.exe) — jamais le PATH
  agent/     boucle de polling + exécution des commandes
  msg/       messages propres de l'agent : code + paramètres pour la console, texte français à côté
  models/    types de la couche transport
```

## Accès Defender (plan §2.6)

- **Lecture** (état, menaces) via **WMI** — pas de spawn de process par cycle :
  `MSFT_MpComputerStatus`, `MSFT_MpThreatDetection` + `MSFT_MpThreat` (jointure par `ThreatID`).
- **Actions** (scans, MAJ signatures) via **PowerShell** : `Start-MpScan`, `Update-MpSignature` —
  `powershell.exe` lancé par son chemin absolu
  (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`), jamais par le `PATH`.
- `AMRunningMode` est remonté avec l'état : c'est lui qui distingue « Defender
  éteint » de « Defender **passif** parce qu'un antivirus tiers a pris le relais »
  (`Normal` / `Passive` / `SxS Passive Mode` / `EDR Block Mode` ; vide avant
  Windows 10 1903, où la propriété n'existe pas).

### Délais des commandes Defender

Le worker de commandes est **séquentiel** : un scan qui ne rend jamais la main
(moteur Defender bloqué sur une mise à jour de définitions ratée, hôte
PowerShell coincé sur un fournisseur WMI) gelait toutes les commandes suivantes
du poste — un `reboot` compris — pour la vie du service. Chaque commande
Defender a donc un délai maximal, comme le catalogue de maintenance :

| Type | Délai max | `running` | Pourquoi |
|---|---|---|---|
| `quick_scan` | 1 h | — | quelques minutes en temps normal : au-delà, le scan est bloqué, pas lent |
| `full_scan` | `defender_full_scan_timeout_seconds`, **8 h** par défaut | oui | lit tous les fichiers de tous les disques fixes, bridé par Defender pour laisser le poste utilisable : minutes sur un petit SSD, heures sur un gros disque mécanique. Une journée de travail couvre le bas de cette fourchette tout en libérant le worker le jour même |
| `update_signatures` | 30 min | — | un téléchargement de définitions (paquet complet au pire), même budget qu'une recherche WU |

Comme pour `wu_install_timeout_seconds`, seul le budget qui dépend du parc —
taille et type des disques — est réglable (YAML ou valeur registre
`DefenderFullScanTimeoutSeconds`) ; les deux autres sont des détecteurs de
blocage. `full_scan` poste désormais le statut intermédiaire `running` : la
console affichait « transmise » pendant toute la durée du scan.

Au délai, PowerShell est tué et la commande échoue avec un message qui nomme le
budget et la marche à suivre (« délai dépassé : l'analyse complète Defender ne
s'est pas terminée en 8 h. … augmenter defender_full_scan_timeout_seconds … »).
Tuer le client **libère le worker sans forcément arrêter le scan**, qui tourne
dans le service Defender et peut aller à son terme : le message invite à
vérifier la date de dernière analyse avant de relancer, un scan lancé par-dessus
un scan en cours n'obtenant que « une analyse est déjà en cours ». Un arrêt du
service, lui, est remonté comme une interruption et non comme un dépassement.

## Commandes de maintenance à distance

Au-delà de Defender, l'agent exécute un **catalogue fermé** de commandes de
maintenance et de diagnostic Windows (cf. `plan-commandes-distantes.md`).

**Le catalogue *est* le modèle de sécurité.** Le serveur n'envoie qu'un
**identifiant de type** — `{id, type}`, protocole inchangé : **aucun argument ne
traverse le réseau**. L'exécutable et ses arguments fixes sont dans la table
[`maintenanceCatalogue`](internal/collector/maintenance.go), à l'intérieur du
binaire de l'agent. Un serveur compromis ne peut donc déclencher que l'une de ces
onze actions, jamais du code arbitraire. Sont **exclus par principe**, et ne
doivent pas être réintroduits au fil de l'eau : tout exécuteur de scripts libre,
et toute modification du registre, des fichiers, du pare-feu ou des comptes.

**Une seule exception, bornée** : le réveil relayé (`wake_on_lan`, voir « Relais
Wake-on-LAN » plus bas) porte l'adresse MAC du poste à réveiller — un champ
`target_mac` sur la commande. L'agent la lit comme une adresse EUI-48 et rien
d'autre (six octets ou refus), ne prend **jamais** la destination au serveur
(diffusion sur ses propres sous-réseaux, UDP/9) et ne fait d'elle qu'un paquet
magique. Le pire qu'un serveur compromis obtienne est le réveil de machines du
segment du relais, c'est-à-dire la fonction.

| Type | Commande | Famille | Délai max | `running` |
|---|---|---|---|---|
| `gpo_update` | `gpupdate /target:computer /force` | Maintenance | 5 min | — |
| `flush_dns` | `ipconfig /flushdns` | Maintenance | 5 min | — |
| `time_resync` | `w32tm /resync` | Maintenance | 5 min | — |
| `cert_pulse` | `certutil -pulse` | Maintenance | 5 min | — |
| `spooler_reset` | arrêt spouleur → purge de la file → redémarrage (natif Go) | Maintenance | 5 min | — |
| `sfc_scan` | `sfc /scannow` | Intégrité | 30 min | oui |
| `dism_restore_health` | `dism /online /cleanup-image /restorehealth` | Intégrité | 2 h | oui |
| `dism_component_cleanup` | `dism /online /cleanup-image /startcomponentcleanup` | Disque | 1 h | oui |
| `chkdsk_scan` | `chkdsk /scan` | Disque | 1 h | oui |
| `gpo_report` | `gpresult /r /scope:computer` | **Diagnostic** | 5 min | — |
| `net_config` | `ipconfig /all` | **Diagnostic** | 5 min | — |

S'y ajoutent les quatre commandes de la Phase 2, décrites en détail plus bas :

| Type | Effet | Famille | Délai max | `running` |
|---|---|---|---|---|
| `wu_scan` | recherche WU immédiate + rafraîchit l'état remonté | Windows Update | 30 min | — |
| `wu_install` | installe les MAJ **logicielles** (pilotes exclus) | Windows Update | 2 h (réglable) | oui |
| `wu_install_full` | installe les MAJ **et les pilotes** | Windows Update | 2 h (réglable) | oui |
| `wu_reset` | arrêt des 4 services WU → renommage de `SoftwareDistribution` et `catroot2` → redémarrage (natif Go) | Windows Update | 10 min | oui |
| `reboot` | `shutdown /r /t 60` avec message à l'utilisateur | Alimentation | 1 min | — |
| `shutdown` | `shutdown /s /t 60` avec message à l'utilisateur | Alimentation | 1 min | — |

Notes de périmètre :

- `gpupdate` tourne en `/target:computer` : l'agent est `LocalSystem`, il n'y a
  pas de ruche utilisateur à rafraîchir — le libellé de la console l'assume.
- `chkdsk /scan` est l'analyse **en ligne** : elle signale sans réparer, donc
  sans immobiliser le poste. La réparation (`/spotfix`) est hors catalogue.
- `spooler_reset` passe par le **gestionnaire de services** plutôt que par
  `net stop spooler` : l'API dit l'état réel du service au lieu d'une phrase
  localisée, et permet d'**attendre** l'arrêt effectif avant de supprimer les
  fichiers — sinon la purge court après un service qui n'a pas encore lâché ses
  handles. Seuls les `.spl` et `.shd` sont supprimés ; le service est redémarré
  même si la purge a échoué.
- `wu_reset` est la procédure Microsoft « Réinitialiser les composants Windows
  Update », écrite en natif pour les mêmes raisons que `spooler_reset` : le
  gestionnaire de services dit l'état réel et permet d'**attendre** l'arrêt
  effectif avant de renommer — un dossier encore ouvert ne se renomme pas. Trois
  règles d'ordonnancement portent la sûreté de l'ensemble : les renommages
  n'ont lieu qu'une fois **tous** les services arrêtés ; un service qui n'a pas
  pu être arrêté **annule** les renommages plutôt que de les laisser échouer un
  par un ; les services sont redémarrés quoi qu'il arrive au milieu. Seuls les
  services que la commande a effectivement arrêtés sont relancés — `wuauserv` et
  `msiserver` démarrent à la demande, et un service désactivé par GPO doit le
  rester. Un `.old` laissé par une exécution précédente est supprimé avant le
  renommage : le `ren` de l'article échoue à la deuxième exécution, alors que
  rejouer la procédure sur un poste récalcitrant est le cas normal.
- Écartés du `wu_reset`, bien qu'ils figurent dans des variantes plus anciennes
  ou tierces de la même recette : le ré-enregistrement des DLL WU par `regsvr32`
  (sans effet depuis Windows 8), `netsh winsock reset` et la réécriture des
  descripteurs de sécurité par `sc sdset`. Aucun n'est nécessaire sur une
  version supportée, et chacun est plus difficile à défaire que l'ensemble de ce
  que fait la commande.
- `netsh winsock reset` reste écarté : il exige un redémarrage derrière. La
  commande `reboot` existe désormais, mais elle est déclenchée **à part et
  explicitement** — enchaîner l'un sur l'autre reviendrait à redémarrer un poste
  sans que personne l'ait demandé.

### Rationnement de l'alimentation (`reboot`, `shutdown`)

`reboot` et `shutdown` sont les deux seules commandes dont l'effet survit au
processus qui les exécute, et les seules qui puissent coûter son travail à un
utilisateur. La console demande une confirmation et le serveur refuse d'en mettre
une seconde en file tant que la première n'est pas terminée — mais ni l'une ni
l'autre ne tourne sur le poste concerné. L'agent tranche donc lui-même
([`internal/agent/power.go`](internal/agent/power.go)), là où ni une erreur de
console, ni une file dupliquée, ni un serveur compromis ne peuvent l'atteindre.
Même raisonnement que le catalogue fermé : c'est l'agent qui décide de ce qu'il
fait réellement.

**Une seule garde pour les deux**, et non une par commande : ce qui est rationné,
c'est le poste qui tombe. Un poste qui vient de redémarrer ne doit pas plus être
arrêté que redémarré à nouveau. Le `shutdown` rend l'argument plus net que le
`reboot` ne l'a jamais été : le serveur sait désormais réveiller un poste par
Wake-on-LAN, donc un `shutdown` resté en file rencontrerait la machine qu'il
vient de réveiller et l'éteindrait aussitôt, en boucle et sans témoin.

Deux règles, et un refus est remonté en **échec** avec son motif — jamais un
succès silencieux :

- **10 minutes minimum entre deux opérations d'alimentation.** Mesuré sur la
  *durée de fonctionnement* du poste (`GetTickCount64`) autant que sur la mémoire
  du processus : un agent qui ne se souviendrait que de ses propres redémarrages
  oublierait chacun d'eux au moment où ça compte, puisque le redémarrage emporte
  le processus. Une file qui re-proposerait un `reboot` boucherait sinon le poste
  indéfiniment, chaque démarrage effaçant la trace du précédent. Une lecture
  d'uptime en échec ne bloque pas : c'est une règle de rationnement, pas une
  frontière de sécurité.
- **Un arrêt ou un redémarrage programmé bloque tout le reste du catalogue**
  pendant 5 min. Le worker exécute les commandes une à une, donc une commande
  longue mise en file *après* un `reboot` ne peut pas démarrer avant lui — mais un
  `reboot` mis en file *avant* elle rend la main en quelques millisecondes, et la
  machine tombe alors soixante secondes après le début d'un `dism` en train de
  réécrire le magasin de composants. L'ordre protège dans un sens seulement ;
  cette règle protège l'autre. Bornée à 5 min parce qu'une opération peut être
  annulée (`shutdown /a`) : passé ce délai l'agent reprend son fonctionnement
  normal. Le motif du refus nomme l'opération en attente — « un arrêt de ce poste
  est déjà programmé » — plutôt qu'un type de commande.

`/s` et non `/p` ni `/f` : un arrêt qui saute la notification, ou qui ferme les
applications de force sans leur demander, est exactement ce que le délai de 60 s
existe pour éviter. Le poste s'éteint dans les deux cas ; seule change la chance
laissée à l'utilisateur d'enregistrer son travail. Pas de `/hybrid` non plus : un
poste arrêté avec le démarrage rapide de Windows laisse sa carte réseau dans un
état où le Wake-on-LAN est peu fiable, et la console proposerait alors un réveil
qui marche sur certains postes et pas sur d'autres.

> **Le réveil (`wake_on_lan`) ne passe pas par l'agent** et ne figure pas dans ce
> catalogue : le poste visé est éteint. C'est le serveur qui émet le paquet
> magique — cf. `backend/app/features/wol/`. Ce que l'agent y apporte, c'est
> l'adresse MAC (§ « Adresse IP & MAC »).

**Chemins absolus, jamais le `PATH`.** Chaque exécutable est résolu en
`%SystemRoot%\System32\<exe>`. L'agent tourne en `LocalSystem` : un répertoire
inscriptible placé avant System32 dans le `PATH` transformerait sinon chacune de
ces commandes en exécution de code SYSTEM. La règle vaut pour **tout** ce que
l'agent lance, PowerShell compris (scans Defender, Windows Update, lecture du
TPM) : la résolution est centralisée dans
[`internal/winpath`](internal/winpath/winpath.go), et aucun appel ne doit
redonner un nom nu comme `"powershell"` à `exec`.

**Encodage : il n'y en a pas un, il y en a quatre.** C'est le piège de ce
chantier, et il est mesuré et non supposé (Windows 11 français, sortie capturée
dans un tube) :

| Outil | Écrit en | Comment c'est traité |
|---|---|---|
| `ipconfig`, `w32tm`, `gpupdate`, `chkdsk` | page de codes **OEM** (CP850) | conversion `MultiByteToWideChar(CP_OEMCP)` — le défaut |
| `certutil` | page de codes **ANSI** (CP1252) | déclaré `encANSI` dans le catalogue |
| `gpresult`, `dism` | **UTF-8** | détecté automatiquement : l'UTF-8 s'auto-identifie |
| `sfc` | **UTF-16LE** entrelacé de nuls | déclaré `encUTF16LE`, *et vérifié* sur les octets |

Ce n'est **pas** la page de codes de la console : sur la même machine,
`GetConsoleOutputCP()` répondait 65001 pendant qu'`ipconfig` émettait du CP850.
Ce qui compte est que la sortie soit redirigée, pas ce à quoi le terminal est
réglé — et en service, il n'y a pas de terminal du tout. Sans ce traitement, un
`ipconfig /all` remonte « Carte r�seau » et un `sfc` remonte du charabia.

**Sortie.** Les retours chariot sont rejoués comme le ferait une console (tout
ce qui précède le dernier `\r` d'une ligne a été écrasé) : les centaines de
lignes de progression de `dism` et `sfc` se réduisent ainsi à leur dernière
image, sans dépendre d'aucune langue ni d'aucun format. Le résultat est tronqué
à **64 Kio** avant l'envoi (le serveur re-plafonne à la réception).

**Statut intermédiaire.** Les quatre commandes longues postent
`{status: "running"}` avant de démarrer : sans lui, la console afficherait
« transmise » pendant vingt minutes de `sfc`. C'est un indice de progression et
non un résultat — l'envoi est *best-effort*, jamais mis en file, et le serveur
refuse un `running` qui arriverait après un verdict.

**Codes de retour.** Traduits seulement quand la signification est documentée
(`dism` 3010 = succès avec redémarrage requis, `0x800f081f` = source de
réparation inaccessible → message qui oriente vers WU/WSUS ; `w32tm` +
`0x80070426` = service W32Time arrêté ; codes `chkdsk` connus). Le reste est
remonté brut plutôt que deviné, mais en hexadécimal quand c'est un HRESULT :
`0x80070005` se reconnaît, `2147942405` ne dit rien.

Le worker de commandes reste **séquentiel** : une commande longue retarde les
suivantes du même poste. Comportement assumé, rendu visible par `running`.

## Windows Update

L'agent remonte ce que chaque poste a **en attente** — mises à jour applicables
et non installées, redémarrage requis, dates des dernières recherche et
installation réussies — et sait les **installer à distance** depuis la console
(cf. `plan-phase2-windows-update.md`).

**API COM WUA, pas PSWindowsUpdate.** Tout passe par `Microsoft.Update.Session`,
pilotée en PowerShell et lue en JSON côté Go. Le module PSWindowsUpdate aurait
été plus court à écrire mais n'est **pas** livré avec Windows : un agent déployé
par GPO ne peut ni supposer sa présence sur un poste, ni se mettre à l'installer.
WUA est *in-box* sur toutes les versions supportées.

**La source de mises à jour du poste est respectée.** La recherche interroge ce
que le poste est configuré pour interroger : le serveur **WSUS** imposé par GPO
s'il y en a un, Windows Update sinon. Rien ne force Microsoft Update — ce serait
distribuer des correctifs que l'administrateur n'a pas approuvés.

### Cycle lent, jamais dans le heartbeat

Une recherche WU prend des **minutes** (13 s sur un poste à jour, bien davantage
sur un poste qui a un an de retard). Elle a donc son propre rythme :

| | Valeur | Pourquoi |
|---|---|---|
| Première collecte | ~2 min après le démarrage | ne pas peser sur le boot, pendant qu'un utilisateur attend sa session |
| Cycle | `wu_collect_interval_seconds`, **6 h** par défaut | largement dans le rythme du *Patch Tuesday* ; à 15 min tout le parc interrogerait WSUS en permanence |
| Délai max d'une recherche | 30 min | détecteur de blocage, pas un budget |
| Délai max d'une installation | `wu_install_timeout_seconds`, **2 h** par défaut | une mise à jour cumulative sur une liaison lente |

Le résultat est mis en cache, et le bloc `windows_update` n'est attaché à un
heartbeat **que s'il contient une lecture que le serveur n'a pas encore
accusée**. Sans ce filtre, une trentaine de mises à jour avec leurs titres
repartiraient toutes les 60 s pour ne rien apprendre à personne — et le serveur
réécrirait les mêmes lignes à chaque poll.

Le suivi se fait par **compteur de génération** et non par un booléen : une
collecte qui se termine *pendant* qu'un heartbeat est en vol ne doit pas être
marquée comme envoyée par l'acquittement de ce heartbeat, sinon la lecture
fraîche resterait en cache jusqu'au cycle suivant — six heures plus tard.

**Toutes les opérations WUA sont sérialisées** par un mutex partagé : la collecte
de fond, un `wu_scan` et une installation ne peuvent jamais ouvrir deux sessions
WUA en même temps. C'est le moyen documenté d'obtenir « une autre installation
est déjà en cours » de Windows, et avec un cycle de six heures la collision
finirait immanquablement par arriver.

### Ce qui est remonté

Par mise à jour : identifiant WUA **avec son numéro de révision**, KB, titre,
sévérité MSRC, type (logicielle / pilote), catégories, si elle est déjà
téléchargée, et sa taille.

La révision fait partie de la clé parce que Microsoft **révise une mise à jour
sans changer son `UpdateID`** : la version révisée est autre chose à installer,
et les fusionner masquerait la révision côté serveur.

Le **type** vient de `IUpdate.Type` (1 = logicielle, 2 = pilote), avec repli sur
la catégorie « Drivers » si la propriété revient à 0. Ce repli n'est pas
décoratif : c'est précisément sur cette distinction que les deux commandes
d'installation se séparent.

Côté serveur, la liste a une **sémantique de remplacement** — contrairement aux
menaces, qui s'accumulent. Une mise à jour installée disparaît du rapport de
l'agent et disparaît de la base : la console ne doit jamais proposer d'installer
un KB déjà en place. Seul `first_seen` survit, et c'est lui qui répond à « depuis
combien de temps ce poste traîne-t-il ce correctif ».

Les dates de dernière recherche / installation viennent de
`Microsoft.Update.AutoUpdate.Results`, en *best-effort* dans leur propre
`try/catch` : elles sont absentes sur un poste dont les mises à jour automatiques
sont pilotées par stratégie, et perdre toute la liste des correctifs pour une
date manquante serait un mauvais échange.

### Installer

Deux types de commandes plutôt qu'un seul avec un drapeau : le protocole ne
transporte **qu'un nom de type**, jamais d'argument, et cette contrainte est le
modèle de sécurité de tout le catalogue.

| | Critère de recherche WUA |
|---|---|
| `wu_install` | `IsInstalled=0 and IsHidden=0 and Type='Software'` |
| `wu_install_full` | `IsInstalled=0 and IsHidden=0` |

Le filtre pilotes est **dans le critère** et non dans une boucle après coup :
WUA ne les évalue ni ne les télécharge, et les deux variantes ne diffèrent alors
que par un mot-clé documenté.

Déroulé : recherche → `AcceptEula()` sur ce qui va être installé → téléchargement
de ce qui manque → installation de **ce qui est effectivement téléchargé**.
Cette dernière précision compte : `Install()` échoue en bloc si on lui passe une
mise à jour non téléchargée, ce qui transformerait un téléchargement raté en
« aucune mise à jour installée ».

Sont **écartées** les mises à jour dont `InstallationBehavior.CanRequestUserInput`
est vrai : l'agent tourne en `LocalSystem` dans la session 0, personne ne verrait
jamais l'invite et l'installation resterait bloquée jusqu'au délai maximal. Elles
sont comptées et signalées dans le résultat.

Le résultat est lisible dans les deux cas, succès comme échec — c'est le détail
par KB qui a de la valeur, et un échec sans lui renverrait l'administrateur au
journal Windows Update du poste, ce que cette fonctionnalité existe justement
pour éviter :

```
2 mise(s) à jour retenue(s), 2 installée(s).
KB5063878 — 2026-08 Mise à jour cumulative : installée
KB5062660 — Mise à jour Defender : installée avec des erreurs (0x80240017)

Redémarrage requis pour finaliser l'installation (commande « Redémarrer »).
```

`ResultCode` WUA → verdict : 2 (*Succeeded*) et 3 (*SucceededWithErrors*)
comptent comme appliquées — la mise à jour **est** installée, un effet de bord
raté mérite d'être affiché sans faire virer toute la commande au rouge. 4
(*Failed*), 5 (*Aborted*) et les retenues jamais installées font échouer la
commande. Zéro mise à jour applicable est un **succès** : c'est exactement ce
qu'on demandait au poste d'atteindre.

**Codes d'erreur.** Comme pour la maintenance, seuls les codes documentés sont
traduits — service `wuauserv` désactivé (`0x80070422`), serveur WSUS injoignable
(`0x8024402C`), accès à Windows Update interdit par stratégie (`0x8024002E`),
TrustedInstaller occupé (`0x80240016`)… — en une phrase qui dit **quoi faire**,
et toujours **à côté** du code brut, jamais à sa place. Le reste est remonté tel
quel plutôt que deviné.

Après un `wu_scan` comme après une installation, l'état est **relu
immédiatement** : la console voit le nouveau nombre de mises à jour et le
« redémarrage requis » — qui ne devient vrai qu'à ce moment-là — au heartbeat
suivant, une minute plus tard, sans attendre le cycle de six heures.

### Redémarrage

**Jamais automatique.** Une mise à jour qui réclame un redémarrage le *signale*,
et rien de plus. La commande `reboot` est déclenchée séparément, explicitement,
derrière une confirmation dans la console : redémarrer un poste sur lequel
quelqu'un travaille est une décision d'administrateur, pas un effet de bord.

`shutdown.exe /r /t 60 /c "Redémarrage demandé par l'administrateur (Tiai)."`
plutôt que l'API `InitiateSystemShutdownEx` : l'outil porte déjà le privilège
`SeShutdownPrivilege`, la notification à l'utilisateur et l'affichage du message.

Le délai de 60 s porte deux choses à la fois : l'utilisateur connecté voit
l'avertissement et peut enregistrer son travail, et l'agent a le temps de poster
le résultat **avant** que la machine ne tombe. Si le POST échoue quand même, la
file locale durable le rejoue au retour — le même mécanisme qui couvre un scan
terminé pendant que le serveur était indisponible.

### Sortie JSON de PowerShell

Les scripts WU utilisent un wrapper distinct de celui de Defender
(`runPowerShellJSON`), pour deux raisons dont aucune n'est cosmétique.

D'abord la **charge utile doit rester intacte** : `runPowerShell` passe par
`Out-String`, dont le formateur retourne à la ligne à la largeur de l'hôte — un
titre de mise à jour la dépasse sans effort, et un document JSON coupé à la
colonne 120 n'est plus un document JSON. Ici la chaîne sérialisée est écrite
directement sur le handle de sortie standard en octets UTF-8, en contournant
l'encodeur console (`[Console]::OutputEncoding` lève une exception quand aucune
console n'est attachée — le cas d'un service).

Ensuite les **flux sont séparés** : un avertissement que WUA écrirait sur stderr
ne doit pas venir se coller au milieu de l'objet que stdout transporte.

Les critères de recherche sont injectés **en Go**, avant que PowerShell ne voie
le script, et leurs apostrophes sont doublées : `Type='Software'` en contient, et
collé tel quel il referme le littéral en plein milieu. Le script ne se compilait
alors pas du tout — sur la variante *sans pilotes*, celle de `wu_install`. Un
test parse les deux scripts avec le parseur de PowerShell lui-même, précisément
pour que cette classe de faute ne se découvre pas sur un poste de production.

## Antivirus tiers

Les classes Defender ne décrivent que Defender : un poste protégé par ESET ou
Bitdefender y apparaît comme « antivirus éteint », et nulle part comme protégé.
L'agent lit donc aussi le **Security Center** de Windows (WMI
`root\SecurityCenter2`, classe `AntiVirusProduct`), où **tout** antivirus
s'enregistre — c'est la condition pour que Windows cesse d'alerter l'utilisateur,
donc la source de vérité sur « qui garde ce poste ».

En sont tirés le **nom affiché** du produit et deux bits d'état extraits de
`productState` : protection temps réel active, et signatures données pour à jour.
Rien de plus n'est disponible : **ni version de signatures, ni date, ni moyen de
déclencher une mise à jour** — d'où le périmètre en lecture seule (les commandes
`quick_scan` / `full_scan` / `update_signatures` restent spécifiques à Defender).

`productState` n'est documenté nulle part (l'accès supporté est l'API COM
`wscapi`, hors de portée d'une requête WMI). Le décodage est donc **conservateur** :
seules les valeurs réellement observées sont traduites, tout le reste est remonté
comme *inconnu* plutôt que deviné — un « protection désactivée » affirmé à tort
sur un écran de console est pire qu'un tiret. Les éditeurs étant par ailleurs
inégaux sur le bit de fraîcheur, le serveur traite « fraîcheur inconnue » comme
acceptable et ne retient que le « périmé » explicite.

Trois réponses distinctes, et la distinction est signifiante :

| Situation | Remontée | Console |
|---|---|---|
| un produit enregistré | nom + état | le nom, badge coloré selon l'état |
| registre lisible et **vide** | bloc envoyé, nom vide | « Aucun » — un constat, pas une absence de mesure |
| registre illisible | **bloc omis** | « Inconnu » ; le serveur conserve la valeur précédente |

Le troisième cas est l'état **permanent** sur un SKU **Serveur**, qui n'embarque
aucun Security Center : le namespace n'existe pas et la requête ne peut qu'échouer.
L'échec est donc journalisé **une fois**, puis rétrogradé en `DEBUG` — sinon le log
de chaque serveur du parc répéterait la même ligne toutes les minutes à vie.

Quand plusieurs produits sont enregistrés — le cas normal, pas l'exception :
Defender reste inscrit à côté du tiers qui l'a mis en passif — un seul est élu :

| Critère | Pourquoi |
|---|---|
| produit actif avant produit arrêté | la question posée est « qu'est-ce qui protège le poste *maintenant* » ; un état illisible se classe entre les deux, il peut fort bien tourner |
| tiers avant Defender | si les deux tournent, Windows a confié la protection au tiers et Defender est passif — alors que sa propre classe WMI continue de se déclarer active, exactement le piège que ce collecteur contourne |
| nom le plus petit | départage arbitraire mais **stable** : deux antivirus tiers installés (pathologique, mais réel) ne doivent pas alterner d'un poll au suivant |

L'identification de Defender se fait sur son `instanceGuid` bien connu, sinon sur
l'URI `windowsdefender://` qu'il enregistre en guise de chemin d'exécutable, et
seulement en dernier recours sur le nom — jamais sur un simple « defender » :
« Bit**defender** » le contient, et prendre un antivirus tiers pour Defender est
précisément l'erreur à ne pas commettre.

## Session utilisateur

L'agent remonte à chaque heartbeat s'il y a **une session ouverte sur le poste**,
via l'**API WTS** (`WTSEnumerateSessions` + `WTSQuerySessionInformationW`). Il
tourne en `LocalSystem` dans la session 0 : `os/user` et `%USERNAME%` y sont
inutilisables, alors que WTS énumère toutes les sessions locales quel que soit
l'appelant — c'est précisément le cas d'usage de cette API, et elle coûte un
appel système, sans process lancé ni requête WMI.

Sont ignorées : la session 0 (services), et toute session sans nom
d'utilisateur — écran de connexion, écouteur `RDP-Tcp`, stations `UMFD`/`DWM`.
Quand plusieurs sessions coexistent (RDS, changement rapide d'utilisateur), une
seule est élue : active avant déconnectée, console avant distante, et à égalité
le plus petit identifiant de session pour que la réponse soit stable d'un poll
au suivant.

**Confidentialité.** Le nom de l'utilisateur est une donnée personnelle. La clé
`report_session_username` (YAML) ou la valeur registre `ReportSessionUsername`
(`REG_DWORD`, `0` = coupé) contrôle sa **remontée** ; la présence, elle, est
toujours remontée. Le nom est lu localement — c'est ce qui permet de distinguer
une session utilisateur de l'écran de connexion — puis abandonné avant d'être
sérialisé : il ne quitte jamais le poste quand l'option est coupée. Il n'est
**jamais** journalisé, à aucun niveau. La console affiche alors « Utilisateur
connecté » sans identité. Défaut : activé.

> **Session verrouillée = session ouverte.** Un poste verrouillé reste `WTSActive`
> et sera donc affiché comme occupé. C'est le sens voulu (« un utilisateur est
> connecté »), pas « un utilisateur est devant l'écran » : l'API WTS ne permet pas
> de distinguer les deux depuis la session 0. Une session RDP abandonnée sans
> déconnexion est en revanche bien signalée comme « déconnectée ».

L'information vaut ce que vaut le dernier heartbeat (60 s par défaut) : la
console l'accompagne du « vu le » du poste.

## Adresse IP & MAC

L'agent remonte **une** adresse IP par poste, relue à chaque heartbeat — pas
mise en cache au démarrage comme le hostname : un bail DHCP, une station
d'accueil ou un VPN la change sous un agent qui tourne depuis des semaines.
Lecture via **`GetAdaptersAddresses`** (`iphlpapi`) plutôt que `net.Interfaces()`
de la bibliothèque standard, qui n'expose ni la métrique d'interface ni la
présence d'une passerelle par défaut — les deux critères qui rendent le choix
déterministe au lieu d'heuristique.

Sont **exclues** d'office : les adresses de loopback (`127.0.0.0/8`, `::1`), les
adresses lien-local — `169.254.0.0/16`, l'auto-attribution APIPA d'un poste dont
le bail DHCP a échoué, et `fe80::/10` — et l'adresse non spécifiée. Sont écartés
de même les adaptateurs qui ne sont pas `IfOperStatusUp` (une carte débranchée
garde son adresse statique, une carte désactivée son dernier bail) et les
pseudo-interfaces tunnel (Teredo, ISATAP, 6to4).

Quand plusieurs adresses subsistent — cas moins rare qu'il n'y paraît : portable
sur station d'accueil, poste avec Hyper-V/WSL, VPN monté — une seule est élue,
dans cet ordre :

| Critère | Pourquoi |
|---|---|
| IPv4 avant IPv6 | c'est l'adresse qu'un admin va pinguer ou saisir dans un client RDP ; une IPv6 n'est remontée que pour un poste qui n'a aucune IPv4 |
| passerelle par défaut avant absence de passerelle | écarte les commutateurs virtuels *host-only* (vEthernet Hyper-V, WSL, VirtualBox, VMware) qui portent une adresse mais ne joignent aucun réseau — **sans** filtrer sur le nom des cartes, qu'aucune heuristique ne couvrirait de façon fiable |
| métrique d'interface la plus basse | c'est l'ordre de routage de Windows lui-même : l'Ethernet d'une station d'accueil passe devant le Wi-Fi resté associé |
| index d'interface, puis adresse | départage arbitraire mais **stable** : sur deux cartes réellement équivalentes, l'adresse affichée ne doit pas clignoter d'un poll au suivant |

Si rien ne subsiste, l'agent n'envoie pas le champ (plutôt qu'une chaîne vide) :
le serveur conserve alors la dernière adresse connue, datée par le « vu le » du
poste, au lieu d'effacer une information sur une lecture ratée.

> Une seule adresse est conservée côté serveur : l'objectif est de **joindre** le
> poste, pas d'inventorier ses cartes réseau. Le détail des interfaces relève du
> module Inventaire (phase ultérieure).

### L'adresse MAC et le masque voyagent avec elle

Le même relevé remonte l'**adresse matérielle de la carte qui porte l'adresse
élue** (`mac_address`) et le **masque de cette adresse** (`ip_prefix_length`), et
c'est cette solidarité qui compte : le paquet de réveil nomme une MAC et est
diffusé sur le sous-réseau d'une IP. Une MAC lue sur une autre carte que celle
remontée, ou un masque pris ailleurs, ferait crier le serveur sur le mauvais
réseau. Les trois sont donc élus ensemble, en un seul passage — l'incohérence est
irreprésentable plutôt que rattrapée après coup.

Le masque vient de `OnLinkPrefixLength`, que `GetAdaptersAddresses` renseigne
**par adresse** et non par carte — deux adresses d'une même carte peuvent tenir
sur deux préfixes différents. Le remonter plutôt que de le supposer côté serveur
est ce qui rend le réveil juste sur un parc en /16 comme sur un parc en /24, et
sur un parc qui mêle les deux : un défaut serveur y serait juste par accident.
Sont refusés le zéro — ce que Windows laisse quand il n'a pas renseigné le champ,
et aussi bien un `/0` dont l'adresse de diffusion est `255.255.255.255`, soit le
monde entier ou rien, jamais le poste — et toute valeur qui dépasse la famille de
l'adresse. Un masque refusé coûte le masque et non l'adresse : le serveur retombe
alors sur son réglage `WOL_SUBNET_PREFIXLEN`, c'est-à-dire sur ce qu'il faisait
avant que ce champ existe.

Ne sont remontées que les adresses **EUI-48** (six octets) : un paquet magique
est six octets `0xFF` suivis de la MAC répétée seize fois, donc ni l'adresse vide
d'un pseudo-adaptateur PPP ou tunnel, ni les vingt octets d'une carte InfiniBand,
ni l'adresse tout à zéro que certains adaptateurs virtuels remontent à la place
de rien ne peuvent en produire un. Une carte sans adresse exploitable n'empêche
pas la remontée de l'IP : perdre l'adresse joignable parce que la MAC est
illisible échangerait une fonction qui marche contre une fonction manquante.

Format `AA:BB:CC:DD:EE:FF` en majuscules — le serveur re-normalise de toute façon
ce qui arrive, c'est une politesse et non un contrat. Comme pour l'IP, un champ
absent laisse le serveur sur sa dernière valeur connue : un poste dont l'agent
n'a pas su lire la carte ne doit pas perdre la seule information qui permette de
le rallumer.

### Relais Wake-on-LAN

Le serveur émet lui-même le paquet magique quand il est sur le réseau des
postes. Hébergé ailleurs, il ne le peut pas — et confie alors le réveil au parc
(`WOL_RELAY_ENABLED` côté serveur) : le premier poste **allumé** du même
emplacement que la cible (à défaut d'emplacement, du même domaine) à le
contacter reçoit une commande `wake_on_lan` portant `target_mac`, et
[`RelayWake`](internal/collector/wol.go) diffuse le paquet depuis ce poste.

Ce que fait l'agent, et ce qu'il ne fait pas :

- la MAC est parsée comme une adresse EUI-48 (deux-points, tirets, points ou
  rien) ; l'adresse nulle et l'adresse de diffusion sont refusées comme le reste ;
- la destination est **déduite localement** : l'adresse de diffusion dirigée de
  chaque sous-réseau IPv4 des cartes actives (`net.Interfaces()`), loopback et
  APIPA exclus, `/31` et `/32` sans diffusion écartés, doublons fusionnés. Le
  serveur ne choisit pas où le paquet part ;
- UDP/9, trois copies, une socket ; le noyau route chaque diffusion dirigée par
  la carte du sous-réseau correspondant. Rien à ouvrir dans le pare-feu du relais
  (trafic sortant) ;
- le verdict, en français, nomme la MAC et chaque destination — c'est ce qu'un
  administrateur lit sur la fiche du poste visé, préfixé côté serveur de
  « Relayé par <poste> ». Une émission réussie ne prouve rien du réveil : le
  protocole n'accuse rien.

Le poste visé n'est jamais servi de sa propre commande : il est éteint, et s'il
ne l'est pas, sa première remontée clôt le réveil comme réussi. Rien n'est
requis côté agent pour activer le mode — c'est un réglage du serveur — mais un
parc multi-sites doit remonter ses **emplacements** (`location`), sans quoi le
serveur ne peut désigner que « un poste du domaine », souvent sur un autre site.

## Emplacement

`location` (YAML) ou `Location` (registre, `REG_SZ`) : où se trouve le poste,
en texte libre — « Lycée de Tamanui ». Vide par défaut, parce que l'agent n'a
aucun moyen de le deviner. Remonté tel quel à l'enrôlement et **à chaque
heartbeat**, valeur vide comprise : c'est ce qui permet d'*effacer* côté serveur
l'emplacement d'un poste déplacé ou dont la GPO a retiré le réglage, là où un
agent antérieur au champ laisse la valeur mémorisée intacte. Dans le registre,
c'est la présence de la valeur qui compte : une `Location` vide l'emporte sur le
YAML et retire l'emplacement.

## Conformité

L'inventaire quotidien porte trois relevés pour les contrôles de conformité du
serveur (C5). Rien de nouveau dans le heartbeat, et l'empreinte d'inventaire
couvre ces listes, triées : un changement suffit à renvoyer l'inventaire.

| Relevé | Réglage | Lecture |
|---|---|---|
| Pare-feu | toujours | état effectif des profils domaine, privé et public, lu dans le registre ; la valeur de GPO l'emporte sur la valeur locale |
| Administrateurs locaux | `report_local_admins` (YAML) ou `ReportLocalAdmins` (registre, `REG_DWORD`), **désactivé si absent** | membres du groupe S-1-5-32-544 (`DOMAINE\nom` et SID), par `NetLocalGroupGetMembers`. Ce sont des noms de comptes : à arbitrer avec le DPO |
| Paquets winget | `report_winget_packages` (YAML) ou `ReportWingetPackages` (registre, `REG_DWORD`), **désactivé si absent** | `winget list --source winget` lancé en SYSTEM, coupé à 3 minutes : identifiant, nom, version installée et version disponible |

Contrairement à `ReportSoftware`, ces deux réglages sont désactivés quand la
valeur est absente. Présente dans le registre, elle s'applique dans les deux
sens : `1` active, `0` coupe ce que le YAML aurait activé. Le MSI les pose avec
`REPORTLOCALADMINS` et `REPORTWINGETPACKAGES`.

## Lecture de l'annuaire

Commande `directory_read` : seul le serveur la met en file, et seulement pour
un poste que la console a désigné lecteur d'annuaire (`DIRECTORY_VERIFY=relay`,
`DEPLOYMENT.md` § « Organisation du parc »). L'agent lit en ADSI/LDAP, avec le
compte machine et en lecture seule :

- l'identité du domaine : nom DNS, nom NetBIOS, SID ;
- les objets ordinateurs demandés : GUID, `sAMAccountName`, `dNSHostName`, DN,
  `location`, désactivé ou non ;
- les sous-réseaux AD et leur site.

Les noms demandés sont filtrés (au plus 10 000, par lots de 200) et passent
par l'entrée standard, pas par la ligne de commande. La lecture est coupée à
5 minutes, puis postée sur `POST /api/v1/agent/directory/{id}` ; une lecture
sans identité de domaine est refusée. Un agent antérieur à la v1.3.0 répond
« type de commande non pris en charge » : désigner un lecteur à jour.

## Proxy

`proxy_url` (YAML) ou `ProxyURL` (registre, `REG_SZ`) : comment l'agent joint
le serveur. **Direct par défaut**, à rebours du défaut de Go, dont le client HTTP
ne lit que `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` — jamais les paramètres
proxy de Windows ni leur liste d'exceptions. Un parc qui pousse `HTTPS_PROXY` en
variable système envoyait chaque heartbeat au proxy de l'établissement, qui
répondait 407 à un agent sans identifiants à lui donner. Le serveur est sur le
réseau local : la connexion directe est ce que tous les déploiements voulaient.
`environment` rétablit l'ancien comportement, une URL (`http://proxy:3128`,
`http://user:mdp@proxy:3128`, `socks5://…`) impose ce proxy. Le choix est tracé
une fois au démarrage, mot de passe caviardé ; une valeur invalide est
journalisée et l'agent se connecte en direct plutôt que de refuser de démarrer
(`api.ParseProxy`).

## HTTPS et redirections

- **`http://` refusé par défaut** (audit S22, agent publié après la v1.1.0).
  Le secret d'enrôlement, puis le token du poste, passeraient en clair : une
  `api_base_url` en `http://` est une configuration inutilisable
  (`api_base_url "…" is http://: … use https://, or set AllowInsecureHTTP=1`).
  Un schéma autre que `http`/`https` est refusé dans tous les cas
  ([`config.checkScheme`](internal/config/config.go)).
- **Ce que fait alors l'agent.** La commande `run` lancée au premier plan
  s'arrête sur cette erreur. Le **service**, lui, ne s'arrête pas : il reste
  « En cours d'exécution » dans le gestionnaire de services, ne contacte pas le
  serveur, et relit sa configuration toutes les 1 à 15 minutes en écrivant
  chaque fois `agent: cannot run yet (api_base_url … is http://…)` dans
  `agent.log` ([`service.runAgent`](internal/service/service_windows.go)).
  C'est donc le journal, pas l'état du service, qui dit pourquoi un poste
  n'apparaît pas dans la console ; poser l'option ensuite le répare à l'essai
  suivant, sans redémarrer le service.
- **L'option.** Viser le port HTTP direct du backend (mode A de
  [DEPLOYMENT.md](../DEPLOYMENT.md), réseau de test) se déclare explicitement :
  `allow_insecure_http: true` (YAML), `AllowInsecureHTTP` = 1 (registre,
  `REG_DWORD`, prime sur le YAML) ou `init-config --allow-insecure-http`, qui
  l'écrit dans le YAML. L'agent le rappelle alors dans son journal à chaque
  démarrage. Sur un parc déjà installé en `http://`, poser la valeur **avant**
  de mettre à jour l'agent, sinon les postes cessent de joindre le serveur.
  Un agent déjà en marche ne relit la configuration qu'au démarrage du
  service : retirer l'option ne prend effet qu'à son prochain redémarrage.
- **Aucune redirection suivie.** Le client HTTP de Go renverrait l'en-tête
  `X-Enrollment-Secret` vers la cible d'une redirection : l'agent n'en suit
  aucune, et un 3xx est traité comme une réponse en échec
  ([`internal/api/client.go`](internal/api/client.go)). Conséquence pratique :
  `http://<serveur>` (port 80 de Caddy, qui redirige en 301 vers `https://`)
  ne fonctionne pas ; viser directement `https://<serveur>`.

## Identité & sécurité

- Ancre = **SMBIOS/System UUID** (`Win32_ComputerSystemProduct.UUID`), repli sur un
  UUID agent persisté si l'ancre est absente/denylistée (plan §2.3).
- Empreinte (MachineGuid, SMBIOS UUID, hash EK TPM) remontée séparément pour la
  détection clone/altération côté serveur.
- Token par poste **chiffré au repos via DPAPI** (scope machine, lisible par le
  service `LocalSystem`), jamais écrit en clair dans le YAML.
- Le scope machine seul laisserait **n'importe quelle session locale** déchiffrer
  `token.dat` : l'agent mêle donc au chiffrement une **entropie par poste**
  (32 octets aléatoires, générés au premier enrôlement), stockée dans
  `HKLM\SOFTWARE\Tiai\TokenEntropy` — une clé restreinte à SYSTEM +
  Administrateurs. Il faut les deux morceaux pour
  déchiffrer. Un token écrit avant l'entropie est re-chiffré avec au premier
  chargement ; une entropie perdue (clé supprimée, poste ré-imagé) coûte un
  ré-enrôlement, jamais un service qui refuse de démarrer.
- **ACL des deux emplacements sensibles.** `HKLM\SOFTWARE\Tiai` (secret
  d'enrôlement, `TokenEntropy`) hérite sinon de `HKLM\SOFTWARE`, lisible par
  tout utilisateur authentifié, et `%ProgramData%\Tiai` (`token.dat`) des droits
  de lecture de `%ProgramData%`. Les trois voies d'installation posent la
  **même** DACL protégée (sans héritage), SIDs universels et non noms de groupes
  localisés :

  | Emplacement | SDDL |
  |---|---|
  | `HKLM\SOFTWARE\Tiai` | `D:P(A;CI;KA;;;SY)(A;CI;KA;;;BA)` |
  | `%ProgramData%\Tiai` | `D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)` |

  Le MSI (`PermissionEx`) et le script GPO (`Set-Acl`) le faisaient déjà ;
  `tiai-agent install` et `repair` le font désormais aussi, nativement
  (`SetSecurityInfo` / `SetNamedSecurityInfo`, [`internal/acl`](internal/acl/acl.go)),
  et l'agent restreint la clé lui-même **avant** d'y écrire une entropie neuve
  — le cas d'une clé créée autrement (préférence GPO, lancement manuel). Un test
  relit `Package.wxs` et `Install-TiaiAgent.ps1` pour que les SDDL ne divergent
  pas. Un emplacement déjà restreint n'est pas réécrit (comparaison sur les
  principaux et leurs droits, pas sur la chaîne SDDL que Windows réordonne).
  Un échec est un **avertissement**, jamais une installation ratée — règle du
  script GPO : un agent aux secrets lisibles est à corriger, un poste sans agent
  n'est plus surveillé. Le dossier n'est touché que s'il est le dossier par
  défaut ou si la commande vient de le créer : `--config C:\config.yaml`
  ferait sinon restreindre `C:\` tout entier ; un dossier personnalisé
  préexistant est signalé et laissé tel quel.
- Un token que le serveur n'honore plus (révocation depuis la console) est
  **abandonné sur le premier 401** : l'agent retente alors l'enrôlement avec le
  secret du parc. Tant que la révocation tient, le serveur répond 403 et l'agent
  attend ; dès qu'un admin « autorise le ré-enrôlement », le poste revient seul.
  Même attente pour un enrôlement **en attente d'approbation** : une tentative
  d'enrôlement par palier, le premier après une minute, puis le double à chaque
  fois jusqu'à un plafond de 15 minutes — 1, 2, 4, 8 puis 15 minutes, chacun
  avec jitter (entre la moitié du palier et le palier). Une approbation donnée
  depuis la console est ainsi prise en compte dans les minutes qui suivent. En
  régime établi, un poste que personne n'approuve retente donc toutes les
  7,5 à 15 minutes — 11 minutes en moyenne, soit **environ cinq tentatives par
  heure et par poste**, chacune une ligne du journal de sécurité du serveur
  (l'entrée d'audit, elle, reste dédoublonnée sur 24 h). Le journal de l'agent
  porte une ligne par palier ; cette attente voulue n'est pas signalée comme un
  polling bloqué.

  **Seul un succès termine l'attente.** Une réponse qui n'est ni un succès ni
  l'un des deux refus ci-dessus — un 429, un 5xx, une panne réseau — ne ramène
  pas au premier palier : l'agent attend le plus long du palier d'attente et du
  back-off ordinaire, puis reprend l'attente où elle en était. (Si un 429 la
  ramenait à une minute, une salle de postes en attente derrière une même
  adresse saturerait indéfiniment le limiteur d'enrôlement : chaque refus du
  limiteur en préparerait un autre.) Si l'enrôlement aboutit et que c'est le
  heartbeat suivant qui échoue, l'attente est terminée : c'est un échec
  ordinaire.

  **Limiteur d'enrôlement (429).** Le serveur admet 30 enrôlements par
  5 minutes et par adresse source, tentatives « en attente » comprises, et
  répond au-delà `429` avec `Retry-After: 300`. Sur un LAN où chaque poste a
  son adresse, il ne se voit pas ; il compte quand un site entier arrive par
  une seule adresse (NAT d'un site distant, concentrateur VPN, proxy —
  `ProxyURL`). L'agent :
  - **respecte `Retry-After`** (forme en secondes) sur tout 429 : jamais de
    nouvelle tentative avant ce délai, lui-même borné à 15 minutes ;
  - pendant une attente, compte un 429 comme un refus de plus : le palier
    double, comme après un refus d'approbation ;
  - au plafond de 15 minutes, lit un 429 comme « cette adresse demande plus que
    ce que le limiteur accorde » et passe à un palier de **30 minutes**
    (15 à 30 avec jitter, la valeur d'avant la v1.2.1), qu'il garde jusqu'à
    son enrôlement. Environ 70 postes en attente à cinq tentatives par heure
    suffisent à dépasser les 360 enrôlements par heure du limiteur ; chaque
    429 ralentit un poste, et ils cessent quand le débit de l'adresse tient.

  Simulé contre le limiteur du serveur ([`hold_test.go`](internal/agent/hold_test.go),
  postes démarrés ensemble, mesures après la première heure) : à 40 postes
  derrière une adresse, aucun palier relevé, 0,1 % de tentatives refusées au
  plus, et un poste approuvé enrôlé en moins de 15 minutes ; à 100 postes,
  presque tous au palier de 30 minutes, 4 à 5 % de tentatives refusées, et un
  poste approuvé enrôlé en moins de 30 minutes neuf fois sur dix, une heure
  au pire. Au-delà de 130 postes environ derrière une même adresse, le
  limiteur recommence à refuser une part sensible des tentatives (14 % à 130,
  37 % à 200) et un poste approuvé peut attendre plus d'une heure : c'est la
  limite du serveur, par adresse, qu'il faudrait alors élargir.
- **Rotation du token.** Un token copié hors du poste (image disque, sauvegarde
  de `%ProgramData%`) ne doit pas fonctionner pour toujours : le serveur le
  renouvelle tous les `AGENT_TOKEN_ROTATE_DAYS` jours (30 par défaut). L'agent
  annonce qu'il sait le faire (`supports_token_rotation: true` dans chaque
  heartbeat) ; une version antérieure ne l'annonce pas et n'est jamais
  sollicitée. Quand le token a l'âge, la réponse au heartbeat porte
  `new_token`, et l'agent ([`internal/agent/token.go`](internal/agent/token.go)) :
  1. l'**écrit d'abord** dans `token.dat`, par le même chemin que l'enrôlement
     (`config.SaveToken` : DPAPI scope machine + entropie par poste), de façon
     atomique — fichier temporaire vidé sur disque (`fsync`) puis renommé sur
     l'ancien, fichier temporaire supprimé en cas d'échec ;
  2. ne **bascule** qu'ensuite : la requête suivante, heartbeat ou résultat de
     commande, porte le nouveau token, et c'est elle qui fait retirer l'ancien
     côté serveur.

  Si l'écriture échoue, l'agent **garde l'ancien token** et le journalise :
  le serveur l'honore toujours tant que le nouveau n'a pas servi, et en
  repropose un autre au heartbeat suivant. Une réponse perdue en route a le
  même effet. Dans l'ordre inverse — basculer puis écrire — un échec
  d'écriture laisserait au prochain redémarrage un `token.dat` contenant un
  token mort, donc un ré-enrôlement. Le token lui-même n'est journalisé à
  aucun niveau ; le client HTTP le protège par un verrou, la boucle de polling
  le changeant pendant que le worker de commandes poste ses résultats.

## Robustesse (plan §2.9)

- Back-off exponentiel (plafonné à `backoff_max_seconds`) si le serveur est
  injoignable, **avec jitter** : le délai réel est tiré uniformément entre la
  moitié du pas et le pas (*equal jitter*). Sans lui, une panne serveur
  synchronise le parc — chaque agent échoue dans la même minute, double au même
  rythme jusqu'au même plafond, et tout le parc revient dans la même minute avec
  ses résultats en file et ses blocs WU/inventaire. Ni *full jitter* (un retry
  quelques secondes après l'échec martèlerait un serveur tombé), ni ±20 %
  (dépasserait le plafond documenté). Le premier heartbeat après démarrage n'est
  pas retardé : c'est le signal de présence du poste, et un démarrage est déjà
  sa propre dispersion. Seule exception au plafond : un `429` qui porte
  `Retry-After` (secondes) n'est jamais retenté avant ce délai, borné à
  15 minutes — voir « Limiteur d'enrôlement », § Identité & sécurité.
- File locale durable pour les **résultats de commandes** : un scan terminé alors
  que le serveur était down est rejoué au prochain contact — y compris le
  résultat d'un `reboot`, si le poste tombe avant que le POST n'aboutisse.
  Après un `shutdown`, le rejeu attend le rallumage du poste — c'est le
  comportement honnête : personne ne regarde une machine éteinte.
  L'état/les menaces sont reconstruits à chaque heartbeat (pas mis en file), et
  l'état Windows Update reste en cache jusqu'à ce qu'un heartbeat l'ait
  effectivement remis.
- Dossier des **paquets logiciels** (`C:\ProgramData\Tiai\packages\<id>`) :
  un téléchargement interrompu y reste pour reprendre là où il s'est arrêté.
  Ce qui y reste est borné par la date (dossier inutilisé depuis 7 jours) et
  par la place : `DeployCacheMaxGB` (registre, 16 Gio par défaut, de 1 à
  1 024 ; valeur inutilisable signalée dans le journal, défaut appliqué). Au
  démarrage du service et avant chaque téléchargement, les dossiers les plus
  anciens partent jusqu'à repasser sous le plafond, le paquet à télécharger
  compté pour sa taille annoncée et jamais retiré (audit S24). Chaque retrait
  est une ligne `deploy: removed package folder …` de `agent.log`.

## Messages des résultats : code et texte

Ce que l'agent écrit lui-même dans le résultat d'une commande — un refus, un
délai dépassé, « 3 mise(s) à jour en attente. », la ligne de fin d'un
déploiement — part sous deux formes (console bilingue, plan
`dev/plan-console-bilingue.md`, I5) :

- le **texte français** dans `output` ou `error`, comme toujours : c'est ce
  qu'un serveur plus ancien enregistre et affiche ;
- un **code** et ses **paramètres**, champs facultatifs `message_code` et
  `message_params` du résultat, que la console met en mots dans la langue de
  son lecteur. Le code décrit l'`error` d'un résultat en échec, l'`output`
  d'un résultat réussi — le texte entier, jamais une partie.

Les phrases sont écrites dans `internal/msg/catalogue.go` et nulle part
ailleurs ; le catalogue de la console
(`frontend/src/i18n/messages/commands.ts`) doit dire la même chose mot pour
mot, ce que vérifient de part et d'autre les cas partagés
`internal/msg/testdata/messages_fr.json` (à régénérer après un changement de
formulation : `go test ./internal/msg -update`).

Quand le `detail` d'un message est lui-même un message codé de l'agent (un
téléchargement refusé parce que le serveur est occupé, une signature refusée
parce que le fichier n'est pas signé), `msg.Wrap` transmet son code et ses
paramètres : `detail_code` et `detail_<nom>`. La console écrit alors le
détail dans la langue du lecteur.

Restent sans code, en texte seul : la **sortie des outils Windows** (`ipconfig`,
`gpresult`, `sfc`…, dans la langue du poste, citée telle quelle — y compris dans
un paramètre `detail`, `summary` ou `output`), les titres des mises à jour et
les messages d'erreur de Windows cités dans un compte rendu, et quelques causes
internes citées dans un détail (clé en double ou inattendue d'un manifeste,
signature Authenticode illisible, « powershell: aucune sortie JSON »). Les
textes composés de l'agent — compte rendu d'une installation Windows Update,
étapes d'une réinitialisation de Windows Update, remise à zéro partielle du
spouleur, double refus « méthode B … ; méthode A … », phrase « Redémarrage
requis… » ajoutée à la sortie de DISM — sont codés : une liste passe dans un
seul paramètre, un élément par ligne et ses champs séparés par des
tabulations ; l'erreur citée par un élément est imbriquée comme un détail
(`e1`, `e1_code`, `e1_<nom>`). La sortie d'une commande échouée, quand l'agent
l'a écrite, porte son code à côté de celui de l'erreur (`output_code`,
`output_<nom>`). Un message dont les paramètres dépassent ce que le serveur
garde (16 clés, 1 024 caractères par texte), ou qu'une liste ne peut pas
porter (un titre avec un saut de ligne), part sans code ; une sortie de
commande échouée trop longue perd seulement son propre code. La note « […]
sortie tronquée à N Kio par l'agent » n'est pas un code : la console la
reconnaît en fin de texte.

## Build & essai

```bash
cd agent
go build -o tiai-agent.exe .
./tiai-agent.exe init-config --api-url https://tiai.natimai.local
./tiai-agent.exe run            # premier plan (Ctrl+C pour arrêter)
```

Déploiement en service :

```bash
./tiai-agent.exe install        # enregistre le service (auto-start + recovery) et restreint les ACL
./tiai-agent.exe repair         # réapplique ces réglages (et les ACL) à un service déjà posé
./tiai-agent.exe start
./tiai-agent.exe status
```

Le service ne s'arrête plus de lui-même sur une configuration inutilisable : il
la relit, une minute plus tard puis de plus en plus espacé, et repart seul dès
qu'elle arrive (`ApiBaseURL` posée par GPO après l'installation, WMI pas encore
prêt au démarrage, `token.dat` illisible — qui vaut désormais un ré-enrôlement
et non un refus de démarrer). Les trois actions de récupération du SCM sont des
relances : un poste tombé plusieurs fois dans la journée revient tout seul au
lieu d'attendre une main humaine.

L'agent s'auto-enrôle au 1er démarrage (en-tête `X-Enrollment-Secret`), stocke
le token reçu (DPAPI), puis n'utilise plus que `Authorization: Bearer <token>` —
un token que le serveur renouvelle de lui-même (cf. « Rotation du token »).

## Publier un .exe sur GitHub

[`.github/workflows/release.yml`](../.github/workflows/release.yml) construit les
binaires Windows et les attache à la page *Releases* du dépôt. Rien à compiler à
la main, rien à committer : la version vient du tag.

```bash
git tag -a v0.2.0 -m "Agent v0.2.0"
git push origin v0.2.0
```

Le workflow joue les tests, cross-compile `windows/amd64` et `windows/arm64`,
construit les deux `.msi`, génère `SHA256SUMS.txt` et crée la release avec les
notes issues des commits. Chaque release porte les mêmes cinq fichiers :
`tiai-agent-windows-amd64.exe`, `tiai-agent-windows-arm64.exe`, les deux `.msi`
du même nom et `SHA256SUMS.txt`. Pas de nom versionné : la version est dans le
tag, dans le binaire (`tiai-agent.exe version`) et dans les empreintes.
`tiai-agent-windows-amd64.exe` est le fichier à déposer sur le partage GPO.

Pour un binaire de test sans publier, lancer le workflow à la main (onglet
*Actions* → *Release* → *Run workflow*) : les fichiers sortent en artefact de
build, la version embarquée étant `0.0.0-dev.<sha>`.

**Version injectée au build.** `agent.Version` est un `var` écrasé par
`-ldflags -X` ; le code source garde `0.1.0` comme valeur des builds locaux. Pour
reproduire un build de release en local :

```bash
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath \
  -ldflags "-s -w -X tiai/agent/internal/agent.Version=0.2.0" \
  -o tiai-agent.exe .
```

**Binaire non signé.** Aucun certificat de signature de code n'est utilisé :
au premier lancement manuel, SmartScreen affichera un avertissement
« Éditeur inconnu ». Sans impact en déploiement GPO (le service est installé par
le système, pas par un double-clic de l'utilisateur), mais c'est à prévoir pour
les tests manuels — et à corriger par un certificat de signature si l'agent doit
un jour être distribué hors du parc.

## Logs

Les logs partent sur **stderr et** dans `<dossier config>\agent.log`
(`C:\ProgramData\Tiai\agent.log` par défaut ; rotation en `.old` au-delà de
5 Mio) — indispensable en mode service, où stderr n'aboutit nulle part.
Niveau via `log_level` (YAML) ou la valeur registre `LogLevel` : `INFO` par
défaut (démarrage, identité, enrôlement, commandes exécutées + durée, erreurs) ;
`DEBUG` logge aussi chaque heartbeat silencieux — utile pour vérifier que
l'agent poll bien pendant les tests. Le nom de l'utilisateur connecté n'est
journalisé à aucun niveau ; seule la désactivation de sa remontée est tracée une
fois au démarrage, pour rendre le réglage auditable.

Le code reste compilable hors Windows (stubs `*_other.go`) pour `go vet` / les
tests de logique pure ; les fonctionnalités Defender/service/registre/DPAPI sont
actives uniquement sous Windows.
