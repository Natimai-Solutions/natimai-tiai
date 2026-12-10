# Tia'i — Frontend (console)

*Version française : [README.md](README.md)*

Standalone Quasar / Vue 3 SPA (TypeScript). Serves the supervision console.

## Development

npm 11 or newer is required (`npm install -g npm@11` with Node 22, which
ships npm 10): `package-lock.json` is written by npm 11, and npm 10 rejects it.

```bash
cd frontend
npm install          # also runs `quasar prepare`
npm run dev          # http://localhost:9000 (proxy /api -> http://localhost:8000)
```

## Build

```bash
npm run build        # generates dist/spa, served by nginx (see Dockerfile)
```

## Layout

```
src/
  boot/i18n.ts              vue-i18n, account or browser language, Quasar pack
  i18n/                     translations: importable `t()`, offered languages (locales.ts),
                            per-domain catalogues in messages/ (French and English)
  boot/axios.ts             axios instance (baseURL = API_BASE_URL, default /api/v1); on 401,
                            a single shared POST /auth/refresh, then the request is replayed
  services/session.ts       in-memory access token, 401 logic and silent refresh
                            at startup (tested separately from the axios instance)
  composables/              reusable page logic (auto-refresh,
                            fleet filter lists, bulk actions, columns)
  layouts/MainLayout.vue    application shell
  pages/MachinesPage.vue    computer list: the URL ⇄ server ⇄ components wiring
  pages/MachineDetailPage   a computer's detail page (tabs, including History: maintenance + log)
  pages/RoomsPage.vue       rooms and buildings; RoomDetailPage: a room and its computers
  pages/TasksPage.vue       "My tasks": assigned checks, maintenance to do
  pages/GroupsPage.vue      permission groups (resources × actions grid)
  pages/SettingsPage.vue    fleet defaults (maintenance)
  pages/AuditPage.vue       audit log (permission audit:read): filters and page in the URL
  components/machines-list/ pieces of the computer list: toolbar, filters
                            (bar, collapsed panel, chips), bulk actions, table
  components/machine/       cards and dialogs of a computer's detail page
  components/check|maintenance|room   dialogs for the fleet operations workstreams
  components/audit/         filters and detail of an audit log entry
  utils/permissions.ts      permission catalogue, mirror of the backend; auth.can()
  router/                   routes
  services/machines.ts      typed API calls
  utils/format.ts           shared labels and colors
  utils/machineQuery.ts     computer list URL → API parameters (also read by the detail page)
  utils/machineListFilters  list filters: URL ⇄ filters → API parameters, chips
  utils/machineListTable    list columns, sort and page in the URL
  utils/auditLabels.ts      labels of audit actions / resources, summary of details
  utils/auditQuery.ts       URL state of the log; period (local days → since/until)
  test/                     component test tooling (Quasar, fixtures)
```

Logic that draws nothing lives in `utils/` as pure functions, tested
without a DOM; components only wire it in. The URL remains the source of
truth for filters: a component emits a new state, the page writes it to the
URL, and it is re-reading the URL that reloads the list.

The interface is in French down to Quasar's internal labels
(table pagination, date pickers): `framework.lang: 'fr'` in
`quasar.config.ts`, then the pack for the current language (`boot/i18n.ts`). A
page only overrides one of these labels when it wants something other than the
pack.

## Languages

The console is in French and English (`dev/plan-console-bilingue.md` (in French)). An
account chooses its language in "My account"; with no choice, the console follows the
browser.

- An interface text lives in a catalogue, `src/i18n/messages/<domain>.ts`,
  with its French and English side by side; the English is typed from the
  French (`Translation`), so a key without a translation does not compile.
- It is written `t('domain.key')`, with `t` imported from `src/i18n` — in the
  script as in the template, never `$t`: the tests mount the
  components without the plugin.
- Never call `t()` when a module loads or in a constant: the language
  changes without reloading the page. Columns and option lists are
  `computed`, utilities are functions.
- Dates and numbers are formatted with `intlTag()` (`fr-FR` or
  `en-GB`), never a hard-coded `'fr-FR'`.
- The server sends codes and parameters alongside its French text
  (package problems, validation refusals, command verdicts, server
  variables…): the console writes the sentence; an unknown code keeps the server's
  text. The shared case sets `backend/tests/data/*_fr.json`
  check that the console's French is the server's.
- Messages for the API's error codes are in
  `src/i18n/messages/errorCodes.ts`; the backend test `test_errors_unit.py`
  checks that every code is there in French and in English.
- `src/i18n/noHardcodedFrench.spec.ts` rejects French interface text
  outside the catalogues (a line that must keep it carries `i18n-ignore`).
- A new language is added to `LOCALES` (`src/i18n/locales.ts`) and to every
  catalogue, and is only offered once complete.

## Light and dark theme

