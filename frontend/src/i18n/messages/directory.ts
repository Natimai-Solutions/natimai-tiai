import type { Translation } from './types';

/** La lecture de l'annuaire par des postes désignés (plan `dev/plan-lecture-annuaire.md`). */
const fr = {
  title: 'Annuaire',
  caption:
    'Le serveur lit les objets ordinateurs de l’annuaire, lui-même ou par des postes désignés. Il range alors les salles d’après cette lecture et signale les postes dont la déclaration diffère.',
  mode: {
    off: 'Désactivée : l’emplacement, l’OU et le DN déclarés par les agents sont crus sur parole (DIRECTORY_VERIFY=off).',
    relay:
      'Lecture par des postes désignés (DIRECTORY_VERIFY=relay), toutes les {minutes} min. Une lecture non renouvelée depuis {hours} h ne vérifie plus rien.',
    ldap: 'Lecture par le serveur, en LDAP (DIRECTORY_VERIFY=ldap), toutes les {minutes} min. Une lecture non renouvelée depuis {hours} h ne vérifie plus rien.',
  },
  ldap: {
    servers: 'Contrôleurs : {urls}',
    account: 'Compte de service : {dn}',
    base: 'Racine lue : {dn}',
    ca: 'Certificat vérifié avec l’AC de LDAP_CA_FILE',
    systemCa: 'Certificat vérifié avec les AC du système',
    plaintext:
      'LDAP en clair autorisé (LDAP_ALLOW_PLAINTEXT) : le mot de passe du compte circule lisible.',
    lastSuccess: 'Dernière lecture réussie le {date} : {count} objet(s)',
    never: 'Aucune lecture réussie pour l’instant.',
    lastError: 'Dernière tentative le {date} : {reason}',
    test: 'Tester la connexion',
    testOk: 'Connexion réussie : domaine {domain} ({netbios})',
    testFailed: 'Échec du test : {reason}',
    errors: {
      unreachable: 'aucun contrôleur de domaine ne répond (adresse, port, pare-feu).',
      certificate:
        'certificat du contrôleur refusé (AC dans LDAP_CA_FILE, nom du serveur dans LDAP_URL).',
      credentials: 'identifiants refusés (LDAP_BIND_DN, LDAP_BIND_PASSWORD).',
      base_not_found: 'racine introuvable (LDAP_BASE_DN).',
      domain_unreadable:
        'le domaine (SID, nom NetBIOS) n’a pas pu être lu : droits du compte de service ?',
      error: 'erreur de l’annuaire.',
      name_taken:
        'un autre domaine porte déjà ce nom NetBIOS : l’oublier ci-dessous s’il a été reconstruit.',
      other_domain: 'le domaine lu ne correspond pas à celui déjà connu.',
      off: 'lecture désactivée.',
    },
  },
  relays: {
    off: 'Relais Wake-on-LAN : désactivés.',
    verified:
      'Relais Wake-on-LAN : les postes que le serveur situe sur le site de la cible passent en premier ; les autres attendent.',
    verifiedOnly:
      'Relais Wake-on-LAN : seuls les postes que le serveur situe sur le site de la cible relaient (WOL_RELAY_VERIFIED_ONLY).',
    declared:
      'Relais Wake-on-LAN : sans lecture de l’annuaire, ils reposent sur l’emplacement déclaré par les agents.',
  },
  loadFailed: 'L’état de l’annuaire n’a pas pu être chargé.',
  noDomain: 'Aucun domaine lu pour l’instant.',
  domain: {
    lastRead: 'Lu le {date} par {reader} : {count} objet(s)',
    neverRead: 'Pas encore lu',
    readers: 'Lecteurs : {names}',
    noReader: 'Aucun lecteur désigné : ce domaine garde la déclaration des agents.',
    disagreement:
      'Les lecteurs ne lisent pas la même chose ({names}) : rien ne bouge tant qu’ils ne sont pas d’accord.',
    pending:
      'La dernière lecture déplacerait {count} poste(s), plus que le seuil de {limit} : à confirmer.',
    move: '{host} : {from} → {to}',
    noRoom: 'aucune salle',
    confirm: 'Appliquer les déplacements',
    discard: 'Laisser les postes en place',
    forget: 'Oublier ce domaine',
    forgetConfirm:
      'Oublier le domaine {name} ? Ses lectures sont effacées et ses postes seront rapprochés de nouveau à la prochaine lecture. À faire quand le domaine a été reconstruit sous un autre identifiant.',
    cancel: 'Annuler',
    done: 'Fait',
    failed: 'L’opération a échoué',
  },
  waiting: 'Lecteurs en attente de leur première lecture : {names}',
  withoutReader: 'Domaines déclarés par des postes sans lecteur : {names}',
  counts:
    'Postes vérifiés : {verified} · écarts : {mismatch} · inconnus : {unknown} · périmés : {stale} · contestés : {contested}',
  staleLink: 'Voir les postes périmés',
  restricted:
    'L’état de l’annuaire porte sur tout le parc : il n’est pas affiché à un compte limité à certains lieux.',
  status: {
    verified: 'Vérifié',
    mismatch: 'Écart',
    unknown: 'Inconnu',
    stale: 'Périmé',
    contested: 'Contesté',
  },
  statusHint: {
    verified: 'Ce que l’agent déclare est ce que l’annuaire dit.',
    mismatch:
      'L’agent déclare autre chose que l’annuaire : poste déplacé dans AD et pas encore redémarré, ou déclaration à vérifier.',
    unknown: 'Aucun objet ordinateur de ce nom lu dans l’annuaire.',
    stale: 'Objet désactivé ou supprimé de l’annuaire, ou lecture trop ancienne.',
    contested:
      'Deux postes enrôlés portent ce nom dans ce domaine : aucun n’est rapproché de l’objet tant que l’un des deux n’est pas fusionné, supprimé ou révoqué.',
  },
  card: {
    title: 'Annuaire',
    caption: 'Ce que l’agent déclare, à côté de ce qui a été lu dans l’annuaire.',
    declared: 'Déclaré par l’agent',
    read: 'Lu dans l’annuaire',
    dn: 'Nom distinctif',
    ou: 'OU',
    location: 'Emplacement',
    reader: 'Lecteur d’annuaire depuis le {date}',
    designate: 'Désigner comme lecteur d’annuaire',
    revoke: 'Retirer la désignation',
    designateHint:
      'Un serveur membre ou un poste d’administration toujours allumé, jamais un poste élève : il lira les objets ordinateurs de son domaine pour les autres.',
    designated: 'Poste désigné lecteur d’annuaire',
    revoked: 'Désignation retirée',
  },
  chip: 'Annuaire : {status}',
  revoke: {
    action: 'Révoquer le jeton',
    hint: 'Objet ordinateur désactivé ou supprimé de l’annuaire : révoquer le jeton coupe ce poste du serveur.',
    title: 'Révoquer le jeton',
    confirm:
      'Révoquer le jeton de {host} ? Le poste est coupé du serveur dès sa prochaine connexion, et ne peut pas se réenrôler avant qu’un administrateur ne l’autorise.',
    cancel: 'Annuler',
    done: 'Jeton de {host} révoqué',
    failed: 'La révocation a échoué',
  },
};

