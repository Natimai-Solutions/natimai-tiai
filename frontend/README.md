# Tia'i — Frontend (console)

*English version: [README.en.md](README.en.md)*

SPA Quasar / Vue 3 autonome (TypeScript). Sert la console de supervision.

## Dév

npm 11 ou plus récent est requis (`npm install -g npm@11` avec Node 22, qui
livre npm 10) : `package-lock.json` est écrit par npm 11, et npm 10 le refuse.

```bash
cd frontend
npm install          # exécute aussi `quasar prepare`
npm run dev          # http://localhost:9000 (proxy /api -> http://localhost:8000)
```

## Build

```bash
npm run build        # génère dist/spa, servi par nginx (cf. Dockerfile)
```

## Layout

```
src/
  boot/i18n.ts              vue-i18n, langue du compte ou du navigateur, pack Quasar
  i18n/                     traductions : `t()` importable, langues offertes (locales.ts),
                            catalogues par domaine dans messages/ (français et anglais)
  boot/axios.ts             instance axios (baseURL = API_BASE_URL, défaut /api/v1) ; sur 401,
                            un seul POST /auth/refresh partagé puis la requête rejouée
  services/session.ts       jeton d'accès en mémoire, logique du 401 et rafraîchissement
                            silencieux au démarrage (testés à part de l'instance axios)
  composables/              logique de page réutilisable (rafraîchissement auto,
                            listes de filtres du parc, actions de masse, colonnes)
  layouts/MainLayout.vue    coquille applicative
  pages/MachinesPage.vue    liste des postes : le câblage URL ⇄ serveur ⇄ composants
  pages/MachineDetailPage   fiche d'un poste (onglets, dont Historique : maintenance + journal)
  pages/RoomsPage.vue       salles et bâtiments ; RoomDetailPage : une salle et ses postes
  pages/TasksPage.vue       « Mes tâches » : vérifications affectées, maintenances à faire
  pages/GroupsPage.vue      groupes de droits (grille ressources × actions)
  pages/SettingsPage.vue    défauts du parc (maintenance)
  pages/AuditPage.vue       journal d'audit (permission audit:read) : filtres et page dans l'URL
  components/machines-list/ morceaux de la liste des postes : barre d'outils, filtres
                            (barre, panneau replié, puces), actions de masse, tableau
  components/machine/       cartes et dialogues de la fiche d'un poste
  components/check|maintenance|room   dialogues des chantiers d'exploitation
  components/audit/         filtres et détail d'une entrée du journal d'audit
  utils/permissions.ts      catalogue des permissions, miroir du backend ; auth.can()
  router/                   routes
  services/machines.ts      appels API typés
  utils/format.ts           libellés et couleurs partagés
  utils/machineQuery.ts     URL de la liste des postes → paramètres API (lue aussi par la fiche)
  utils/machineListFilters  filtres de la liste : URL ⇄ filtres → paramètres API, puces
  utils/machineListTable    colonnes de la liste, tri et page dans l'URL
  utils/auditLabels.ts      libellés des actions / ressources d'audit, résumé des détails
  utils/auditQuery.ts       état URL du journal ; période (jours locaux → since/until)
  test/                     outillage des tests de composants (Quasar, fixtures)
```

La logique qui ne dessine rien vit dans `utils/` en fonctions pures, testées
sans DOM ; les composants ne font que la brancher. L'URL reste la source de
vérité des filtres : un composant émet un nouvel état, la page l'écrit dans
l'URL, et c'est la relecture de l'URL qui recharge la liste.

L'interface est en français jusque dans les libellés internes de Quasar
(pagination des tableaux, sélecteurs de date) : `framework.lang: 'fr'` dans
`quasar.config.ts`, puis le pack de la langue courante (`boot/i18n.ts`). Une
page ne surcharge un de ces libellés que lorsqu'elle veut autre chose que le
pack.

## Langues

La console est en français et en anglais (`dev/plan-console-bilingue.md`). Un
compte choisit sa langue dans « Mon compte » ; sans choix, la console suit le
navigateur.

