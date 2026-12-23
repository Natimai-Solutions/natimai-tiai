# Tia'i

*Version française : [README.md](README.md)*

[![CI](https://github.com/Natimai-Solutions/natimai-Tiai/actions/workflows/ci.yml/badge.svg)](https://github.com/Natimai-Solutions/natimai-tiai/actions/workflows/ci.yml)
[![Backend coverage](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/jburckel/80b72bc52448a36bc1a08370a68c88a1/raw/tiai-coverage-backend.json)](https://github.com/Natimai-Solutions/natimai-Tiai/actions/workflows/ci.yml)
[![Frontend coverage](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/jburckel/80b72bc52448a36bc1a08370a68c88a1/raw/tiai-coverage-frontend.json)](https://github.com/Natimai-Solutions/natimai-Tiai/actions/workflows/ci.yml)

> **IT fleet management console** — centralised control of a fleet of Windows computers.
>
> *"Tīa'i"* — in Reo Tahiti: *guardian, watchman, to keep, to protect.*

Tia'i collects the state of the Windows computers of a fleet, triggers remote
actions and presents it all in a web console. A lightweight agent, deployed by
GPO, polls the server at regular intervals: the server never connects to the
computers, which gets through NAT and firewalls without opening any inbound flow
and naturally handles computers that are switched off.

## Visual overview

![Tia'i dashboard](images/Dashboard.png)

![Tia'i computer list](images/Postes.png)

![My tasks: assigned checks and maintenance to do](images/MesTaches.png)

![A room: its computers, its cycle and its maintenance owner](images/Salle.png)

![A computer's page, History tab: maintenance and intervention log](images/FichePosteHistorique.png)

![Permission groups, including one confined to a building](images/Groupes.png)

![A winget package and the tracking of its deployment to a room](images/Paquet.png)

## Features

- **Microsoft Defender** — state of the signatures and of real-time protection,
  threat history, quick or full scan and signature update that can be triggered
  remotely, on one computer or on the whole fleet.
- **Windows Update** — pending updates computer by computer, remote installation
  (drivers included or not), required restart reported and then triggered on
  explicit decision — never automatically. Reset of the Windows Update
  components (Microsoft procedure) for a computer that no longer updates at
  all.
- **Maintenance & diagnostics** — a closed catalogue of common Windows commands
  (group policies, DNS cache, clock, print spooler, integrity and disk checks)
  and two read-only diagnostics whose output is shown in the console.
- **Power** — remote restart and shutdown, each behind a confirmation,
  announced to the logged-on user sixty seconds in advance and rate-limited by
  the agent itself. And the way back: a **Wake-on-LAN** wake sent by the
  server — the computer is off, there is no agent left to talk to — to the
  broadcast address of its own subnet, on one computer or on a whole room.
  Server hosted far from the computers? The wake is **relayed by a neighboring
  computer**: the first powered-on computer of the same location to contact
  the server sends the magic packet in its place.
- **Locations, buildings and rooms** — each agent can declare where its
  computer is ("Lycée de Tamanui"), through its configuration or through the
  registry, hence through GPO. The computer list can be filtered and sorted by
  location, a command can target a whole site, and that is what tells the
  Wake-on-LAN relay which computer is on the right wire. The console then
  arranges the computers by **building and room**: a building carries the
  location, a room inherits it, and a computer whose agent declares a location
  other than its room's is **flagged** — a mistargeted GPO or a computer moved
  without its room — never refused. By hand, or **from the directory**: the
  agent reports the organizational unit of its computer object and its
  Location attribute, and the server turns them into rooms (`ROOM_SOURCE`).
- **Requested checks** — "go and look at this computer": a request with
  instructions, assigned to someone or left for anyone to take, only one open
  per computer, closed with a dated note that stays on the request and is
  recorded in the computer's history. Everyone finds their own in "My tasks".
- **Maintenance** — a default cycle for the fleet, to be overridden per room or
  per computer (or to be excluded), an owner at the same three levels, and for
  each owner their list of rooms and computers to do, overdue or due. A maintenance
  session is entered in one go for a whole room: a general observation, a checkbox and
  a note per computer, and each computer starts a new cycle with its line in
  its history. Handing over a maintenance means changing its owner.
- **Intervention log** — each computer carries its log: failure, software
  install, upgrade, maintenance, check, entered from its page with a date that
  can predate the console, read from top to bottom like a notebook. Deletions
  are tracked.
- **Alerts** — eight rules evaluated by the server every five minutes on what
  the computers already report: system disk almost full, unhealthy disk,
  unencrypted system volume (laptops by default), restart pending for too long,
  **unsupported Windows** (according to version and edition: Pro, Education,
  LTSC), forbidden software installed, computer out of contact, warranty about
  to end. An alert opens and resolves on its own, with its date; it is on the
  computer's page, on a page that groups them by rule, in the daily summary,
  and can open a check on the computer. An unhealthy disk is reported by e-mail
  on the spot. Rules, thresholds and the list of forbidden software are set in
  Settings.
- **Assets** — what the computer does not know about itself: inventory number,
  purchase date, in-service date, supplier, end of warranty, price, status (in stock, in
  service, in repair, on loan, retired) and loans. Entered on the page, or
  **imported** from a CSV file or an Excel workbook matched on serial numbers,
  with a preview before writing. Equipment without an agent — video
  projectors, printers, screens — has its place in the rooms, or is
  **attached to a computer** as a peripheral (screen, docking station,
  webcam…): it then follows the computer's room, and keeps its label and its
  history when it moves to another computer. The **external screens** the
  agent sees connected (make, model, serial number, year of manufacture)
  attach themselves; they are never detached automatically. Each piece of
  equipment carries a **physical condition** (good, worn, faulty) beside its
  status. **QR labels**
  are printed in batches or per room; when scanned, they open the page of the
  computer or of the equipment. The age of the fleet is counted from the
  in-service date, failing that the purchase date, failing that an estimate
  read off the computer (the earliest of: BIOS date, Windows installation,
  first contact); a retired computer leaves the counters and the alerts, and the
  page says whether the hardware can move to **Windows 11**. A separate
  permission (`asset`), so that the purchase price is not readable by everyone.
- **Reports** — a computer's QR label opens, for whoever scans it without an
  account, a two-language form to report a failure (category, text, optional
  contact). Reports land in a queue: a technician turns them into a check,
  attaches them to the open one or closes them. Disabled by default, bounded,
  revealing nothing about the computer. Checks now have a priority, a category
  and a due date.
- **Schedules** — a command run later or every week, on a room, a building, a
  selection or the whole fleet, at the time of the console's time zone.
  "Wake first" and "shut down afterwards" options (only the computers that
  were woken, never an open session), blackout windows during class hours, and
  **staged deployment** (pilot room, observation, failure threshold) for
  updates and packages. Each run rechecks its author's account and
  permissions: scheduling does not let anyone keep a lost permission.
- **Compliance** — ten closed checks per computer, read as "7 of 9" rather
  than as a score: encryption, Secure Boot, TPM 2.0, antivirus, critical
  patches, restart, supported Windows, agent up to date, firewall, local
  administrators. A column and a filter in the list, a dashboard card, details
  on the computer's page. **Third-party updates** known to winget have their
  tab on the Software page, with the share of computers up to date. Local
  administrators and winget are only collected if the agent is allowed to
  (disabled by default).
- **Software licences** — what the school is entitled to install: programs
  covered (a fragment of their name, all versions included), number of
  computers, expiry, supplier and order reference — never the key. The
  Software page says "32 installations for 30 licences" and leads to the
  computers concerned; licences that are exceeded or about to expire have
  their dashboard card and their section in the daily summary.
- **Trends** — how the dashboard counters evolve over 3, 12 or 24 months
  (snapshotted every day, kept per place: an account confined to some places
  sees the sum of its own), month-by-month indicators (time to close checks,
  maintenance done on time, success of commands and deployments), recurring
  failures by model or by room, relative to the number of computers, and an
  Excel report. History starts at deployment: nothing is invented.
- **Two-person approval** — optionally, beyond a number of computers (40 by
  default), a risky command (restart, shutdown, updates, deployment of a
  package) or a risky schedule is not sent: it waits for the agreement of a
  second account that holds the same permissions and sees all the targeted
  computers, on the "Approvals" page (badge in the menu, e-mail, webhook
  `approval.requested`). What is approved is the list frozen at request time,
  rechecked at the time of approval. Settings refuses to turn it on with only
  one account able to approve (when turned on by the environment, it then
  refuses risky actions beyond the threshold).
- **Attachments and procedures** — a line of a computer's log carries its
  photos and PDFs (ten at most, recognised by their content, always served as
  downloads): photos are downscaled and stripped of their metadata (GPS
  position included) before upload; they are bounded in size, quota and
  retention period, and are part of the daily backup. Each computer model has
  its **procedure note** ("the BIOS opens with F2"), at the top of the
  "History" tab of each of its computers, written by the technicians who
  see the whole fleet, its replaced text kept in the audit log.
- **Verified directory** — optionally, the server reads the directory itself
  over LDAP (read-only service account), or designated computers read the
  computer objects of their domain with their machine account; rooms follow
  that reading instead of the agents' declaration, a computer that declares
  something other than the directory is flagged, and the Wake-on-LAN relays
  that the server places on the target's site go first.
- **Fleet view** — antivirus actually active on each computer, including a
  third-party product, IP address and open user session: enough to know who is
  protected, where to reach a computer and which one is free for an
  intervention.
- **Computer usage** — how many hours each computer was on over a sliding
  window, seven days by default. The dashboard counts the **little-used**
  computers and those **always on**, the list can be filtered and sorted on
  these hours, and a computer's page shows a day-by-day histogram, in the
  reader's time zone. The window and the two thresholds are set in Settings.
  Nothing to deploy on the computers: the server infers power-on time from the
  agent's heartbeats. Two known limits: about one minute lost per boot, and a
  server outage of more than three minutes is counted for no computer.
- **Monitoring** — dashboard, search and filters, spotting of computers that
  have disappeared: with no contact for 30 days (configurable), a computer
  becomes "Inactive", filterable, counted on the dashboard and in the daily
  summary. The dashboard, the list and a computer's page refresh on their own,
  at the pace of the agents' reports.
- **E-mails, at everyone's own pace** — each account chooses what it receives:
  nothing, an immediate alert for each threat detected, a daily summary on the
  days when there is something to deal with, or a summary every morning —
  state of the fleet, stale antivirus, critical patches pending. "Nothing to
  report" is information too: it is the default setting. The summary ends with
  what is *yours*: the checks assigned to you, the maintenance you own. An
  assigned check is announced on the spot. Once a week, a review compares the
  fleet with the previous week and reminds each owner of their maintenance
  due. E-mails are sent as HTML with their text version. Each e-mail goes
  through a queue in the database and is retried in case of a sending
  incident: a message that was decided is never lost. Sending (Mailgun or any
  SMTP server) is configured from the Settings page, credentials encrypted in
  the database, with a test e-mail button.
- **Hardware and software inventory** — what each computer *is*:
  manufacturer, model, chassis, motherboard, BIOS, processor, memory modules
  and free slots, disks (type, health, encryption), volumes with their usage,
  network adapters, graphics cards, external screens. And what it *carries*: the installed
  software, read from the registry like "Apps & features" — never through
  `Win32_Product`, whose enumeration triggers an MSI check of every package on
  every computer. A fleet-wide catalogue answers "who still has Java 8" in one
  click. The computer list can be filtered by manufacturer, model, processor,
  computer type and amount of memory, and exported to **Excel** or CSV with
  the columns of your choice — a default set, and everything else on the page
  to add or remove, in the manner of an Odoo export. Collected once a day, and
  **sent only when something has changed**.
- **Software deployment** — install or uninstall software on a computer, a
  selection, a room or the whole fleet, with computer-by-computer tracking.
  Three methods, each closed until a GPO opens it on the computer: winget
  (optional list of allowed identifiers), package signed by the administrator
  outside the server, or executable from an approved publisher. The agent
  checks the hash of each file and the signature before running anything; see
  `deploy/packages/README.en.md`.
- **Frictionless deployment** — a single binary pushed by GPO, computer
  self-enrollment, end-to-end HTTPS.

## Architecture

```
   WINDOWS COMPUTERS                  SERVER (docker compose)
 ┌──────────────────┐                 ┌──────────────────────────────┐
 │  Tia'i agent     │      HTTPS      │  Caddy (TLS + proxy)         │
 │  (Go service)    │ ──────────────► │  FastAPI backend + worker    │
 │                  │ ◄────────────── │  PostgreSQL                  │
 └──────────────────┘    commands     │  Web console (Quasar / Vue)  │
           ▲                          └──────────────────────────────┘
           │ GPO deployment
```

The agent reports the state of the computer on each call; the **same response**
hands it the pending commands, which it runs before posting their result. No
argument crosses the network: the server only sends a command identifier, whose
execution is fixed in the agent binary.

## Tech stack

| Layer | Choice |
|---|---|
| **Agent** | Go — single static binary, Windows service, small footprint |
| **Backend** | FastAPI (async) + SQLAlchemy, versioned REST API |
| **Database** | PostgreSQL — including the e-mail queue (outbox) and the background tasks |
| **Console** | Quasar / Vue 3 |
| **Infra** | docker-compose + Caddy (reverse proxy and TLS termination) |

## Roadmap

| Module | Status |
|---|---|
| Microsoft Defender | 🟢 Delivered |
| Maintenance & diagnostics | 🟢 Delivered |
| Windows Update | 🟢 Delivered |
| Software deployment (winget, signed packages, approved publishers) | 🟢 Delivered — validation on a real computer in progress |
| Hardware / software inventory | 🟢 Delivered |
| Permission groups | 🟢 Delivered |
| Groups confined to locations, buildings or rooms | 🟢 Delivered |
| Buildings, rooms, classification from the directory | 🟢 Delivered |
| Intervention log | 🟢 Delivered |
| Requested checks | 🟢 Delivered |
| Maintenance (cycles, owners, sessions) | 🟢 Delivered |
| Alerts (closed rules, summary, e-mail, automatic check) | 🟢 Delivered |
| Assets (purchase, warranty, loans, import, QR labels, Windows 11) | 🟢 Delivered |
| Schedules (windows, wake and shutdown, staged deployment) | 🟢 Delivered |
| User reports (QR without an account, triage queue), check priorities | 🟢 Delivered |
| Computer compliance, third-party updates (winget) | 🟢 Delivered |
| Directory reading, by the server (LDAP) or by designated computers (verified rooms and relays) | 🟢 Delivered — to be validated on a real domain |
| Software licences (count, overuse, expiry dates) | 🟢 Delivered |
| Second factor, sign-in through the directory (OpenID Connect) | 🟢 Delivered |
| Webhooks (signed JSON, Teams, Mattermost), personal API tokens | 🟢 Delivered |
| Trends, indicators, recurring failures, Excel report | 🟢 Delivered |
| Two-person approval of bulk actions | 🟢 Delivered |
| Log attachments, procedures per model | 🟢 Delivered |
| GLPI connector | ⏸️ Postponed |

## Download

Each release publishes **four files, always named the same**, plus their
hashes. The version is in the release tag, in the binary
(`tiai-agent.exe version`) and in the *Agent version* field of the console.

| | x64 (nearly all computers) | ARM64 (Snapdragon, Surface Pro X…) |
|---|---|---|
| Agent `.exe` | [tiai-agent-windows-amd64.exe](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-amd64.exe) | [tiai-agent-windows-arm64.exe](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-arm64.exe) |
| `.msi` installer | [tiai-agent-windows-amd64.msi](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-amd64.msi) | [tiai-agent-windows-arm64.msi](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/tiai-agent-windows-arm64.msi) |

**Which file should you take?**

- **Deployment by GPO startup script** (recommended): the `.exe`, see
  [deploy/gpo/](deploy/gpo/README.en.md). The script copies it, registers it as
  a service and updates it at each restart. The script itself
  (`deploy/gpo/Install-TiaiAgent.ps1`) is not a release file: it is taken from
  the repository, at the release tag.
- **GPO *Software Installation*, or manual installation on a few
  computers**: the `.msi`, see [deploy/msi/](deploy/msi/README.en.md).
- **x64** unless it is an ARM computer (Snapdragon processor): if in doubt,
  `Settings → System → About → System type`.

Check the downloaded file's hash against
[SHA256SUMS.txt](https://github.com/Natimai-Solutions/natimai-tiai/releases/latest/download/SHA256SUMS.txt).
The links above always point to the latest version; each earlier version
remains downloadable under its tag on the
[Releases](https://github.com/Natimai-Solutions/natimai-tiai/releases) page.

## Quick start

The server is installed through [Docker](https://www.docker.com/), available on
Windows, macOS and Linux
([installation instructions](https://docs.docker.com/get-started/get-docker/)).
You do not need to know Docker: once installed, it downloads and starts
all the components — database, server, web console — in a single
command, with nothing else to install on the machine.

```bash
git clone https://github.com/Natimai-Solutions/natimai-tiai.git
cd natimai-tiai
git checkout v1.2.0         # the tag of the target release, the one in TIAI_VERSION
cd deploy
cp .env.example .env        # fill in the secrets and TIAI_VERSION, put the certificate in deploy/certs/
chmod 600 .env              # the server's secrets, readable by the owner only
mkdir -p backups && chmod 700 backups   # daily database dumps, unencrypted
docker compose up -d        # db + backend + worker + console + caddy
```

The server images are published on each release to ghcr.io
(`tiai-backend`, `tiai-frontend`), under the same version number as the agent;
`TIAI_VERSION` chooses which one runs. The `deploy/` folder is part of the
server — the Caddyfile and the backup script are read on the host, not in
the images — and is taken at the same version: an update changes both.
Updating and rolling back:
[DEPLOYMENT.en.md](DEPLOYMENT.en.md#updating-the-server).

A dev/test variant brings up the same stack without a certificate. The agent,
for its part, is deployed by GPO on the computers and enrols on its own at
first start.

The TLS modes, the server's environment variables and the agent settings are
detailed in [DEPLOYMENT.en.md](DEPLOYMENT.en.md).

**Prerequisites**: on the server side, [Docker](https://www.docker.com/) and a
certificate issued by a CA trusted by the computers; on the computer side,
Windows with Defender active and network access to the server.

## Security

- **End-to-end TLS** between the computers and the server.
- **Controlled self-enrollment**: a shared secret is only used to register,
  each computer then receives a token of its own, revocable, encrypted on the
  computer.
- **Authenticated console** (JWT), **permission groups** composed in the
  console — read-only, technicians, administrators, or any combination, risky
  commands (shutdown, restart, update installation) being a separate
  permission —, audit log and rate limiting. A group can be **confined to
  locations, buildings or rooms**: its members only see and control those
  computers, everywhere in the console and in the e-mails (an out-of-scope
  computer answers "not found").
- **Revocable sessions**: a sign-in is a session held by the server. The
  access token lives for a quarter of an hour, in the page's memory; the
  session token, in a cookie that the page cannot read, changes on every use,
  and reusing it closes the session. Sign-out, closing a session from
  "My account", password change or reset, deactivation: access is cut at the
  next request, not when a token expires.
- **No privilege escalation**: an account only grants the permissions it holds
  itself. Managing accounts lets no one make themselves an administrator, nor
  touch — modify, deactivate, reset — an account more powerful than
  themselves; only administrators have control over everything.
- **Sign-in without information leaks**: same response and same computation
  time for an unknown address, a deactivated account or a wrong password;
  e-mail addresses are case-insensitive.
- **Two-factor authentication** (TOTP) from "My account", with ten backup
  codes; can be enforced per group. It is only asked for after a correct
  password, and the password alone opens nothing; single-use codes, lockout
  after five wrong codes, secrets encrypted in the database.
- **Sign-in through the directory** (OpenID Connect, Entra ID first), disabled
  by default: directory groups give the console groups, a local account always
  remains for when the directory cannot be reached.
- **Personal API tokens** for scripts: the account's permissions and scope,
  read-only by default, with a bounded lifetime, revocable, never on the
  account itself. Signed **outgoing webhooks**, whose internal network
  addresses are refused: the server is not used as a bounce.
- **Closed command catalogue**: no script runner, no modification of the
  registry, files, firewall or accounts — a compromised server can only
  trigger the planned actions.
- **One command at a time per computer**: the same command is not queued again
  until the previous one has returned its verdict, and shutdown as well as
  restart — the only actions that can cost a user their work — are moreover
  rate-limited by the agent itself, on the computer, out of the server's reach.
- **Perishable commands**: an undelivered command expires after one
  hour — configurable delay — and is never handed to an agent again. A
  computer switched back on after three weeks does not replay what it had been
  asked in the meantime
  ([lifecycle](backend/README.en.md#command-lifecycle)).
- **Signed agent binary and installer** (Authenticode, timestamped) by the
  release pipeline, with the code signing certificate provided to the
  repository — the internal CA's one for a domain fleet
  ([DEPLOYMENT.en.md](DEPLOYMENT.en.md#signing-the-agent-authenticode)).
- **Bounded payloads**: each request is capped at 8 MB by the reverse proxy,
  and the server bounds each list and each string an agent reports — a faulty
  or hostile agent cannot fill the database.
- **Browsable audit log** in the console: accounts, permissions, rooms,
  computer merges, password resets — who, when, on what.

To report a vulnerability, contact
[Natimai Solutions](https://www.natimai.solutions/contact) rather than opening
a public issue.

## Documentation

- [DEPLOYMENT.en.md](DEPLOYMENT.en.md) — deployment, TLS, server and agent
  configuration.
- [deploy/packages/README.en.md](deploy/packages/README.en.md) — software
  deployment: enabling through GPO, creating and signing packages, tracking.
- Each component has its own README: [agent/](agent/README.en.md),
  [backend/](backend/README.en.md), [frontend/](frontend/README.en.md).
- The [dev/](dev/) folder (in French) gathers the project's design and
  tracking documents, for those who want the details of the technical
  choices — including
  [plan-salles-maintenance-interventions.md](dev/plan-salles-maintenance-interventions.md)
  for permission groups, rooms, checks, maintenance and the intervention log.
  The audit reports, the undelivered workstreams and the remaining to-do
  items are not there: they are kept in a private repository
  (`internal-docs`, folder `tiai/`), which these documents cite by its path.

## Licence

Distributed under the **Apache 2.0** licence. See [LICENSE](LICENSE) for the full text.

```
Copyright 2026 Natimai

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0
```