const en: Translation<typeof fr> = {
  title: 'Directory',
  caption:
    'The server reads the computer objects of the directory, itself or through designated computers. It then files the rooms by that reading and flags the computers whose declaration differs.',
  mode: {
    off: 'Off: the location, OU and DN the agents declare are taken at their word (DIRECTORY_VERIFY=off).',
    relay:
      'Read by designated computers (DIRECTORY_VERIFY=relay), every {minutes} min. A reading not renewed for {hours} h verifies nothing.',
    ldap: 'Read by the server over LDAP (DIRECTORY_VERIFY=ldap), every {minutes} min. A reading not renewed for {hours} h verifies nothing.',
  },
  ldap: {
    servers: 'Controllers: {urls}',
    account: 'Service account: {dn}',
    base: 'Base read: {dn}',
    ca: 'Certificate checked against the CA of LDAP_CA_FILE',
    systemCa: 'Certificate checked against the system CAs',
    plaintext:
      'Cleartext LDAP allowed (LDAP_ALLOW_PLAINTEXT): the account’s password travels readable.',
    lastSuccess: 'Last successful reading on {date}: {count} object(s)',
    never: 'No successful reading yet.',
    lastError: 'Last attempt on {date}: {reason}',
    test: 'Test the connection',
    testOk: 'Connection succeeded: domain {domain} ({netbios})',
    testFailed: 'Test failed: {reason}',
    errors: {
      unreachable: 'no domain controller answers (address, port, firewall).',
      certificate: 'controller certificate refused (CA in LDAP_CA_FILE, server name in LDAP_URL).',
      credentials: 'credentials refused (LDAP_BIND_DN, LDAP_BIND_PASSWORD).',
      base_not_found: 'base not found (LDAP_BASE_DN).',
      domain_unreadable:
        'the domain (SID, NetBIOS name) could not be read: service account rights?',
      error: 'directory error.',
      name_taken:
        'another domain already bears this NetBIOS name: forget it below if it was rebuilt.',
      other_domain: 'the domain read is not the one already known.',
      off: 'reading turned off.',
    },
  },
  relays: {
    off: 'Wake-on-LAN relays: off.',
    verified:
      'Wake-on-LAN relays: the computers the server places on the target’s site go first; the others wait.',
    verifiedOnly:
      'Wake-on-LAN relays: only the computers the server places on the target’s site relay (WOL_RELAY_VERIFIED_ONLY).',
    declared:
      'Wake-on-LAN relays: without a directory reading, they rely on the location the agents declare.',
  },
  loadFailed: 'The directory state could not be loaded.',
  noDomain: 'No domain read yet.',
  domain: {
    lastRead: 'Read on {date} by {reader}: {count} object(s)',
    neverRead: 'Not read yet',
    readers: 'Readers: {names}',
    noReader: 'No designated reader: this domain keeps the agents’ declaration.',
    disagreement:
      'The readers do not read the same thing ({names}): nothing moves until they agree.',
    pending:
      'The last reading would move {count} computer(s), more than the limit of {limit}: to confirm.',
    move: '{host}: {from} → {to}',
    noRoom: 'no room',
    confirm: 'Apply the moves',
    discard: 'Leave the computers where they are',
    forget: 'Forget this domain',
    forgetConfirm:
      'Forget the domain {name}? Its readings are erased and its computers will be matched again at the next reading. For a domain rebuilt under another identifier.',
    cancel: 'Cancel',
    done: 'Done',
    failed: 'The operation failed',
  },
  waiting: 'Readers waiting for their first reading: {names}',
  withoutReader: 'Domains declared by computers without a reader: {names}',
  counts:
    'Computers verified: {verified} · mismatches: {mismatch} · unknown: {unknown} · stale: {stale} · contested: {contested}',
  staleLink: 'See the stale computers',
  restricted:
    'The directory state covers the whole fleet: it is not shown to an account confined to some places.',
  status: {
    verified: 'Verified',
    mismatch: 'Mismatch',
    unknown: 'Unknown',
    stale: 'Stale',
    contested: 'Contested',
  },
  statusHint: {
    verified: 'What the agent declares is what the directory says.',
    mismatch:
      'The agent declares something else than the directory: computer moved in AD and not restarted yet, or a declaration to check.',
    unknown: 'No computer object of that name read in the directory.',
    stale: 'Object disabled or deleted in the directory, or reading too old.',
    contested:
      'Two enrolled computers bear this name in this domain: neither is matched to the object until one of them is merged, deleted or revoked.',
  },
  card: {
    title: 'Directory',
    caption: 'What the agent declares, beside what was read in the directory.',
    declared: 'Declared by the agent',
    read: 'Read in the directory',
    dn: 'Distinguished name',
    ou: 'OU',
    location: 'Location',
    reader: 'Directory reader since {date}',
    designate: 'Designate as directory reader',
    revoke: 'Remove the designation',
    designateHint:
      'A member server or an administration computer always on, never a pupil’s computer: it will read the computer objects of its domain for the others.',
    designated: 'Computer designated as directory reader',
    revoked: 'Designation removed',
  },
  chip: 'Directory: {status}',
  revoke: {
    action: 'Revoke the token',
    hint: 'Computer object disabled or deleted in the directory: revoking the token cuts this computer off the server.',
    title: 'Revoke the token',
    confirm:
      'Revoke the token of {host}? The computer is cut off the server at its next connection, and cannot re-enrol until an administrator allows it.',
    cancel: 'Cancel',
    done: 'Token of {host} revoked',
    failed: 'The revocation failed',
  },
};

export default { fr, en };