- Un texte d'interface vit dans un catalogue, `src/i18n/messages/<domaine>.ts`,
  avec son français et son anglais côte à côte ; l'anglais est typé d'après le
  français (`Translation`), une clé sans traduction ne compile pas.
- Il s'écrit `t('domaine.cle')`, avec `t` importé de `src/i18n` — dans le
  script comme dans le gabarit, jamais `$t` : les tests montent les
  composants sans le plugin.
- Jamais de `t()` au chargement d'un module ni dans une constante : la langue
  change sans recharger la page. Colonnes et listes d'options sont des
  `computed`, les utilitaires des fonctions.
- Les dates et nombres se mettent en forme avec `intlTag()` (`fr-FR` ou
  `en-GB`), jamais un `'fr-FR'` écrit en dur.
- Le serveur envoie des codes et des paramètres à côté de son texte français
  (problèmes de paquet, refus de validation, verdicts de commande, variables
  du serveur…) : la console écrit la phrase ; un code inconnu garde le texte
  du serveur. Les jeux de cas partagés `backend/tests/data/*_fr.json`
  vérifient que le français de la console est celui du serveur.
- Les messages des codes d'erreur de l'API sont dans
  `src/i18n/messages/errorCodes.ts` ; le test backend `test_errors_unit.py`
  vérifie que chaque code y figure en français et en anglais.
- `src/i18n/noHardcodedFrench.spec.ts` refuse un texte d'interface français
  hors des catalogues (une ligne qui doit le garder porte `i18n-ignore`).
- Une nouvelle langue s'ajoute à `LOCALES` (`src/i18n/locales.ts`) et à chaque
  catalogue, et n'est proposée qu'une fois complète.

## Thème clair et sombre

La console suit le thème du système (`dark: 'auto'`). Tout aplat teinté passe
par une classe `surface-*` de `src/css/surfaces.scss` (`surface-blue`,
`surface-orange`, `surface-red`…), qui fixe fond et texte dans les deux modes
à 4,5:1 au moins ; le texte secondaire par `text-muted`, une valeur mise en
avant par `text-strong` ; une couleur posée en CSS par une variable `--ti-*`
(bordures, teintes de graphique). Jamais `bg-<teinte>-1/2/3`, `bg-white`,
`text-grey*`, `text-black` ni ternaire `$q.dark.isActive` : le test
`src/test/no-fixed-light-colors.spec.ts` échoue.

## Accessibilité