The console follows the system theme (`dark: 'auto'`). Every tinted fill goes
through a `surface-*` class from `src/css/surfaces.scss` (`surface-blue`,
`surface-orange`, `surface-red`…), which sets background and text in both modes
at 4.5:1 at least; secondary text through `text-muted`, a highlighted
value through `text-strong`; a colour set in CSS through a `--ti-*` variable
(borders, chart tints). Never `bg-<tint>-1/2/3`, `bg-white`,
`text-grey*`, `text-black` or a `$q.dark.isActive` ternary: the test
`src/test/no-fixed-light-colors.spec.ts` fails.

## Accessibility

- An icon button carries an `aria-label` (a tooltip does not provide an accessible
  name); a `q-input` / `q-select` a `label` or an `aria-label` (a
  placeholder is not one).
- What leads elsewhere is a link (`router-link`, `:to`), never an `@click`
  on a card or a block: reachable by keyboard, openable in a new
  tab. In a table, the name is the link (`row-link` class, underlined) and
  it alone opens the detail page: the rest of the row is text that can be
  selected and copied, double-click included. No `@row-click`; a row
  with no name to follow (audit log) has a button.
- Every page has an `h1` and a tab title (the route's `meta.title`).
- A state is not conveyed by colour alone: the antivirus badge says "Not up
  to date".
- A confirmation names its action on its button ("Restart 12 computers"),
  in red when it may cost work (`commandConfirm`).
- A page that could never load says so (`LoadErrorBanner`).

These rules are checked by `src/test/quasar-a11y.spec.ts`.

## Tests

```bash
npm test                 # the whole suite
npm run test:coverage    # with coverage and its thresholds
npx vitest run --project components   # component tests only
```

Two Vitest projects (`vitest.config.ts`):

- **unit** — services, utils, composables, in a `node` environment. A
  composable that needs a DOM says so at the top of its file
  (`// @vitest-environment jsdom`).
- **components** — every `*.spec.ts` under `src/components/` and `src/pages/`, in
  `jsdom`. The setup file (`src/test/setupComponents.ts`) installs
  Quasar like the application does (same plugins, French language pack) and
  replaces the axios instance with a stub that refuses every call: a component
  test talks to no server, and one that wants a response mocks the
  service it needs.

`<q-…>` tags are resolved at compile time by Quasar's Vite plugin,
as in the build: a mounted component renders the real Quasar components, not
stubs. They are found with `findComponent(QSelect)` and driven by
emitting their events (`vm.$emit('update:modelValue', …)`) or by clicking;
a test reads what the component emits, not its internal state. Shared computer
data is in `src/test/fixtures.ts`.

Coverage measures `composables/`, `services/`, `utils/` and the component
folders in which **every** component has its tests (currently
`components/machines-list/`). Measuring all of `src/components/` would count some
thirty dialogs and cards still without tests, and would turn the thresholds into a
backlog counter rather than a safeguard; a folder joins the scope
once its components are all covered.

## Auto-refresh

The dashboard and a computer's detail page refresh themselves via
`composables/useAutoRefresh.ts`, every **90 s** — a little more than the
agent's heartbeat (60 s). The console can only show what the last
heartbeat wrote: polling faster than the computers report would cost
requests without ever showing anything new, and an _equal_ period would beat
against theirs.

Three safeguards, each one a bug that would otherwise have shipped:

- **nothing while a tab is hidden** (a console left open overnight
  would fire a thousand requests for a screen nobody is looking at), with
  an immediate catch-up when the tab comes back;
- **never two refreshes in flight**;
- **failures are swallowed** — a notification every 90 s on an unstable
  link is worse than data one cycle behind. The 401 is the exception and
  is handled where it belongs, in the axios interceptor.

The **audit log** does not refresh itself: it is read like an archive,
and rows sliding under a reader in the middle of comparing two of them
would be worse than a view one click behind. Only "Refresh" reloads it.

Automatic refreshes do **not** turn on the spinner: only the
"Refresh" button does. The detail page pauses while a
dialog is open above its tables.

## End-to-end tests (Playwright)

`e2e/` drives the console in a real browser against the real stack —
Caddy, API, worker, PostgreSQL —, where unit and component tests
stop: login and session cookie, a reload that survives thanks to
the session alone, logout that really closes the session, a command launched
from a button and read back on the detail page, audit log, a setting read back after
reload. CI runs them on every PR ("Console (bout en bout)" job).

Locally, bring up the dev stack, then run the tests:

```bash
cd deploy
cp .env.example .env    # TIAI_SERVER_NAME=localhost, ENVIRONMENT=local
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
cd ../frontend
npx playwright install chromium   # once
npm run test:e2e
```

Useful variables: `E2E_BASE_URL` (default `https://localhost`),
`E2E_ADMIN_EMAIL` / `E2E_ADMIN_PASSWORD` and `E2E_ENROLLMENT_SECRET` (defaults:
the values from `deploy/.env.example`), `E2E_CHROMIUM_PATH` for an
already installed Chromium. The tests write to the stack's database (enrolled computers,
modified threshold): a dev database, never a fleet's. Login is
limited to 10 attempts per 5 minutes: beyond that, restarting the `backend` service
resets the limiter.
