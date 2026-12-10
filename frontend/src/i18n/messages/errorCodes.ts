/**
 * API error code → message, in each language of the console.
 *
 * The backend catalogue (`backend/app/core/errors.py`, `ErrorCode`) is the
 * source of the codes; `backend/tests/test_errors_unit.py` checks that each
 * has its line here, and the type of `en` that each French line has its
 * English one. The console maps the stable `code` — never the backend's text.
 *
 * A plain table rather than a vue-i18n catalogue: a code holds dots, which
 * vue-i18n reads as a path, and these texts are shown as they are, never
 * interpolated.
 */
const fr = {
  'auth.credentials.invalid': 'Identifiants invalides',
  'auth.required': 'Authentification requise',
  'auth.permission.denied': "Vous n'avez pas la permission requise",
  'auth.permission.escalation':
    'Refusé : vous ne pouvez accorder que les droits que vous détenez vous-même, sur les emplacements qui vous sont ouverts, et ne pouvez pas modifier un compte ou un groupe qui en détient davantage, ni les droits d’un groupe dont un membre en détient davantage (ni les administrateurs)',
  'auth.scope.restricted':
    'Refusé : votre compte est limité à certains emplacements, et cette action en sort',
  'auth.session.invalid': 'Votre session a pris fin : reconnectez-vous',
  'auth.second_factor.invalid': 'Code invalide, ou connexion expirée : recommencez',
  'auth.second_factor.not_enrolled':
    'Un de vos groupes impose la double authentification : activez-la dans « Mon compte »',
  'auth.second_factor.required_by_group':
    'Un de vos groupes impose la double authentification : elle ne peut pas être désactivée',
  'auth.second_factor.already_enabled': 'La double authentification est déjà activée',
  'auth.second_factor.not_enabled':
    'Aucune double authentification en cours : recommencez l’activation',
  'auth.second_factor.code_invalid': 'Ce code ne correspond pas',
  'user.external_account': 'Ce compte se connecte par l’annuaire : rien de cela ne se change ici',
  'auth.oidc.disabled': 'La connexion par l’annuaire n’est pas configurée',
  'auth.oidc.already_linked': 'Ce compte est déjà associé à un compte de l’annuaire',
  'auth.oidc.unavailable':
    'Le service d’identité ne répond pas : connectez-vous avec votre mot de passe',
  'auth.oidc.invalid': 'La connexion par l’annuaire n’a pas pu être vérifiée : recommencez',
  'auth.oidc.no_group':
    'Votre compte de l’annuaire n’appartient à aucun groupe autorisé sur la console',
  'auth.oidc.email_taken':
    'Un compte de la console porte déjà cette adresse : connectez-vous avec son mot de passe et associez-le depuis « Mon compte »',
  'auth.oidc.too_many_groups':
    'Votre compte appartient à trop de groupes pour l’annuaire : l’administrateur doit restreindre les groupes émis à ceux de l’application',
  'auth.oidc.no_email': 'Le service d’identité n’a pas transmis d’adresse e-mail',
  'auth.oidc.account_disabled': 'Ce compte est désactivé',
  'auth.oidc.denied': 'Connexion par l’annuaire annulée',
  'webhook.not_found': 'Ce webhook n’existe plus',
  'webhook.destination_refused': 'Cette adresse ne peut pas recevoir de webhook',
  'webhook.too_many': 'Le nombre maximal de webhooks est atteint',
  'webhook.url.scheme':
    'L’adresse doit commencer par https:// (http:// seulement pour un hôte autorisé par l’exploitant)',
  'webhook.url.credentials': 'L’adresse ne doit pas contenir d’identifiant ni de mot de passe',
  'webhook.url.host': 'Adresse invalide',
  'webhook.url.unresolved': 'Ce nom d’hôte est introuvable',
  'webhook.url.internal':
    'Cette adresse est sur un réseau interne : refusée, sauf hôte autorisé par l’exploitant (WEBHOOK_ALLOWED_HOSTS)',
  'api_token.not_found': 'Ce jeton n’existe plus',
  'api_token.too_many': 'Le nombre maximal de jetons actifs est atteint',
  'api_token.forbidden_here': 'Un jeton d’API ne peut pas agir sur le compte lui-même',
  'api_token.sign_in_again':
    'Reconnectez-vous par l’annuaire pour créer un jeton : la connexion doit dater de moins de dix minutes',
  'auth.session.not_found': 'Session introuvable ou déjà fermée',
  'auth.token.missing': 'Jeton manquant',
  'auth.token.invalid': 'Jeton invalide',
  'auth.token.revoked': 'Jeton révoqué',
  'auth.enrollment_secret.invalid': "Secret d'enrôlement invalide",
  'password.current.invalid': 'Mot de passe actuel incorrect',
  'password.reset_token.invalid': 'Ce lien de réinitialisation est invalide ou a expiré',
  'password.unchanged': 'Le nouveau mot de passe doit être différent de l’actuel',
  'machine.not_found': 'Poste introuvable',
  'machine.merge.self': 'Un poste ne peut pas être fusionné avec lui-même',
  'machine.enrollment.approval_required':
    'Ce poste est déjà enrôlé : son ré-enrôlement attend l’approbation d’un administrateur',
  'machine.enrollment.revoked':
    "Poste révoqué : autorisez le ré-enrôlement depuis sa fiche pour qu'il revienne",
  'machine.token_revoked': "Ce poste a un jeton révoqué : autorisez d'abord son ré-enrôlement",
  'user.not_found': 'Compte introuvable',
  'user.email.taken': 'Cette adresse e-mail est déjà utilisée',
  'user.self.forbidden': 'Vous ne pouvez pas appliquer cette action à votre propre compte',
  'user.lockout': 'Refusé : plus aucun compte actif ne pourrait gérer les comptes',
  'group.not_found': 'Groupe introuvable',
  'group.name.taken': 'Un groupe porte déjà ce nom',
  'group.builtin.protected': 'Ce groupe intégré ne peut pas être supprimé, ni ses droits modifiés',
  'group.permission.unknown': 'Permission inconnue',
  'group.scope.unknown': 'Bâtiment ou salle inconnus dans la restriction',
  'settings.email.secret_required':
    'Le serveur d’envoi a changé : ressaisissez le mot de passe SMTP ou la clé API Mailgun, qui ne sont jamais envoyés à un serveur pour lequel ils n’ont pas été saisis',
  'package.not_found': 'Paquet introuvable',
  'package.file.not_found': 'Fichier introuvable dans ce paquet : il a peut-être déjà été retiré',
  'package.invalid': 'Paquet invalide',
  'package.file.too_large': 'Fichier trop volumineux',
  'package.file.name_invalid':
    'Nom de fichier refusé : lettres, chiffres, espaces et . _ - ( ) + seulement',
  'package.signature.invalid': 'Signature refusée',
  'package.not_ready': "Ce paquet n'est pas encore déployable",
  'package.retired': 'Ce paquet est retiré : il ne peut plus être installé',
  'package.required': 'Choisissez le paquet à déployer',
  'building.not_found': 'Bâtiment introuvable',
  'building.name.taken': 'Un bâtiment porte déjà ce nom sur cet emplacement',
  'room.not_found': 'Salle introuvable',
  'asset.not_found': 'Actif introuvable',
  'asset.inventory_number.taken': 'Ce numéro d’inventaire est déjà celui d’un autre actif',
  'asset.machine.taken': 'Ce poste a déjà sa fiche d’actif',
  'asset.import.unreadable':
    'Fichier illisible : un CSV ou un classeur Excel avec une colonne de numéros de série est attendu',
  'asset.import.too_large': 'Fichier trop volumineux pour un import',
  'command.forbidden_window': 'Plage interdite : confirmez pour envoyer quand même',
  'schedule.not_found': 'Planification introuvable',
  'report.disabled': 'Le formulaire de signalement est fermé',
  'report.label.invalid': 'Cette étiquette ne correspond à aucun matériel',
  'report.not_found': 'Signalement introuvable',
  'report.already_handled': 'Ce signalement a déjà été traité',
  'report.no_machine': 'Ce signalement ne porte sur aucun poste : clore ou rejeter',
  'directory.reading_refused': 'Lecture d’annuaire refusée',
  'directory.off': 'La lecture de l’annuaire est désactivée sur ce serveur (DIRECTORY_VERIFY)',
  'directory.not_relay':
    'Le serveur lit lui-même l’annuaire (DIRECTORY_VERIFY=ldap) : il n’y a pas de lecteur à désigner',
  'directory.not_ldap':
    'Le serveur ne lit pas lui-même l’annuaire (DIRECTORY_VERIFY n’est pas ldap) : rien à tester',
  'directory.not_eligible':
    'Ce poste ne peut pas lire l’annuaire : il doit être dans un domaine, avec un jeton valide et une identité confirmée',
  'directory.domain_not_found': 'Domaine inconnu',
  'directory.nothing_pending': 'Aucun déplacement en attente pour ce domaine',
  'directory.pending_changed':
    'Une nouvelle lecture a changé les déplacements en attente : relisez-les avant de confirmer',
  'report.no_open_check': 'Aucune vérification n’est ouverte sur ce poste',
  'license.not_found': 'Cette licence n’existe plus',
  'license.too_many': 'Le nombre maximal de licences est atteint',
  'schedule.forbidden_window': 'Cette planification tomberait dans une plage interdite',
  'schedule.in_past': 'Cette date et cette heure sont passées',
  'approval.not_found': 'Cette demande d’approbation n’existe pas ou n’est pas de votre ressort',
  'approval.not_pending': 'Cette demande a déjà été décidée, annulée ou a expiré',
  'approval.own_request': 'Une demande est approuvée par un autre compte que le vôtre',
  'approval.no_approver':
    'Aucun autre compte ne pourrait approuver cette demande : visez moins de postes, ou faites ajuster les groupes ou le réglage par un administrateur',
  'approval.too_many_pending': 'Vous avez trop de demandes en attente d’approbation',
  'approval.not_enough_approvers':
    'Il faut au moins deux comptes capables d’approuver pour activer l’approbation à deux',
  'approval.author_not_allowed':
    'L’auteur de la demande n’a plus son compte ou ses droits : la demande est close',
  'approval.package_gone': 'Le paquet a été supprimé depuis la demande : elle est close',
  'approval.package_changed': 'Le paquet a été modifié depuis la demande : elle est close',
  'approval.nothing_left':
    'Aucun poste de la demande n’est encore dans la portée de son auteur : elle est close',
  'approval.target_grew':
    'La planification vise plus de postes que ceux de la demande : elle est close et la planification suspendue',
  'room.name.taken': 'Une salle porte déjà ce nom dans ce bâtiment',
  'intervention.not_found': 'Intervention introuvable',
  'attachment.not_found': 'Pièce jointe introuvable',
  'attachment.file_missing':
    'Fichier absent du serveur : la pièce jointe est enregistrée, mais son fichier n’a pas été retrouvé (base restaurée sans ses fichiers ?)',
  'attachment.too_large': 'Fichier trop volumineux pour une pièce jointe',
  'attachment.type_refused':
    'Type de fichier refusé : seules les images JPEG, PNG, WebP et les PDF sont acceptés',
  'attachment.too_many': 'Cette ligne porte déjà le nombre maximal de pièces jointes',
  'attachment.duplicate': 'Ce fichier est déjà joint à cette ligne',
  'attachment.quota_exceeded':
    'Espace des pièces jointes plein : supprimez des pièces jointes ou demandez une hausse du quota',
  'attachment.store_unavailable':
    'Ajout de pièces jointes impossible : le volume de stockage n’est pas monté sur le serveur (voir DEPLOYMENT.md)',
  'procedure.not_found': 'Procédure introuvable',
  'procedure.model_unknown': 'Aucun poste du parc n’a ce modèle',
  'procedure.exists': 'Ce modèle a déjà sa procédure : modifiez-la',
  'procedure.changed':
    'Cette procédure a été modifiée ou supprimée entre-temps : relisez-la avant de recommencer',
  'procedure.scope_limited':
    'Refusé : les procédures sont rédigées par les comptes sans limite de lieux',
  'check.not_found': 'Vérification introuvable',
  'check.already_open': 'Une vérification est déjà ouverte sur ce poste',
  'check.closed': 'Cette vérification est déjà close',
  'check.assignee.out_of_reach':
    'Ce compte ne voit pas ce poste (ou ne lit pas les vérifications) : choisissez quelqu’un dont le périmètre le couvre',
  'maintenance.not_found': 'Séance de maintenance introuvable',
  'maintenance.owner.out_of_reach':
    'Ce compte ne peut pas suivre cette maintenance (droits de maintenance ou périmètre insuffisants) : choisissez quelqu’un dont le périmètre couvre ces postes',
  'room.placement.locked':
    "Les postes sont rangés par l'annuaire (ROOM_SOURCE) : le rattachement manuel est désactivé",
  'room.in_group_scope':
    'Le périmètre d’un groupe nomme ce lieu : retirez-le du groupe avant de le supprimer',
  'maintenance.items.not_in_room': 'Ces postes ne sont pas dans la salle de la séance',
  'maintenance.session.empty':
    'Aucun poste fait : dites pourquoi, par une observation générale ou la note d’un poste non fait',
  'maintenance.session.not_author': 'Seul l’auteur de la séance peut lui ajouter des postes',
  'maintenance.session.id_taken':
    'Cet identifiant de séance est déjà celui de la séance d’un autre compte : enregistrez-la de nouveau',
  'request.validation_error': 'Requête invalide',
  'request.rate_limited': 'Trop de tentatives : réessayez dans quelques minutes',
  'http.not_found': 'Ressource introuvable',
  'http.error': 'Erreur',
  'internal.server_error': 'Erreur interne du serveur',
};