- Un bouton icône porte un `aria-label` (un tooltip ne donne pas de nom
  accessible) ; un `q-input` / `q-select` un `label` ou un `aria-label` (un
  placeholder n'en est pas un).
- Ce qui mène ailleurs est un lien (`router-link`, `:to`), jamais un `@click`
  sur une carte ou un bloc : atteignable au clavier, ouvrable dans un nouvel
  onglet. Dans un tableau, le nom est le lien (classe `row-link`, souligné) et
  lui seul ouvre la fiche : le reste de la ligne est du texte que l'on
  sélectionne et copie, double-clic compris. Pas de `@row-click` ; une ligne
  sans nom à suivre (journal d'audit) a un bouton.
- Chaque page a un `h1` et un titre d'onglet (`meta.title` de la route).
- Un état ne se dit pas qu'en couleur : le badge antivirus écrit « non à
  jour ».
- Une confirmation nomme son action sur son bouton (« Redémarrer 12 postes »),
  en rouge quand elle peut coûter du travail (`commandConfirm`).
- Une page qui n'a jamais pu charger l'affiche (`LoadErrorBanner`).

Ces règles sont vérifiées par `src/test/quasar-a11y.spec.ts`.

## Tests

```bash
npm test                 # toute la suite
npm run test:coverage    # avec la couverture et ses seuils
npx vitest run --project components   # seulement les tests de composants
```

Deux projets Vitest (`vitest.config.ts`) :

- **unit** — services, utils, composables, en environnement `node`. Un
  composable qui a besoin d'un DOM le dit en tête de son fichier
  (`// @vitest-environment jsdom`).
- **components** — tout `*.spec.ts` sous `src/components/` et `src/pages/`, en
  `jsdom`. Le fichier de mise en place (`src/test/setupComponents.ts`) installe
  Quasar comme l'application (mêmes plugins, pack de langue français) et
  remplace l'instance axios par un bouchon qui refuse tout appel : un test de
  composant ne parle à aucun serveur, et celui qui veut une réponse simule le
  service dont il a besoin.

Les balises `<q-…>` sont résolues à la compilation par le plugin Vite de Quasar,
comme dans le build : un composant monté rend les vrais composants Quasar, pas
des bouchons. On les retrouve avec `findComponent(QSelect)` et on les pilote en
émettant leurs événements (`vm.$emit('update:modelValue', …)`) ou en cliquant ;
un test lit ce que le composant émet, pas son état interne. Les données de poste
communes sont dans `src/test/fixtures.ts`.

La couverture mesure `composables/`, `services/`, `utils/` et les dossiers de
composants dont **chaque** composant a ses tests (aujourd'hui
`components/machines-list/`). Mesurer tout `src/components/` compterait une
trentaine de dialogues et de cartes encore sans test, et ferait des seuils un
compteur d'arriéré plutôt qu'un garde-fou ; un dossier rejoint le périmètre
quand ses composants sont tous couverts.

## Rafraîchissement automatique

Le tableau de bord et la fiche d'un poste se rafraîchissent seuls via
`composables/useAutoRefresh.ts`, toutes les **90 s** — un peu plus que le
heartbeat de l'agent (60 s). La console ne peut afficher que ce que le dernier
heartbeat a écrit : interroger plus vite que les postes ne remontent coûterait
des requêtes sans jamais rien montrer de neuf, et une période _égale_ battrait
avec la leur.

Trois garde-fous, chacun étant un bug qu'on aurait sinon livré :

- **rien pendant qu'un onglet est masqué** (une console laissée ouverte la nuit
  tirerait un millier de requêtes pour un écran que personne ne regarde), avec
  rattrapage immédiat au retour sur l'onglet ;
- **jamais deux rafraîchissements en vol** ;
- **les échecs sont avalés** — une notification toutes les 90 s sur un lien
  instable est pire qu'une donnée d'un cycle de retard. Le 401 fait exception et
  est traité là où il doit l'être, dans l'intercepteur axios.

Le **journal d'audit** ne se rafraîchit pas seul : il se lit comme une archive,
et des lignes qui glisseraient sous un lecteur en train d'en comparer deux
seraient pires qu'une vue d'un clic de retard. Seul « Actualiser » le recharge.

Les rafraîchissements automatiques n'allument **pas** le spinner : seul le
bouton « Actualiser » le fait. La fiche détail se met en pause tant qu'une
boîte de dialogue est ouverte au-dessus de ses tableaux.

## Tests de bout en bout (Playwright)

`e2e/` pilote la console dans un vrai navigateur contre la vraie stack —
Caddy, API, worker, PostgreSQL —, là où les tests unitaires et de composants
s'arrêtent : connexion et cookie de session, rechargement qui survit grâce à
la session seule, déconnexion qui ferme vraiment la session, commande lancée
d'un bouton et relue sur la fiche, journal d'audit, réglage relu après
rechargement. La CI les joue à chaque PR (job « Console (bout en bout) »).

En local, lever la stack de dev puis lancer les tests :

```bash
cd deploy
cp .env.example .env    # TIAI_SERVER_NAME=localhost, ENVIRONMENT=local
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
cd ../frontend
npx playwright install chromium   # une fois
npm run test:e2e
```

Variables utiles : `E2E_BASE_URL` (défaut `https://localhost`),
`E2E_ADMIN_EMAIL` / `E2E_ADMIN_PASSWORD` et `E2E_ENROLLMENT_SECRET` (défauts :
les valeurs de `deploy/.env.example`), `E2E_CHROMIUM_PATH` pour un Chromium
déjà installé. Les tests écrivent dans la base de la stack (postes enrôlés,
seuil modifié) : une base de dev, jamais celle d'un parc. La connexion est
limitée à 10 essais par 5 minutes : au-delà, redémarrer le service `backend`
remet le limiteur à zéro.