const en: Record<keyof typeof fr, string> = {
  'auth.credentials.invalid': 'Invalid credentials',
  'auth.required': 'Authentication required',
  'auth.permission.denied': 'You do not have the required permission',
  'auth.permission.escalation':
    'Refused: you can only grant the rights you hold yourself, on the places open to you, and you cannot change an account or a group that holds more, nor the rights of a group one of whose members holds more (nor the administrators)',
  'auth.scope.restricted':
    'Refused: your account is limited to some places, and this action goes beyond them',
  'auth.session.invalid': 'Your session has ended: please log in again',
  'auth.second_factor.invalid': 'Invalid code, or the sign-in has expired: start over',
  'auth.second_factor.not_enrolled':
    'One of your groups requires two-step verification: turn it on in My account',
  'auth.second_factor.required_by_group':
    'One of your groups requires two-step verification: it cannot be turned off',
  'auth.second_factor.already_enabled': 'Two-step verification is already on',
  'auth.second_factor.not_enabled': 'No two-step verification in progress: start again',
  'auth.second_factor.code_invalid': 'This code does not match',
  'user.external_account': 'This account signs in through the directory: none of this changes here',
  'auth.oidc.disabled': 'Sign-in through the directory is not configured',
  'auth.oidc.already_linked': 'This account is already linked to a directory account',
  'auth.oidc.unavailable': 'The identity service does not answer: sign in with your password',
  'auth.oidc.invalid': 'The directory sign-in could not be verified: start over',
  'auth.oidc.no_group': 'Your directory account belongs to no group allowed on the console',
  'auth.oidc.email_taken':
    'A console account already has this address: sign in with its password and link it from My account',
  'auth.oidc.too_many_groups':
    'Your account belongs to too many groups for the directory token: the administrator must limit the groups sent to those of the application',
  'auth.oidc.no_email': 'The identity service sent no e-mail address',
  'auth.oidc.account_disabled': 'This account is disabled',
  'auth.oidc.denied': 'Directory sign-in cancelled',
  'webhook.not_found': 'This webhook no longer exists',
  'webhook.destination_refused': 'This address cannot receive webhooks',
  'webhook.too_many': 'The maximum number of webhooks has been reached',
  'webhook.url.scheme':
    'The address must start with https:// (http:// only for a host the operator allowed)',
  'webhook.url.credentials': 'The address must not contain a user name or a password',
  'webhook.url.host': 'Invalid address',
  'webhook.url.unresolved': 'This host name cannot be found',
  'webhook.url.internal':
    'This address is on an internal network: refused, unless the operator allowed the host (WEBHOOK_ALLOWED_HOSTS)',
  'api_token.not_found': 'This token no longer exists',
  'api_token.too_many': 'The maximum number of live tokens has been reached',
  'api_token.forbidden_here': 'An API token cannot act on the account itself',
  'api_token.sign_in_again':
    'Sign in again through the directory to create a token: the sign-in must be less than ten minutes old',
  'auth.session.not_found': 'Session not found or already closed',
  'auth.token.missing': 'Missing token',
  'auth.token.invalid': 'Invalid token',
  'auth.token.revoked': 'Revoked token',
  'auth.enrollment_secret.invalid': 'Invalid enrolment secret',
  'password.current.invalid': 'Current password is incorrect',
  'password.reset_token.invalid': 'This reset link is invalid or has expired',
  'password.unchanged': 'The new password must differ from the current one',
  'machine.not_found': 'Computer not found',
  'machine.merge.self': 'A computer cannot be merged with itself',
  'machine.enrollment.approval_required':
    'This computer is already enrolled: its re-enrolment awaits an administrator’s approval',
  'machine.enrollment.revoked':
    'Computer revoked: allow its re-enrolment from its page for it to come back',
  'machine.token_revoked': 'This computer’s token is revoked: allow its re-enrolment first',
  'user.not_found': 'Account not found',
  'user.email.taken': 'This e-mail address is already in use',
  'user.self.forbidden': 'You cannot apply this action to your own account',
  'user.lockout': 'Refused: no active account would be left to manage accounts',
  'group.not_found': 'Group not found',
  'group.name.taken': 'A group already has this name',
  'group.builtin.protected': 'This built-in group cannot be deleted, nor its rights changed',
  'group.permission.unknown': 'Unknown permission',
  'group.scope.unknown': 'Unknown building or room in the restriction',
  'settings.email.secret_required':
    'The sending server has changed: enter the SMTP password or the Mailgun API key again, which are never sent to a server they were not entered for',
  'package.not_found': 'Package not found',
  'package.file.not_found': 'File not found in this package: it may already have been removed',
  'package.invalid': 'Invalid package',
  'package.file.too_large': 'File too large',
  'package.file.name_invalid': 'File name refused: letters, digits, spaces and . _ - ( ) + only',
  'package.signature.invalid': 'Signature refused',
  'package.not_ready': 'This package cannot be deployed yet',
  'package.retired': 'This package is retired: it can no longer be installed',
  'package.required': 'Choose the package to deploy',
  'building.not_found': 'Building not found',
  'building.name.taken': 'A building already has this name at this location',
  'room.not_found': 'Room not found',
  'asset.not_found': 'Asset not found',
  'asset.inventory_number.taken': 'This inventory number already belongs to another asset',
  'asset.machine.taken': 'This computer already has its asset record',
  'asset.import.unreadable':
    'Unreadable file: a CSV or an Excel workbook with a serial number column is expected',
  'asset.import.too_large': 'File too large for an import',
  'command.forbidden_window': 'Forbidden window: confirm to send it anyway',
  'schedule.not_found': 'Schedule not found',
  'report.disabled': 'The report form is closed',
  'report.label.invalid': 'This label matches no equipment',
  'report.not_found': 'Report not found',
  'report.already_handled': 'This report was already handled',
  'report.no_machine': 'This report is about no computer: close or reject it',
  'directory.reading_refused': 'Directory reading refused',
  'directory.off': 'Directory reading is turned off on this server (DIRECTORY_VERIFY)',
  'directory.not_relay':
    'The server reads the directory itself (DIRECTORY_VERIFY=ldap): there is no reader to designate',
  'directory.not_ldap':
    'The server does not read the directory itself (DIRECTORY_VERIFY is not ldap): nothing to test',
  'directory.not_eligible':
    'This computer cannot read the directory: it must be in a domain, with a valid token and a confirmed identity',
  'directory.domain_not_found': 'Unknown domain',
  'directory.nothing_pending': 'No pending move for this domain',
  'directory.pending_changed':
    'A new reading changed the pending moves: read them again before confirming',
  'report.no_open_check': 'No check is open on this computer',
  'license.not_found': 'This licence no longer exists',
  'license.too_many': 'The maximum number of licences has been reached',
  'schedule.forbidden_window': 'This schedule would run inside a forbidden window',
  'schedule.in_past': 'This date and time are past',
  'approval.not_found': 'This approval request does not exist or is not yours to see',
  'approval.not_pending': 'This request was already decided, cancelled or has expired',
  'approval.own_request': 'A request is approved by another account than yours',
  'approval.no_approver':
    'No other account could approve this request: target fewer computers, or have an administrator adjust the groups or the setting',
  'approval.too_many_pending': 'You have too many requests waiting for approval',
  'approval.not_enough_approvers':
    'At least two accounts able to approve are needed to turn two-person approval on',
  'approval.author_not_allowed':
    'The author of the request no longer has their account or rights: the request is closed',
  'approval.package_gone': 'The package was deleted since the request: it is closed',
  'approval.package_changed': 'The package changed since the request: it is closed',
  'approval.nothing_left':
    'None of the request’s computers is in its author’s scope any more: it is closed',
  'approval.target_grew':
    'The schedule targets more computers than the request did: the request is closed and the schedule suspended',
  'room.name.taken': 'A room already has this name in this building',
  'intervention.not_found': 'Intervention not found',
  'attachment.not_found': 'Attachment not found',
  'attachment.file_missing':
    'File missing from the server: the attachment is recorded, but its file was not found (database restored without its files?)',
  'attachment.too_large': 'File too large for an attachment',
  'attachment.type_refused':
    'File type refused: only JPEG, PNG and WebP images and PDFs are accepted',
  'attachment.too_many': 'This line already holds the maximum number of attachments',
  'attachment.duplicate': 'This file is already attached to this line',
  'attachment.quota_exceeded':
    'Attachment storage full: delete attachments or ask for a larger quota',
  'attachment.store_unavailable':
    'Attachments cannot be added: the storage volume is not mounted on the server (see DEPLOYMENT.md)',
  'procedure.not_found': 'Procedure not found',
  'procedure.model_unknown': 'No computer of the fleet has this model',
  'procedure.exists': 'This model already has its procedure: edit it',
  'procedure.changed':
    'This procedure was changed or deleted in the meantime: read it again before retrying',
  'procedure.scope_limited':
    'Refused: procedures are written by accounts not limited to some places',
  'check.not_found': 'Check not found',
  'check.already_open': 'A check is already open on this computer',
  'check.closed': 'This check is already closed',
  'check.assignee.out_of_reach':
    'This account does not see this computer (or does not read checks): choose someone whose scope covers it',
  'maintenance.not_found': 'Maintenance session not found',
  'maintenance.owner.out_of_reach':
    'This account cannot follow this maintenance (insufficient maintenance rights or scope): choose someone whose scope covers these computers',
  'room.placement.locked':
    'Computers are filed by the directory (ROOM_SOURCE): manual placement is disabled',
  'room.in_group_scope':
    'A group’s scope names this place: remove it from the group before deleting it',
  'maintenance.items.not_in_room': 'These computers are not in the session’s room',
  'maintenance.session.empty':
    'No computer done: say why, with a general note or the note of a computer not done',
  'maintenance.session.not_author': 'Only the author of the session can add computers to it',
  'maintenance.session.id_taken':
    'This session identifier already belongs to another account’s session: save it again',
  'request.validation_error': 'Invalid request',
  'request.rate_limited': 'Too many attempts: try again in a few minutes',
  'http.not_found': 'Resource not found',
  'http.error': 'Error',
  'internal.server_error': 'Internal server error',
};

export default { fr, en };
