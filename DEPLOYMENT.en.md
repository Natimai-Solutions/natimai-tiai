# Tia'i — Deployment & configuration

*Version française : [DEPLOYMENT.md](DEPLOYMENT.md)*

How to bring up the stack for the level of TLS you want, which environment
variables to set on the server and which settings to push to the agent.

The only prerequisite on the server: [Docker](https://www.docker.com/), available on
Windows, macOS and Linux
([installation instructions](https://docs.docker.com/get-started/get-docker/)).
No knowledge of Docker is needed to follow this guide: once
installed, it downloads and starts every component — database,
backend, console, reverse proxy — with the commands given as they are
below, with nothing else to install on the machine.

TLS is not a hard dependency for the agents: they authenticate with
HTTP headers, never with a `Secure` cookie or a redirect. You can therefore
start testing over plain HTTP and add the certificate later, without touching
the code. The console, on the other hand, keeps its session in a `Secure` cookie as soon as
`ENVIRONMENT` is not `local`: it is only ever served over HTTPS anyway,
by Caddy (see § "[Console sessions](#console-sessions)").

## Getting the deployment files

Every command in this guide starts from the repository's `deploy/` folder. It
**is part of the server**: besides the `docker-compose.yml`, it holds
files that the containers read directly on the host — the `Caddyfile`, the
backup script (`backup/backup.sh`), the PostgreSQL role script
(`db/app-role.sh`). They are taken at the **same version** as the images, under
the release tag:

```bash
git clone https://github.com/Natimai-Solutions/natimai-tiai.git
cd natimai-tiai
git checkout v1.3.0          # the release tag: the one for TIAI_VERSION=1.3.0
```

Without git, the release's "Source code" archive (the
[Releases](https://github.com/Natimai-Solutions/natimai-tiai/releases) page)
contains the same files. What belongs to the server alone — `deploy/.env`,
`deploy/certs/`, `deploy/backups/` — is neither in the repository nor in the archive:
changing version does not touch it. These files are updated **together with** the
images, at every version upgrade (§ "[Updating the
server](#updating-the-server)").

## The three modes

| Mode | TLS | For whom | Prerequisites |
|---|---|---|---|
| **A — No certificate** | None (plain HTTP, port 8800) | First network tests, agents, `curl` | None |
| **B — Self-signed** | `tls internal` (Caddy local CA) | Web console, validating the HTTPS chain | Host name resolution |
| **C — Internal CA** | AD CS certificate | Production / GPO pilot | Certificate + key in `deploy/certs/` |

Modes A and B are provided by the **same** override
[deploy/docker-compose.dev.yml](deploy/docker-compose.dev.yml): it exposes the
backend in cleartext *and* switches Caddy to self-signed. The two coexist — the
agents over HTTP on 8800, the console over HTTPS on 443.

---

## Mode A — no certificate (plain HTTP)

```bash
cd deploy
cp .env.example .env    # fill in the secrets; leave ENVIRONMENT=local
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
curl http://localhost:8800/health
```

The override publishes the backend over direct HTTP on `127.0.0.1:8800` (Caddy
bypassed), switches Caddy to `tls internal` and forces `ENVIRONMENT=local`,
which disables the startup guard that refuses `changeme` secrets.
To connect computers on the network to it, add `TIAI_DEV_BACKEND_BIND=0.0.0.0`
to `.env`: this port is in cleartext, and the `X-Forwarded-For` header is not
trusted there (only Caddy, or `TRUSTED_PROXIES`, is trustworthy for it).

On the computer, get `tiai-agent-windows-amd64.exe` from the repository's
*Releases* page (or build it: `go build -o tiai-agent.exe .` in
`agent/`), then point it directly at the HTTP port — **not** at Caddy:

```powershell
.\tiai-agent.exe init-config --api-url http://192.168.1.50:8800 --allow-insecure-http
.\tiai-agent.exe run
```

`--allow-insecure-http` is essential: without it, the agent refuses an
`http://` URL. The `run` command launched in the foreground then stops
immediately, saying why; installed as a service, the agent stays "Running"
but does not contact the server (see § "Windows agent
settings").

This port carries in cleartext everything the agents and the server exchange, **enrolment
secret included** (the agent sends it in a header with every enrolment): an
`ENROLLMENT_SECRET` that has been used in this mode must be considered disclosed and must
be **changed before production** (see § "Generating the secrets").

**Good to know**: the console is not exposed over HTTP (the `frontend` service is
only reachable through Caddy on 443) — for a console without TLS, use the
Quasar dev server. And `ENVIRONMENT=local` returns the internal details of
500 errors: this mode is for a test network only.

---

## Mode B — self-signed certificate (`tls internal`)

Same startup command as mode A: Caddy generates its local CA and issues the
server certificate on its own, there is no file to provide.

**Host name resolution is mandatory.** The Caddy site is bound to
`{$TIAI_SERVER_NAME}` (default `tiai.natimai.local`); hitting `https://<ip>` will not
match the site. Add the name to DNS or to the `hosts` file:

```
# Windows: C:\Windows\System32\drivers\etc\hosts
192.168.1.50   tiai.natimai.local
```

The browser will report an untrusted certificate: accept the warning
once, or import Caddy's local CA.

**The short name too.** Typing `tiai` in the address bar sends
`http://tiai/`, a host that is not the site: Caddy redirects everything that
arrives over HTTP under another name (short name, IP address) to
`https://<TIAI_SERVER_NAME>/`, same path. For `https://tiai` to answer
as well (saved link, HSTS), declare the alias in `TIAI_SERVER_ALIASES`:
Caddy serves it, and sends it on to the canonical name — the console keeps the
session in the browser's storage, which is specific to each origin, and two names
would make two sessions. The short name must resolve on the client side (DNS suffix
of the domain, or `hosts` file).

**Self-signed is not enough for the agent**, whose HTTP client offers no
option to ignore an untrusted certificate. Two choices: leave the agents
on HTTP on 8800 (mode A), or import the local root into the machine store:

```powershell
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .
certutil -addstore Root root.crt
```

The dev Caddyfile deliberately omits `Strict-Transport-Security`: adding it
would pin "HTTPS required" in the browser and make mode A
unreachable on that host name. The other security headers are identical to
production, so the CSP can be validated from dev onward.

---

## Mode C — internal CA certificate (production)

```bash
cd deploy
cp .env.example .env         # ENVIRONMENT=production + real secrets
chmod 600 .env               # all the server's secrets: owner only
mkdir -p backups && chmod 700 backups   # unencrypted dumps (§ "Backups")
# put deploy/certs/tiai.crt and deploy/certs/tiai.key in place
docker compose up -d
```

- The **certificate's CN/SAN must match `TIAI_SERVER_NAME`**, otherwise
  the agent refuses the connection. An alias from `TIAI_SERVER_ALIASES` reached over
  HTTPS (`https://tiai`) must also appear in the SANs — over HTTP, the
  redirect to the canonical name goes out in cleartext and needs no
  certificate.
- `deploy/certs/` is mounted read-only and ignored by git, like
  `deploy/.env`.
- `deploy/.env` (secrets) and `deploy/backups/` (database dumps, unencrypted)
  are for the owner only: `chmod 600 .env`, `chmod 700 backups`. The
  `db-backup` service also tightens the folder and its dumps at every startup,
  but only once it is running, and only if the file system lets it
  (§ "Backups and restore") — and nothing protects the `.env` in
  its place.
- Outside `ENVIRONMENT=local`, the backend **refuses to start** if `SECRET_KEY`,
  `ENROLLMENT_SECRET`, `POSTGRES_PASSWORD` or `FIRST_ADMIN_PASSWORD` is empty or
  still starts with `changeme`, or if `SECRET_KEY` is shorter than 32 characters,
  `ENROLLMENT_SECRET` shorter than 16 (`openssl rand -hex 32` produces one) or
  `FIRST_ADMIN_PASSWORD` shorter than `PASSWORD_MIN_LENGTH` (12 by default).
  A missing `ENVIRONMENT` means `production`: a `.env` that forgets it stays guarded.
- The domain's computers already trust the root CA: no certificate
  import is needed on the agent side.

Fallback without a certificate on this same stack: replace the `tls ...` line of the
[Caddyfile](deploy/Caddyfile) with `tls internal`.

---

## Docker host behind a proxy

The usual case in a school: the server only reaches the Internet through
a proxy. Docker is configured in `~/.docker/config.json` (that of
the user who runs `docker compose`):

```json
{
  "proxies": {
    "default": {
      "httpProxy": "http://proxy.lycee.local:3128",
      "httpsProxy": "http://proxy.lycee.local:3128"
    }
  }
}
```

This configuration serves the **build** (downloading dependencies), but
Compose also injects it, as `HTTP_PROXY`/`HTTPS_PROXY` and their lowercase forms,
into **every container** it starts. The stack is built so that this
has no effect on its internal traffic, and the file can stay in place
in production:

- **Caddy** reaches `backend` and `frontend` without a proxy (`network_proxy none` on
  each upstream of the Caddyfile). Without this, it used to send "`GET
  http://backend:8000/…`" to the school's proxy, which answered with its
  portal: the console looped through redirects (*too many
  redirects*), and the remedy was to remove `config.json` before starting the
  stack.
- The **health checks** probe `127.0.0.1` without a proxy, and every service
  receives `NO_PROXY=localhost,127.0.0.1,backend,frontend,db,caddy` (both
  cases — a variable set by Compose wins over `config.json` case by
  case).
- The **backend** and the **worker** keep `HTTPS_PROXY`: this is what lets
  Mailgun go out through the school's proxy without configuring anything
  else. `MAILGUN_PROXY_URL` remains the explicit setting if the build proxy
  is not the one for outbound traffic. SMTP does not go through an HTTP proxy.

A `noProxy` in `config.json` does not reach the stack's services, whose
`NO_PROXY` is set by the compose file.

---

## Generating the secrets

Six values of the `.env` must be generated randomly — recommended format
**32 bytes in hexadecimal**, which avoids any quoting and encoding problem:

| Variable | Use | Consequence of a weak value |
|---|---|---|
| `SECRET_KEY` | Signing of console JWTs; key from which the key that encrypts the e-mail credentials saved in the console is derived | Any JWT becomes forgeable → admin access |
| `ENROLLMENT_SECRET` | Agent enrolment header | Anyone can enrol a machine |
| `POSTGRES_PASSWORD` | PostgreSQL administration account (superuser) | Full access to the database server |
| `POSTGRES_APP_PASSWORD` | PostgreSQL application role, the backend's | Access to Tia'i's tables |
| `FIRST_ADMIN_PASSWORD` | First console account | Admin access to the console |
| `TOTP_ENCRYPTION_KEY` (recommended) | Key that encrypts the two-factor authentication secrets; if empty, it is derived from `SECRET_KEY` | A copy of the database plus the key make it possible to compute the codes |

```bash
# Linux / macOS / Git Bash
for v in SECRET_KEY ENROLLMENT_SECRET POSTGRES_PASSWORD POSTGRES_APP_PASSWORD FIRST_ADMIN_PASSWORD TOTP_ENCRYPTION_KEY; do
  echo "$v=$(openssl rand -hex 32)"
done
```

```powershell
# Windows — .NET cryptographic generator, not Get-Random
'SECRET_KEY','ENROLLMENT_SECRET','POSTGRES_PASSWORD','POSTGRES_APP_PASSWORD','FIRST_ADMIN_PASSWORD','TOTP_ENCRYPTION_KEY' | ForEach-Object {
    $b = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    "$_=" + [System.BitConverter]::ToString($b).Replace('-','').ToLower()
}
```

**Points to watch**

- `ENROLLMENT_SECRET` must be **identical on both sides**: the server's `.env`
  and the configuration of every agent. Rotating it does not break agents
  already enrolled — they only use their per-computer token from then on — which
  makes it a cheap rotation.
- The **per-computer tokens** renew themselves every
  `AGENT_TOKEN_ROTATE_DAYS` days (see "Agent token rotation"). Nothing
  to do on the server; a token stolen from a computer stops working at the
  next rotation at the latest, without revocation. Password reset tokens
  that expired or were used more than a day ago are purged every
  morning, with no setting.
- Changing `SECRET_KEY` invalidates the console access tokens in use (15 min
  lifetime); the console immediately gets new ones through its session, without
  signing in again. To log everyone out — leaked key, compromised
  computer —, also close the sessions: see § "[Console
  sessions](#console-sessions)".
- `FIRST_ADMIN_PASSWORD` must not exceed 72 bytes (bcrypt limit) and is
  only used at startup, to create the account if it does not exist.
- `POSTGRES_PASSWORD` is only applied at the **first** initialisation of the
  database volume. Changing it afterwards breaks the connection: change the
  password in the database, or start again from a fresh volume (`docker compose down -v`,
  **destructive**).
- After changing the `.env`, recreate the containers: `docker compose up -d`.

---

## Environment variables (server)

File `deploy/.env`, to be created from [deploy/.env.example](deploy/.env.example).
It is never committed.

### Infrastructure

| Variable | Default | Role |
|---|---|---|
| `TIAI_SERVER_NAME` | `tiai.natimai.local` | The server's name: Caddy site, CN/SAN of the certificate in mode C, and origin of `CONSOLE_BASE_URL` when it is not set |
| `TIAI_SERVER_ALIASES` | *(empty)* | Other names under which the console is typed (short name, IP), separated by spaces; each is redirected to `TIAI_SERVER_NAME`. Over HTTPS, the alias must be in the certificate's SANs |
| `TIAI_VERSION` | `latest` | Version of the `tiai-backend` and `tiai-frontend` images pulled from ghcr.io — to be pinned in production (see § "Updating the server") |
| `TIAI_DEV_BACKEND_PORT` | `8800` | Host port of the backend over direct HTTP (dev override only) |
| `TIAI_DEV_BACKEND_BIND` | `127.0.0.1` | Host address on which that port is published (dev override only). `0.0.0.0` opens it to the computers on the network, in cleartext (see § "Mode A") |
| `BACKUP_KEEP_DAYS` | `14` | Retention of the daily dumps in `deploy/backups/`, and of the attachment copies the volume no longer contains — except when the volume is empty while the database still references some, or cannot tell: nothing is purged then (see § "Backups and restore") |
| `BACKUP_ENCRYPT_RECIPIENT` | *(empty)* | `age` public key (`age1…`), or several separated by spaces: each daily dump is encrypted for them (`tiai-YYYYMMDD-HHMMSS.dump.age`). Empty: cleartext dumps. Never the private key (see § "[Encrypting the backups](#encrypting-the-backups)") |

### Backend

| Variable | Default | Role |
|---|---|---|
| `ENVIRONMENT` | `production` | `local` / `staging` / `production`. Outside `local`: anti-placeholder guard and minimum secret length + masking of 500 errors. If absent, it means `production`: a `.env` that forgets it stays guarded |
| `SECRET_KEY` | `changeme` | 32 characters minimum outside `local`. Signing of console JWTs, and derivation of the key that encrypts the e-mail credentials saved in the console. **Changing it means entering those credentials again** (see "E-mail alerts") |
| `TOTP_ENCRYPTION_KEY` | *(empty)* | Key that encrypts the two-factor authentication secrets (32 characters minimum advised). Empty: derived from `SECRET_KEY`, and **changing `SECRET_KEY` then makes every second factor unreadable** — each account can only get in with a recovery code, or after a reset by an administrator. Set it once and for all, and keep it |
| `SECOND_FACTOR_MAX_FAILED_ATTEMPTS` | `5` | Wrong codes in a row, across any attempts, before the account's second factor is locked: `LOGIN_LOCKOUT_MINUTES` minutes the first time, then twice as long with each new series of wrong codes, 24 hours at most. Only a correct code resets the account |
| `SECOND_FACTOR_CHALLENGE_MINUTES` | `5` | Time allowed to enter the code once the password has been accepted (1 to 30) |
| `OIDC_ENABLED` | `false` | Sign-in through the directory (OpenID Connect, Entra ID first) — see "Directory sign-in" |
| `OIDC_ISSUER` | *(empty)* | Issuer: `https://login.microsoftonline.com/<tenant ID>/v2.0` for Entra ID. One tenant, never `common` or `organizations` |
| `OIDC_CLIENT_ID` | *(empty)* | Application (client) ID of the registration |
| `OIDC_CLIENT_SECRET` | *(empty)* | Client secret of the registration. Never displayed by the console |
| `OIDC_LABEL` | `Microsoft` | Label of the "Sign in with …" button |
| `OIDC_REDIRECT_URI` | *(derived)* | Redirect URI; empty = `<console URL>/api/v1/auth/oidc/callback`, the value to declare with the provider |
| `OIDC_GROUPS_CLAIM` | `groups` | Token claim that carries the directory groups |
| `OIDC_PROXY_URL` | *(empty)* | HTTP proxy for calls to the provider only (discovery, keys, token), like `MAILGUN_PROXY_URL` |
| `OIDC_TIMEOUT_SECONDS` | `10` | Timeout of calls to the provider |
| `WEBHOOK_ALLOWED_HOSTS` | *(empty)* | Webhook hosts allowed although internal, separated by commas (`chat.lycee.local`): a Mattermost on the school's network. For them alone, `http://` is also accepted — see "Webhooks and API tokens" |
| `WEBHOOK_PROXY_URL` | *(empty)* | HTTP proxy for webhook deliveries only, like `MAILGUN_PROXY_URL` |
| `WEBHOOK_TIMEOUT_SECONDS` | `10` | Timeout of one delivery |
| `WEBHOOK_MAX_ATTEMPTS` | `30` | Attempts before giving up (1 min, doubled up to 1 h between two: about a day at 30, two hours at 8) |
| `WEBHOOK_DELIVERY_RETENTION_DAYS` | `30` | How long the delivery history is kept; deliveries still pending are never purged |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Lifetime of the console access token (1 to 1,440). Short on purpose: it is the one the page keeps in memory and sends with every call, and the console renews it on its own through its session. Former default: 480 — a value of `480` left in a `.env` is still accepted but no longer serves any purpose |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | A console session not used for this number of days is closed. **Sliding**: each renewal pushes the deadline back, an operator who opens the console every week does not sign in again |
| `SESSION_MAX_DAYS` | `30` | **Absolute** lifetime of a session, counted from sign-in, sliding included: beyond it, signing in again is mandatory. Bounds what a stolen session token is worth |
| `FIRST_ADMIN_EMAIL` / `FIRST_ADMIN_PASSWORD` | — | Admin account created at startup if it does not exist |
| `PASSWORD_MIN_LENGTH` | `12` | Minimum length required of every password |
| `PASSWORD_RESET_EXPIRE_MINUTES` | `60` | Validity of a "forgotten password" link, in minutes (5 to 10,080) |
| `PASSWORD_RESET_COOLDOWN_MINUTES` / `PASSWORD_RESET_MAX_LIVE_LINKS` | `5` / `3` | "Forgotten password", counted **per account and per requesting address**: no new e-mail within this delay (0 to 60 min) after the previous one requested from the same address, and at most this number of valid links at a time requested from it (1 to 10). A third party who exhausts their budget therefore leaves the account holder's intact, as the holder requests from their own computer. A request never cancels a link that is still valid; using a link cancels the others. The response (204) arrives after the same delay (half a second) whatever the outcome: neither its content nor its duration tells whether the account exists |
| `PASSWORD_RESET_ACCOUNT_MAX_LIVE_LINKS` | `10` | Cap on valid links at a time for one account, **across all addresses** (1 to 100, at least `PASSWORD_RESET_MAX_LIVE_LINKS`): against flooding a mailbox from many addresses. A request from one of the account's usual addresses (see `LOGIN_KNOWN_ADDRESS_DAYS`) is not subject to it; none is while the account is under the slow-attempts lock (see *Account lockout*), where this link is the holder's way out — only each address's budget counts then |
| `CONSOLE_BASE_URL` | `https://<TIAI_SERVER_NAME>` | Public URL of the console, in the links in e-mails (reset, computer page). Set it only if the console is reached under another URL (other port, proxy in front of Caddy). If neither it nor `TIAI_SERVER_NAME` is known, no reset e-mail is sent |
| `ENROLLMENT_SECRET` | `changeme-enrollment-secret` | Shared enrolment secret; only allows a computer to register — 16 characters minimum outside `local` |
| `ENROLLMENT_SECRET_PREVIOUS` | *(empty)* | Former secret, still accepted during a rotation (see "Enrolment: approval and secret rotation") |
| `ENROLLMENT_REENROLL_REQUIRES_APPROVAL` | `true` | An already enrolled computer that asks for a token again waits for an administrator's approval |
| `LOGIN_MAX_FAILED_ATTEMPTS` / `LOGIN_LOCKOUT_MINUTES` | `5` / `15` | Locking of an account after N failed sign-ins less than this duration apart, for this duration (see *Account lockout*). A successful sign-in or a password reset lifts it |
| `LOGIN_SIEGE_ADDRESSES` / `LOGIN_KNOWN_ADDRESS_DAYS` | `10` / `30` | During a lock, as soon as this number of distinct addresses (2 to 1,000) have failed on the account within `LOGIN_LOCKOUT_MINUTES` (under the slow-attempts lock: since the start of its window), only the addresses that have opened this account within this number of days (1 to 365) are still allowed (see *Account lockout*) |
| `LOGIN_SLOW_MAX_FAILED_ATTEMPTS` / `LOGIN_SLOW_WINDOW_HOURS` | `20` / `24` | Slow attempts: this number of failures (above `LOGIN_MAX_FAILED_ATTEMPTS`, up to 1,000), even spread out, within this number of hours (1 to 168, longer than `LOGIN_LOCKOUT_MINUTES`) from the first one locks the account for that same number of hours: this lock closes the account to the addresses that failed during that window, and a successful sign-in does not lift it (see *Account lockout*). **When not set**, they follow the fast lock they must exceed: 20 failures, or four times `LOGIN_MAX_FAILED_ATTEMPTS` if that is more; 24 hours, or twice `LOGIN_LOCKOUT_MINUTES` if that is more — a `.env` that only sets the fast lock therefore always starts. The backend only **refuses to start** on a value written here that contradicts the other, naming both |
| `RATE_LIMIT_ENABLED` | `true` | Per-address rate limiting (sign-in, "forgotten password", enrolment, test e-mail). At `false`, it is switched off, and with it the per-computer heartbeat cap and the limit on password changes — **not** account lockout, nor the five attempts at the current password per session (counted in the database), nor the software quotas. An emergency exit, not a setting: reserved for a deployment where all operators arrive from the same address (VPN, proxy) |
| `AGENT_HEARTBEAT_MAX_PER_MINUTE` | `12` | Heartbeats accepted per computer per minute (2 to 600); beyond that, 429. The agent sends one every `heartbeat_interval_seconds` (60 s by default), plus one at restart: raise this limit if the interval is lowered below 10 s |
| `SOFTWARE_NEW_ENTRIES_PER_DAY` | `2000` | New software a computer can add to the catalogue per 24 h (100 to 1,000,000); software already known does not count. A list cut short by this quota is flagged on the computer's page ("Partial list"), and the server asks the agent for the inventory again as soon as the budget allows (agents from v1.2.1; an older agent completes it at its next restart or the next change in its inventory). Below 2,000 (the most an inventory carries), a computer's first inventory on an empty catalogue is therefore partial at first |
| `SOFTWARE_NEW_ENTRIES_PER_DAY_FLEET` | `50000` | New software that **all computers together** can add to the catalogue per 24 h (1,000 to 10,000,000). Same rule: software already known does not count, and a list cut short is flagged then asked for again. Both budgets are counted in PostgreSQL: they apply to all the API processes together and a restart does not reset them; what a failed heartbeat had reserved is given back. The reservation goes through a separate connection (see `POSTGRES_POOL_SIZE`): if it does not succeed within a few seconds — connection refused (`max_connections` reached) or not answering, budget lock held by a frozen process — the heartbeat still answers, nothing is granted and the list is cut as if the budget were exhausted ("Partial list", then asked for again). The backend log says so with a `budgets unreachable` line (one at the start, then at most one every ten minutes while it lasts) |
| `AGENT_TOKEN_ROTATE_DAYS` | `30` | Age, in days (0 to 3650), beyond which a computer's token is renewed at its next heartbeat — only for an agent that can store the new one; an older agent keeps its own. `0` = never. See "Agent token rotation" below |
| `BACKEND_CORS_ORIGINS` | *(empty)* | Allowed origins, separated by commas. Unnecessary with the Compose stack (console and API under the same origin): only for the Quasar dev server |
| `TRUSTED_PROXIES` | *(empty)* | Networks (CIDR, separated by commas) whose `X-Forwarded-For` header is trusted, in addition to loopback and `TRUSTED_PROXY_HOSTS`. All the lines of the header are then read end to end, in order, and the address kept is the rightmost entry that is not itself a trusted proxy; each entry is read as an address (port and brackets removed), and an unreadable entry falls back to the connection's address. For any other peer, the header is ignored and the client's address — rate limiting, audit log — is that of the connection. Set it only if a proxy other than the stack's Caddy reaches the backend directly, and **list only the proxies there**: a wide range (the whole local network) lets a client located in it choose the address it appears under, or brings every client down to the proxy's address. The backend **refuses to start** on an entry wider than a `/24` (IPv4) or a `/64` (IPv6), naming it, unless `TRUSTED_PROXIES_ALLOW_WIDE=true` |
| `TRUSTED_PROXIES_ALLOW_WIDE` | `false` | `true` accepts in `TRUSTED_PROXIES` a network wider than a `/24` or a `/64`. Reserve it for a network that contains **only** proxies: any other client located in it would choose the address under which rate limiting, lockout and the audit log see it |
| `TRUSTED_PROXY_HOSTS` | `caddy` | Host names whose `X-Forwarded-For` header is trusted, separated by commas, resolved in the Compose network (at most once a minute). A name that does not resolve (outside Docker) grants nothing. The default designates the stack's Caddy service |
| `EXPOSE_OPENAPI` | `false` | Serves the OpenAPI schema (`/api/v1/openapi.json`) and its `/docs` and `/redoc` pages outside `ENVIRONMENT=local`, where they always are. Behind Caddy, only `/api/*` reaches the backend: only the JSON schema becomes reachable, the pages are only reachable on the dev override's direct port. The schema describes every route and every field: leave at `false` in production |
| `POSTGRES_SERVER` / `POSTGRES_PORT` | `db` / `5432` | Forced by the compose file |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `tiai` / — / `tiai` | Administration account (superuser): volume initialisation, backups |
| `POSTGRES_APP_USER` / `POSTGRES_APP_PASSWORD` | `tiai_app` / — | Application role of the backend and the worker, without superuser (see § "PostgreSQL application role"). The compose file passes them to the backend as `POSTGRES_USER` / `POSTGRES_PASSWORD` |
| `POSTGRES_POOL_SIZE` / `POSTGRES_MAX_OVERFLOW` / `POSTGRES_POOL_TIMEOUT` | `20` / `10` / `30` | Async pool, the same setting for the backend and the worker: each process keeps up to `POOL_SIZE` + `MAX_OVERFLOW` connections (30). The backend also opens some **outside the pool**, for the duration of a reservation, for each heartbeat in progress that adds software to the catalogue (`SOFTWARE_NEW_ENTRIES_PER_DAY*` budgets): at worst as many as its pool, i.e. 2 × (`POOL_SIZE` + `MAX_OVERFLOW`) = 60 connections per API process. PostgreSQL's `max_connections` (100 by default, 3 of them reserved for the superuser) must cover this total — 60 for the API + 30 for the worker = 90 with the default values — plus backups and administration sessions; with several API processes, or a larger pool, raise `max_connections` accordingly (or reduce the pool). A reservation that does not get its connection does not make the heartbeat fail: see `SOFTWARE_NEW_ENTRIES_PER_DAY_FLEET` |
| `SIGNATURE_MAX_AGE_DAYS` | `3` | "Signatures up to date" threshold, in days. **Initial value only**: can be changed in Settings, without a restart; a change is applied immediately to the whole fleet, computers that are off included |
| `INACTIVE_AFTER_DAYS` | `30` | "Inactive computer" threshold, in days without contact. **Initial value only**: can be changed in Settings, without a restart |
| `LOW_DISK_FREE_PERCENT` | `10` | "Disk almost full" threshold: percentage of free space on the system volume. **Initial value only**: can be changed in Settings, without a restart |
| `HARDWARE_AGING_YEARS` | `5` | Age of the computer (in-service date from its hardware record, failing that the purchase date, failing that an estimate: the earliest of the BIOS date, the Windows installation and the first contact), in years, from which it is counted as due for replacement. **Initial value only**: can be changed in Settings, without a restart |
| `OFFLINE_AFTER_SECONDS` | `180` | "Computer on" threshold: 3 × the agent's heartbeat interval, so that one missed heartbeat does not turn the fleet off. Raise it along with that interval on a slower fleet |
| `COMMAND_DEFAULT_TTL_MINUTES` | `60` | Lifetime of a queued command. Past this delay, a command **still pending** is stale and is no longer delivered to an agent — a computer switched back on three weeks later does not replay what had been asked of it. Lengthen it on a fleet whose computers are only switched on intermittently. **Initial value only**: can be changed in Settings, without a restart |
| `COMMAND_RETENTION_DAYS` | `365` | Retention of the command history, in days (0 to 3650). Every morning, the worker deletes the **finished** commands (succeeded, failed, stale) and the delivered commands left unanswered whose last event is older. Never a pending or running command. `0` = keep indefinitely |
| `COMMAND_UNANSWERED_HOURS` | `24` | A command delivered to the computer, or reported as running, with no verdict beyond this delay (in hours, 1 to 720) is closed as a **"no response from the computer" failure** by the worker: agent stopped or updated, computer switched off during execution, agent too old. The server never delivers a command twice; a verdict that arrives later replaces this one |
| `AUDIT_RETENTION_DAYS` | `730` | Retention of the audit log, in days (0 to 3650), purged every morning by the worker. `0` = keep indefinitely, if the school's policy requires it |
| `MAINTENANCE_DEFAULT_CYCLE_DAYS` | `90` | Default maintenance cycle of the fleet, in days, **initial value only**: the console's Settings page can write another one, which then takes precedence. A room or a computer can override the cycle (0 = excluded from maintenance) and the owner; the most specific wins |
| `MAINTENANCE_DUE_SOON_DAYS` | `14` | "Due soon" window: a computer is flagged this number of days before its date — at most half its cycle, so that a short cycle stays "up to date" after a visit. Same rule: initial value, can be changed in Settings |
| `USAGE_WINDOW_DAYS` | `7` | Sliding window, in days (1 to 90), over which the computers' hours switched on are counted. **Initial value only**, can be changed in Settings |
| `USAGE_LOW_HOURS` | `10` | Below this number of hours over the window, a computer is "rarely used". A computer enrolled during the window never is. Initial value, can be changed in Settings |
| `USAGE_HIGH_HOURS` | `30` | Above it, a computer is "always on". Initial value, can be changed in Settings |
| `USAGE_RETENTION_DAYS` | `400` | Retention of the hourly usage counters, purged every day by the worker. About 7,200 rows per day for 300 computers |
| `TREND_RETENTION_DAYS` | `760` | Retention of the daily snapshots of the dashboard (Trends page), in days (400 to 3650), purged every morning by the worker. 25 months by default: twelve months displayed and the twelve before for comparison. One row per day and per cell (agent site, room), a few hundred per day |
| `ALERT_REBOOT_PENDING_DAYS` | `7` | "Restart pending" alert: a restart requested by Windows Update and still not done after this number of days (1 to 365). **Initial value only**, can be changed in Settings, like the list of active rules, the forbidden software and the rules that open a check |
| `ALERT_UNENCRYPTED_SCOPE` | `laptops` | "System volume not encrypted" alert: `laptops` only looks at laptops and tablets, `all` at every computer. Initial value, can be changed in Settings |
| `ALERT_WARRANTY_DAYS` | `30` | "Warranty ending soon" alert: this number of days before the end of warranty entered on a computer's asset record (1 to 365). Initial value, can be changed in Settings |
| `ALERT_RETENTION_DAYS` | `400` | Retention of **resolved** alerts, purged every morning by the worker. An open alert is never purged |
| `COMPLIANCE_PATCH_GRACE_DAYS` | `14` | Computer compliance: a **critical or important** Windows update pending for more than this number of days (0 to 365) fails the "patches" check. Prevents a Patch Tuesday from turning the whole fleet red. **Initial value only**, can be changed in Settings, like the list of accepted local administrators |
| `LICENSE_EXPIRY_DAYS` | `60` | Software licences: a licence is flagged "Ending soon" this number of days (1 to 365) before its expiry, on the Software page, on the dashboard and in the daily summary. **Initial value only**, can be changed in Settings |
| `CONSOLE_TIMEZONE` | `Pacific/Tahiti` | Time zone (IANA name) in which the console **schedules**: "Wednesday at 6 pm" is 6 pm in this time zone, not UTC. Blackout windows are read in it too. **Initial value only**: can be changed in Settings, without a restart |
| `SCHEDULE_COMMAND_TTL_MINUTES` | `180` | Default waiting time of a command created by a schedule (10 to 1,440 min): a computer that has been woken takes a few minutes to contact the server. Adjustable per schedule |
| `REPORTS_ENABLED` | `false` | The QR code on a computer's label opens, for whoever scans it **without an account**, a report form (category, text, optional contact). Disabled by default: it is the first unauthenticated entry point that is not the agent; rate-limited per address and per label, it returns nothing about the computer. Only reachable from the school's network if the console is. The contact left is personal data, to be entered in the record of processing activities. The limits are counted **per address** (10 submissions and 60 form reads per hour): if the console is behind a proxy, it must be listed in `TRUSTED_PROXIES` / `TRUSTED_PROXY_HOSTS`, otherwise the whole school shares a single address and a single quota; the sender's address is kept in the audit log (`AUDIT_RETENTION_DAYS`), to be entered in the record too. **Initial value only**: can be changed in Settings |
| `REPORT_RETENTION_DAYS` | `90` | Retention of a handled report — and of the contact it carries — before its morning purge. A report waiting to be triaged is never purged |
| `SCHEDULE_RUN_RETENTION_DAYS` | `180` | Retention of the history of schedule runs, purged every morning. The commands created stay in the computers' history |
| `APPROVAL_ENABLED` | `false` | Two-person approval of bulk actions (C10): beyond `APPROVAL_THRESHOLD` computers, a risky command (or a risky schedule) is not queued but waits for a second account's agreement — see "Two-person approval". **Initial value only**: can be changed in Settings, where it does not turn on with fewer than two accounts able to approve |
| `APPROVAL_THRESHOLD` | `40` | Number of computers (2 to 10,000) beyond which approval applies, counted per submission on the computers actually targeted. **Initial value only** |
| `APPROVAL_TTL_HOURS` | `24` | Duration (1 to 168 h) during which a request waits for its decision before expiring. **Initial value only** |
| `APPROVAL_RETENTION_DAYS` | `180` | Retention of a closed approval request, purged every morning; the audit log keeps a trace of it beyond that |
| `DIRECTORY_VERIFY` | `off` | `relay`: designated computers read their domain's directory with their machine account, and the server sorts the rooms and checks the agents' declarations against that reading (see "Reading the directory instead of trusting the agents"). `ldap`: the server reads a domain's directory itself with a read-only service account (`LDAP_*` variables below). `off`: the agents' declarations are trusted |
| `DIRECTORY_SYNC_MINUTES` | `60` | Interval between two readings requested from each reader (5 to 1,440) |
| `DIRECTORY_STALE_HOURS` | `72` | Beyond this, a domain not read again no longer verifies anything: its computers become "stale" |
| `DIRECTORY_CONFIRM_MOVES` | `20` | A reading that would move more computers than this threshold waits for an administrator's confirmation (Settings → Directory) |
| `DIRECTORY_SITE_WINDOW_MINUTES` | `30` | `relay` mode: duration during which the address a reader was seen from designates its site, for verified Wake-on-LAN relays |
| `LDAP_URL` | *(empty)* | `ldap` mode: controllers **of a single domain**, separated by commas, tried in order. `ldaps://` (636) or `ldap://` with StartTLS required |
| `LDAP_BIND_DN`, `LDAP_BIND_PASSWORD` | *(empty)* | `ldap` mode: read-only service account (simple bind). The password is never returned by the API nor written to the logs |
| `LDAP_BASE_DN` | *(empty)* | `ldap` mode: root of the computer objects read, for example `OU=Postes,DC=lycee,DC=local` |
| `LDAP_CA_FILE` | *(empty)* | `ldap` mode: CA (PEM) that signed the controllers' certificate, mounted in the container. Empty: system CA |
| `LDAP_ALLOW_PLAINTEXT` | `false` | `ldap` mode: allows `ldap://` **without** StartTLS. Not recommended: the account's password travels in cleartext |
| `LDAP_TIMEOUT_SECONDS` | `15` | `ldap` mode: timeout per operation (connection, bind, search page) |
| `WOL_RELAY_UNVERIFIED_GRACE_SECONDS` | `180` | Wake-on-LAN relays, with directory reading: delay for a relay that the server cannot place on the target's site, when it can place others |
| `WOL_RELAY_VERIFIED_ONLY` | `false` | `true`: a relay that the server cannot place on the target's site does not relay at all |
| `ROOM_SOURCE` | `manual` | How computers are sorted into rooms. `manual`: from the console, by hand. `ad_ou`: by the **organizational unit** that contains the computer object — the agent reads its own DN in the registry, without querying the directory — one room per OU, named after it. `ad_location`: by the **Location** attribute of the computer object (Location tab in ADUC), which the agent reads via ADSI. In both directory modes, manual assignment is locked; the rooms created keep their name, building and notes editable. After a change to this setting, "Re-sync from the directory" on the Rooms page re-sorts the whole fleet at once |
| `AGENT_EXPECTED_VERSION` | *(empty)* | Reference agent version for the "agent outdated" filter, the dashboard card and the alert on the computer page. Empty: the reference is the **highest version reported by the fleet** — correct the day after a deployment, without calling GitHub. Set it when deploying to a pilot group first, so as not to see the rest of the fleet flagged as behind. **Initial value only**: can be changed in Settings, without a restart |

### Console sessions

A sign-in to the console opens a **server-side session** (table
`auth_sessions`), seen through two tokens:

- an **access token** (JWT, `ACCESS_TOKEN_EXPIRE_MINUTES`, 15 min), which the page
  keeps in memory — never in the browser's storage — and sends with every
  call. The server checks on every request that its session is still open:
  a logout or a revocation takes effect **on the next request**;
- a **session token**, in an `HttpOnly; SameSite=Strict;
  Path=/api/v1/auth` cookie, and `Secure` outside `ENVIRONMENT=local`. No script on the
  page can read it; it only serves to obtain a new access token, and
  **changes with every use**. A session token that has already been exchanged showing up again
  means a copy is circulating: the session is closed for everyone and
  the event logged (`app.security`, "presumed theft").

The following close all of an account's sessions: changing its password, resetting it
(by link or by an administrator), disabling it, deleting it.
Everyone sees and closes their own sessions from "My account" —
closure recorded in the audit log (`auth.session_revoked`).

**When upgrading to this version**, tokens issued previously do not carry
a session and are refused: each operator signs in again once. The same
migration (`0024`) makes e-mail addresses **case-insensitive** — they
are converted to lowercase — and **stops without changing anything** if two
accounts differ only by the case of their address, naming them: rename
or delete one of the two (Users page of the previous version, or in the
database), then run it again.

**Account lockout.** After `LOGIN_MAX_FAILED_ATTEMPTS` failures (5),
each less than `LOGIN_LOCKOUT_MINUTES` minutes (15) after the previous one, an account
is **locked** for `LOGIN_LOCKOUT_MINUTES` minutes. An older failure no longer
counts: a few typos spread over the week do not lock
the account. The lock only closes the account to the **addresses that failed on it**
during that time: the right password entered from another computer opens the
session and lifts the lock, so that failing on purpose does not block an
administrator. During a lock, the console returns the same 401 as for a
wrong password: the response does not reveal which accounts exist.

If the attempts come from many addresses — as soon as
`LOGIN_SIEGE_ADDRESSES` distinct addresses (10) have failed on the account within
`LOGIN_LOCKOUT_MINUTES` — the lock extends to every address except the account's
**usual addresses**: those that have opened it within the last
`LOGIN_KNOWN_ADDRESS_DAYS` days (30). Spreading the attempts over a whole network
therefore gains nothing. An address becomes usual through a successful
sign-in, remains so as long as a session is used from it, and also becomes so when
a "forgotten password" link is used from it. A password change
erases the usual addresses of the old password, except the one from which the new one
was just chosen.

**Slow attempts.** Failures more than `LOGIN_LOCKOUT_MINUTES` apart do not
add up toward the lock above. A second counter picks them up:
`LOGIN_SLOW_MAX_FAILED_ATTEMPTS` failures (20), even spread out, within
`LOGIN_SLOW_WINDOW_HOURS` hours (24) from the first one set a second
lock, for `LOGIN_SLOW_WINDOW_HOURS` hours. It follows the first lock's rule, over
its own window: it closes the account to the **addresses that failed on it
since the start of that window**, until its end and whatever time
they leave between two attempts — not to addresses the account has never
seen. The right password entered from an address that has not failed opens the
session, usual or not: new account, new computer, password just
reset by an administrator. A single outside address therefore keeps
no one out. An address that fails during the lock joins those it
excludes; and as soon as `LOGIN_SIEGE_ADDRESSES` distinct addresses (10) have failed
since the start of the window, it extends as above to every address
except the **usual addresses**.

A successful sign-in lifts the ordinary lock, **not this one**, and does not reset
its counter: otherwise the holder who signs in every morning
would hand a fresh budget every day to whoever is guessing slowly. The window lasts at
least as long as the lock it set; the first failure after the end of the
lock opens a new one, with a new budget. Only a **new
password** — "Forgotten password" link, reset by an administrator,
change by the holder — erases the counter, the window and the lock. This
lock appears in the audit log (`user.locked`, with `via: slow_attempts`), once
per window, and the Users page shows the account as "Locked"
until it ends.

Failed addresses and usual addresses are **in the database**
(`user_login_addresses`, purged every morning of whatever no lock can read
any longer): an API restart does not lift a lock and does not forget the usual
computers.

Three limits to be aware of:

- The holder who shows up from a **never-seen** address, while
  attempts are arriving from `LOGIN_SIEGE_ADDRESSES` addresses or more, is refused
  like the others — for `LOGIN_LOCKOUT_MINUTES` under the ordinary lock,
  until the end of the lock (`LOGIN_SLOW_WINDOW_HOURS` hours) under the
  slow-attempts lock, which ten addresses are therefore enough to extend this way. Their way out:
  "Forgotten password" from that computer — the link used makes the address
  usual — or a reset by an administrator followed by a
  quick sign-in (it erases the usual addresses: the holder's
  computer becomes a never-seen address again). Under the slow-attempts lock,
  the account's link cap (`PASSWORD_RESET_ACCOUNT_MAX_LIVE_LINKS`) does not
  apply: a third party who keeps it full does not close this way out, at the
  cost of more possible e-mails in the holder's mailbox (at most
  `PASSWORD_RESET_MAX_LIVE_LINKS` per requesting address). A session already
  open is not affected.
- During a lock, **an address that fails is excluded like the others**,
  the holder's included. Under the slow-attempts lock, a
  typo excludes a usual computer for `LOGIN_LOCKOUT_MINUTES` and a
  non-usual address until the end of the lock; likewise a non-usual address
  that had failed earlier in the window with no successful sign-in since (a
  successful sign-in erases the address's failure). The response remains the 401 of a
  wrong password. Way out: "Forgotten password" from that computer, or an
  administrator. In return, attempts made from one of the account's usual
  addresses are only slowed down by this lock to one attempt per
  `LOGIN_LOCKOUT_MINUTES`.
- Operators who all go out through the **same address** (NAT, VPN, proxy
  missing from `TRUSTED_PROXIES`) share the lock of the faulty address; and
  behind an undeclared proxy, every request seems to come from it.
  Declare the proxy (`TRUSTED_PROXIES`, `TRUSTED_PROXY_HOSTS`) before anything else.

The Users page shows "Locked"; a password reset
by an administrator lifts both locks. Lockout and
reset appear in the audit log, each entry with the source address
of the request.

**Two-factor authentication** (C7). Everyone turns it on from "My account": a
QR code to scan with an authenticator app (Microsoft
Authenticator, Google Authenticator, FreeOTP, Aegis…), a first code to
confirm, then **ten recovery codes** shown only once, to be printed.
A group can **require** it ("Two-step verification required" checkbox on
the Groups page): a member who does not have it yet only gets an
enrolment session, which only gives access to "My account" until they have
turned it on.

- The sign-in response only says a code is expected **after** a correct
  password; the password alone does not reset the failure counter and
  does not make the address "usual".
- A code can only be used once; the server's clock must be accurate to within 30
  seconds (NTP on the Docker host).
- `SECOND_FACTOR_MAX_FAILED_ATTEMPTS` wrong codes in a row lock the
  account's second factor for `LOGIN_LOCKOUT_MINUTES` minutes; each new
  series of wrong codes doubles the duration, up to 24 hours, and only a correct code
  resets the counter (audit log: `user.second_factor_locked`).
  An administrator lifts the lock by resetting two-factor authentication.
- **Lost phone**: a recovery code; otherwise an administrator uses
  "Reset two-step verification" on the account (Users page) —
  its sessions are closed, and the holder sets up a new one at their next sign-in.
- **Don't lock yourself out**: keep an emergency administrator account whose
  recovery codes are printed and stored away, or which is in no group
  requiring two-factor authentication.
- The secrets are encrypted in the database under `TOTP_ENCRYPTION_KEY` (failing that, a
  key derived from `SECRET_KEY`); the recovery codes are only stored hashed.
  Setting `TOTP_ENCRYPTION_KEY` on an installation where accounts already have
  a second factor does not erase them: each secret is read under the old
  key and re-encrypted under the new one **at its next use**. As long as an
  account has not signed in again, its secret still depends on `SECRET_KEY`:
  only change `SECRET_KEY` once everyone has done so, or reset the
  two-factor authentication of the latecomers.

**Directory sign-in** (C7, OpenID Connect; disabled by default). A
"Sign in with Microsoft" button is added to the sign-in page; the
password always remains possible.

1. **App registration** in Entra ID (Microsoft Entra, "App
   registrations", "New registration"): accounts in this directory only;
   redirect URI of type **Web** equal to `OIDC_REDIRECT_URI`, i.e.
   `https://<server>/api/v1/auth/oidc/callback`.
2. **Certificates & secrets**: a client secret → `OIDC_CLIENT_SECRET` (note
   its expiry date: an expired secret cuts off directory sign-in, not
   password sign-in).
3. **Token configuration**: "Add groups claim",
   *Groups assigned to the application*, emitted as **Group ID**. Assign to
   the application ("Enterprise applications", "Users and groups")
   the groups that should get in. Without this restriction, an account that is a member of
   more than 200 groups receives a token without the list, and its sign-in is
   refused (`auth.oidc.too_many_groups`).
4. `.env`: `OIDC_ENABLED=true`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`,
   `OIDC_CLIENT_SECRET`, then restart the backend.
5. **Groups page**: in each Tia'i group, "Directory groups"
   receives the object ID of the corresponding Entra groups.

At the first sign-in, an account is created if the token carries at least one
linked group; otherwise the sign-in is refused. Then, at every sign-in, the
linked groups are recomputed from the directory; those given by hand in
the console remain. A directory account has no password in the
console nor the console's two-factor authentication: that is set up in Entra
(Conditional Access). An **existing local account** with the same address is never
linked automatically: its holder links it from "My account", signed in with
their password; they then keep their password and their groups.

**Network**: the server must reach `login.microsoftonline.com` over HTTPS
(directly or through `OIDC_PROXY_URL`). **Fallback**: the console refuses to
disable, to strip of "Accounts and groups: manage" or to delete the last **local**
account that manages accounts; an unreachable directory therefore never locks the
console.

**Webhooks and API tokens** (C8).

*Webhooks* — Settings, "Webhooks" card ("Webhooks: view"
and "Webhooks: manage" permissions, administrators by default, with "Settings:
view" to reach the page, and an account not confined to some places: the
events concern the whole fleet). A webhook sends the chosen events to an address:
threat detected (recent: the Defender history
reported by a first inventory is not one, as for e-mail),
alert opened or resolved, check requested or closed, command failed
(computer's verdict, or command left unanswered; not the commands the
server closes itself after an operator action: merging computers, package
deleted, withdrawn or modified after queuing, directory reading that
the computer is no longer allowed to do; nor a wake refused on the spot, which the console
shows to whoever requested it). An evaluation of the
alerts, a check request for several computers or the
checks opened by the alerts make **one** delivery, which lists them;
each check carries its `check_id` there, which `check.closed` repeats. Three formats: **signed JSON** (for a script or a
ticketing tool), **Microsoft Teams** and **Mattermost** ("Incoming
Webhooks"; Slack understands the same format). These last two receive a
`{"text": "…"}` body written in the webhook's language: this is what the
"Incoming Webhook" connector of a Teams channel expects; a Power Automate flow
("Workflows") that replaces it must read this `text` field. Deliveries go through a queue in the
database, sent by the worker: a destination that is down is retried for
about a day (`WEBHOOK_MAX_ATTEMPTS`), then the delivery is abandoned and
noted in the webhook's history; a recipient that is down does not delay the
others. A delivery lasts at most `WEBHOOK_TIMEOUT_SECONDS` in total, and the response
is not read: only its status code counts. Disabling a webhook abandons its pending
deliveries. The "Send a test" button immediately sends a `test` event.

Each delivery carries `X-Tiai-Event`, `X-Tiai-Delivery` (identifier, to be used
to ignore a duplicate) and `X-Tiai-Signature: t=<timestamp>,v1=<signature>`,
where the signature is the HMAC-SHA256, in hexadecimal, of `<timestamp>.<body>` with the webhook's secret (shown at creation and renewal
only). The recipient recomputes the signature and refuses a timestamp
that is too old (five minutes, for example):

```python
import hashlib, hmac, time

def verify(secret: str, header: str, body: bytes) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    expected = hmac.new(secret.encode(), parts["t"].encode() + b"." + body,
                       hashlib.sha256).hexdigest()
    return (hmac.compare_digest(expected, parts["v1"])
            and abs(time.time() - int(parts["t"])) < 300)
```

**Refused destinations**: a webhook makes the server send requests
to the address it is given. Only `https://` is accepted, with no credentials
in the address; an address that resolves to the internal network (private,
loopback, link-local — including the clouds' metadata service —, shared
(CGNAT), site-local, multicast or reserved, including written in IPv6:
NAT64, 6to4, Teredo) is refused, at registration **and** at every delivery. The
connection goes to the verified address, and not to a new resolution of the name: a
DNS server that would answer differently the second time (*DNS rebinding*) gains
nothing; the name stays in the `Host` header and the TLS handshake, and the
certificate is verified for it. The name is read the way the HTTP client sends it
(IDNA 2008: `straße` is `xn--strae-oqa`). No redirect is followed.
Through a proxy — `WEBHOOK_PROXY_URL`, or failing that the environment's
(`HTTPS_PROXY`, passed on by Docker, `NO_PROXY` respected) —, it is the proxy that
resolves the name and connects: the check applies to the server's resolution,
and the proxy must itself refuse the internal network. The audit log only keeps a webhook's host, not its
path, which is the secret of Teams or Mattermost incoming webhooks. A tool on the school's network (an internal
Mattermost) is declared in `WEBHOOK_ALLOWED_HOSTS`; `http://` is then allowed
for it. The server must be able to reach the destination over HTTPS (directly
or through `WEBHOOK_PROXY_URL`).

**Two-person approval** (C10). Disabled by default (`APPROVAL_ENABLED`,
then Settings). When on, a **risky** command (restart, shutdown,
Windows updates, repairs, installing or uninstalling a package)
sent to **more than** `APPROVAL_THRESHOLD` computers — counted within the
author's scope, revoked tokens excluded — is not queued: it becomes a
**request** that **another account**, holding the same permissions ("Commands:
run" and "Risky commands: run", plus "Schedules:
manage" for a schedule) and seeing **all** the targeted computers, approves
or refuses from the "Approvals" page. Approval runs the list frozen
at request time (minus the computers deleted or removed from the author's scope
since), on behalf of the author, after re-checking everything: the author's account and
permissions, the package (a package modified since makes the request fail), blackout
windows at the time of approval. A request expires after
`APPROVAL_TTL_HOURS`; its author can cancel it; an author has at most twenty
pending requests. A risky schedule beyond the threshold is
approved **once**, when written, for its author and its number of computers:
a modification, a re-activation by another account or a target that has become
wider asks for approval again (the schedule is suspended at the
start of a run that would exceed what was approved). A target that
has grown between the request and the approval makes the approval fail ("The
schedule targets more computers than the request did") and suspends the
schedule: the approver never approves more computers than the ones the
request showed them. The accounts
able to approve receive an e-mail (unless their preference is "nothing"); a
webhook can subscribe to `approval.requested`.

When turned on from Settings, approval **does not turn on** with fewer than two
accounts able to approve: in a school with a single administrator,
it would block everything. `APPROVAL_ENABLED=true` set in the environment is,
on the other hand, applied as is, without this check: with a single account able
to approve, every risky action beyond the threshold is then refused
("no possible approver") until approval is turned off
in Settings. This number, shown in Settings, **does not take places into account**:
an approver confined to some sites must cover **all** the computers of a
request, and two accounts confined to two different sites do not approve
each other. A request that nobody else could approve is
refused at creation ("no possible approver") rather than waiting for
its expiry; removing a permission or disabling an account is never blocked
because of it. Approving or refusing requires a console session: an API
token is refused. What approval does not protect against: the threshold applies
**per submission** — an action split into batches of `APPROVAL_THRESHOLD` computers or
fewer (console, script, several schedules) is not stopped, each
batch leaving its `command.bulk` line in the log; one person holding
two accounts (local emergency and directory) can approve themselves; an
account that holds "Settings: manage" can turn approval off and then
act alone (`settings.update` in the log).

In the console: "Two-person approval" card in Settings (switch,
threshold, validity, number of accounts able to approve; the switch stays
grayed out below two); "Approvals" page in the menu, after "Schedules",
for the accounts that hold "Risky commands: run", as long as
approval is on or requests remain — "To approve" tabs
(orange badge in the menu) and "My requests" (status, reason for a refusal,
cause of a failure, cancellation). The approver sees the request's computers
that they cover and, during a blackout window, the same confirmation as
the author. A bulk submission or a deployment put on hold says so ("Approval
request sent for N computers…", with "View"); a pending schedule
appears as "To approve" on the Schedules page.

*API tokens* — "My account", "API tokens" card ("API tokens:
Create tokens" permission, administrators by default). Creating a token requires the account's
password, and a code if it has two-factor authentication; a
directory account must have signed in less than ten minutes ago. A stolen session
therefore cannot give itself access that survives the account being taken back. A
`tiai_pat_…` token lets a script call the API, in the
`Authorization: Bearer <token>` header:

```bash
curl -H "Authorization: Bearer tiai_pat_…" https://<server>/api/v1/machines
```

It acts with the permissions and scope of its account **at the time of the call**;
**read-only** unless writing was ticked at its creation; it expires
(1 to 365 days, 90 by default); it never reaches the account itself (password,
sessions, second factor, tokens, directory — only `GET /auth/me` answers,
so that a script knows on whose behalf it is acting), neither from "My account" nor
from the accounts page (`/users/<own id>`: address, password,
groups, disabling). An account one of whose groups requires two-factor
authentication and which has not turned it on has no token access until
it has done so. It is shown only once;
only its hash is kept. Creation and revocation are in the audit log; the
card shows the last use. All of an account's tokens are revoked
when an administrator disables it, resets its password or its
second factor.

With two-person approval on, `POST /api/v1/commands` can answer
**202**: nothing has been sent, a request is waiting for a second account. The body
then carries `approval_id` (the request), `approval_expires_at` and
`pending_approval` (the computers on hold); `count` is 0 there and does **not**
mean "nothing to do". A script reads `approval_id` (and the HTTP status), not
`count`. Sending the same request again while it is waiting returns the same request.

**API errors.** Every error answers `{"error": {"code", "message",
"details"}}`. The **`code`** (`package.invalid`, `auth.permission.denied`…) and
the **`details`** are the contract: a script decides on them, and on the HTTP
status. The **`message`** is a technical text in English, for logs and
debugging, which may change from one version to the next: never
compare it. Where the error has a specific cause, `details.cause` gives it as
`{"code", "params"}`; `details.reason`, when present, keeps the
French sentence of previous versions and will be removed in an announced version.

To **log everyone out** at once (`SECRET_KEY` key disclosed, compromised
computer), change `SECRET_KEY` then close all sessions — without
`TOTP_ENCRYPTION_KEY`, this also in practice erases every second factor
(see above), and the webhooks' secrets become unreadable: their
deliveries fail ("signing secret unreadable") until "New secret" on
each one, to be passed on to the recipient. API tokens do not depend on
`SECRET_KEY`: revoke them, if needed, from each person's "My account" or
by disabling the account:

```bash
cd deploy
docker compose exec db-backup sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" psql -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
   -c "UPDATE auth_sessions SET revoked_at = now() WHERE revoked_at IS NULL"'
```

### Waking computers (Wake-on-LAN)

See the "[Waking computers](#waking-computers-wake-on-lan-1)" section further
down for what must hold true of the computer, the network and the Docker host —
the variables below only describe where the packet goes.

| Variable | Default | Purpose |
|---|---|---|
| `WOL_SUBNET_PREFIXLEN` | `24` | **Fallback only.** The netmask normally comes from the computer itself: its agent reads it from the network adapter and reports it along with the address, which is the only correct source on a fleet where /16 and /24 networks coexist. This setting only applies to computers whose agent predates that report, or whose adapter did not expose a netmask |
| `WOL_BROADCAST_ADDRESSES` | *(empty)* | Explicit broadcast addresses, comma-separated. When set, they **replace** the derived address and are used for *all* computers — the answer for a server that must reach segments where it has no address, and the only way to wake a computer that has never reported an IP |
| `WOL_ALLOWED_NETWORKS` | *(empty)* | Networks (CIDR, comma-separated) to which the server agrees to broadcast a wake derived from a computer's address. Empty: the RFC 1918 private ranges (10/8, 172.16/12, 192.168/16), and only those. When set, the list **replaces** those ranges, it does not add to them: put back the fleet's ranges that must remain reachable. An entry that is not a readable IPv4 network is rejected when the backend starts, which names it. The derived subnet (reported address and netmask) must fit entirely within one of these networks; otherwise the default prefix is tried, otherwise the computer has no destination. A netmask outside /16 to /30 is not used |
| `WOL_PORT` | `9` | UDP port of the magic packet. Irrelevant to the hardware (the adapter recognises the pattern anywhere in the frame); it only matters for a firewall along the path |
| `WOL_PACKET_COUNT` | `3` | Number of copies sent. A UDP broadcast acknowledges nothing and is lost silently; three copies cost three datagrams |
| `WOL_RELAY_ENABLED` | `false` | **Remote server.** When `true`, the server no longer sends anything itself: it hands the wake to the first powered-on computer in the **same location** as the target (failing a location, in the same domain) that contacts it, and it is that computer's agent that broadcasts the magic packet on its own subnets. See point 4 of the "Waking computers" section |
| `WOL_RELAY_TTL_MINUTES` | `10` | Time a relay computer has to pick up a pending wake; after that, it expires. Short on purpose: a wake relayed an hour later meets a computer someone has already switched back on by hand |
| `WOL_RELAY_SUBNET_GRACE_SECONDS` | `90` | A computer on the **same subnet** as the target picks up the wake immediately; a computer on another VLAN in the same location waits this long — one agent cycle — to give priority to the best-placed one. `0` removes the preference |
| `WOL_RELAY_MIN_AGE_MINUTES` | `60` | A computer enrolled more recently than this does not relay wakes; nor does a computer in "Identity to confirm", one whose token is revoked, or one whose agent is older than `WOL_RELAY_MIN_AGENT_VERSION` |
| `WOL_RELAY_MIN_AGENT_VERSION` | `1.0.0` | Minimum agent version of a relay computer: an older agent, which would hold on to the wake without knowing how to send it, gets none. Compared field by field (`1.10.0` > `1.9.0`), a pre-release (`1.0.0-dev.…`) ranking below the version it precedes. A computer that reports no version, or an unreadable one (`dev`), **does not relay** either: nothing says its agent knows the command |
| `WOL_RELAY_CLAIM_TIMEOUT_SECONDS` | `180` | A wake picked up by a relay that returns no verdict within this time goes back into the queue, for another computer to pick up |

### E-mail alerts and account e-mails

Optional. Sending e-mail is used for monitoring notifications and for the
password reset link. With no provider configured, the "forgot password" flow
does nothing: an administrator then has to reset the password from the
console.

Mail goes out through one of two channels, chosen by `EMAIL_PROVIDER`:

- **`mailgun`** *(default)* — Mailgun's HTTP API. An account is easy to create
  at [mailgun.com](https://www.mailgun.com/); the sending domain and the API key
  to enter below are then found in its dashboard. Disabled as long as
  `MAILGUN_DOMAIN` or `MAILGUN_API_KEY` is empty.
- **`smtp`** — any SMTP server: the school's relay, a Microsoft 365 account
  (`smtp.office365.com:587`, STARTTLS) or Google Workspace account
  (`smtp.gmail.com:587`, STARTTLS, app password), a transactional provider
  that exposes an SMTP endpoint. Disabled as long as `SMTP_HOST` or the sender
  address is empty.

Only the chosen provider's variables are read; the other's are ignored. The
sender (`EMAIL_FROM_EMAIL` / `EMAIL_FROM_NAME`) is shared by both — the old
names `MAILGUN_FROM_EMAIL` / `MAILGUN_FROM_NAME` are still accepted, so a
`.env` written before SMTP arrived has nothing to rename.

**All of this can also be set from the console**, on the "Sending e-mails" card
of the Settings page (permission `settings:write`): provider, sender, SMTP
server, port, security, credentials, certificate verification, timeout, and the
Mailgun domain, key and API address. As with the thresholds, the `.env`
variables are now only **initial values**: a field saved in the console takes
precedence, field by field, and a field left empty falls back to the server's
value. The change applies to the next send, without a restart — the worker
rereads the configuration on every pass over the queue. Only
`MAILGUN_PROXY_URL` and `MAILGUN_TIMEOUT_SECONDS`, which describe the server's
network rather than the sending account, stay in the `.env`.

The **"Send a test e-mail"** button immediately sends a message — bypassing
the queue — to your address or the one entered, with the form's values,
*even ones not yet saved*: you check a server and a password before adopting
them. The response says plainly what is wrong (credentials rejected, port and
security mode inconsistent, certificate not verifiable, unknown Mailgun
domain…). Each test is recorded in the audit log (`settings.email_test`), as
is each change (`settings.update`) — where a password or key never appears,
only "changed" or "cleared".

> **Security — credentials saved in the console.** The SMTP password and the
> Mailgun API key entered in the console are **encrypted** in the database
> (Fernet, key derived from `SECRET_KEY` with HKDF, distinct from the one that
> signs sessions) and are never displayed again: the page only shows
> "saved". A database backup is therefore not enough to read them, but
> **changing `SECRET_KEY` makes them unreadable**: they are then ignored (the
> `.env` value applies, if there is one) and the page flags them "to type
> again". After rotating `SECRET_KEY`, enter them again on the "Sending
> e-mails" card. Restoring the database on another server requires the same
> `SECRET_KEY` to keep them.

**Who receives what is set per account**, on the console's "My account" page,
and an administrator can see and change other accounts' setting from the
Users page. Four cadences:

| Cadence | What is sent |
|---|---|
| No e-mail | nothing (account e-mails, such as the password reset, still arrive) |
| Immediate alert for every threat | an e-mail as soon as a computer reports a **newly** detected threat |
| Daily summary, only when there is something new | an e-mail on days when there is something to handle: active threat, critical or important update pending, computer to check |
| Daily summary, every day *(default)* | an e-mail every morning, even with no incident: fleet status, stale antivirus, computers to update |

Each e-mail is first a row in the `email_outbox` table, written in the same
transaction as what triggers it — detection, summary, reset link — and then
sent by the worker, with spaced-out retries on failure. An outage of the
provider or of the outbound proxy therefore delays an e-mail instead of losing
it, and never makes a computer's report fail.

There is **no recipient list in the configuration**: mail only goes to console
accounts, according to each one's cadence. A new installation is not left
unmonitored for all that — the first admin, created at startup from
`FIRST_ADMIN_EMAIL`, starts on the daily summary, at a real address that can be
changed from the console.

| Variable | Default | Purpose |
|---|---|---|
| `EMAIL_PROVIDER` | `mailgun` | `mailgun` or `smtp`: the channel mail goes out through. **Initial value** of this variable and the following ones, up to `SMTP_TIMEOUT_SECONDS` (except `MAILGUN_TIMEOUT_SECONDS` and `MAILGUN_PROXY_URL`): the console can override them |
| `DEFAULT_LANGUAGE` | `fr` | Language of the e-mails of an account that has not chosen its own in "My account" (the test e-mail goes out in the language of the administrator who sends it, otherwise in this one): `fr` or `en`. Exports follow the console's language. The console follows the account's choice, otherwise the browser's language |
| `EMAIL_FROM_EMAIL` / `EMAIL_FROM_NAME` | — / `Tia'i` | Sender, shared by both channels. With an authenticated SMTP account, the address must usually be the account's own or an authorised alias. `MAILGUN_FROM_EMAIL` / `MAILGUN_FROM_NAME` are still accepted as a fallback |
| `MAILGUN_API_BASE_URL` | `https://api.mailgun.net/v3` | |
| `MAILGUN_DOMAIN` / `MAILGUN_API_KEY` | — | Empty = no e-mail is sent with `EMAIL_PROVIDER=mailgun` |
| `MAILGUN_TIMEOUT_SECONDS` | `10` | |
| `MAILGUN_PROXY_URL` | — | Outbound HTTP proxy for the Mailgun client only (e.g. `http://10.0.0.1:3128`), useful behind a school's proxy. Deliberately separate from `HTTP_PROXY`/`HTTPS_PROXY`, which every process would honor — Caddy included |
| `SMTP_HOST` / `SMTP_PORT` | — / `587` | SMTP server. Empty host = no e-mail is sent with `EMAIL_PROVIDER=smtp` |
| `SMTP_SECURITY` | `starttls` | `starttls` (plain connection then encrypted, port 587 — the general case), `tls` (implicit TLS, port 465) or `none` (plain text, for an internal relay on port 25 that authenticates by source address) |
| `SMTP_USER` / `SMTP_PASSWORD` | — | Credentials, if the server requires them. Empty = no authentication |
| `SMTP_VERIFY_TLS` | `true` | Verification of the server's certificate: the chain must lead to a CA known to the container, and the certificate must carry the server's name. A "home-made" internal CA (`openssl req -x509`, without a key usage extension) is accepted as in v1.2.0: the strict reading of RFC 5280, which Python applies by default since 3.13, is not required of the SMTP server. Set to `false` only for an internal relay whose certificate cannot be verified from the container (self-signed, private CA not mounted) |
| `SMTP_TIMEOUT_SECONDS` | `10` | |
| `MAINTENANCE_REMINDER_WEEKDAY` | `0` | Day of the weekly report, at `DIGEST_HOUR_UTC`: `0` = Monday … `6` = Sunday. It only goes to the owners of an overdue or due maintenance; an account set to "No e-mail" receives nothing. **Initial value only**: can be changed in Settings, without a restart |
| `DIGEST_HOUR_UTC` | `18` | UTC hour of the daily summary. The target fleet is at UTC-10, where 18:00 UTC = 08:00 local time. **Initial value only**: can be changed in Settings, without a restart |
| `THREAT_ALERT_MAX_AGE_HOURS` | `24` | An older detection does not trigger an immediate alert: a computer that enrols reports its whole Defender history at once |
| `NOTIFICATION_MAX_ITEMS` | `10` | Computers listed in detail in an e-mail before "… and N others" |
| `EMAIL_MAX_ATTEMPTS` | `20` | Send attempts before an e-mail is abandoned (delay doubled from 1 min to 1 h between each, i.e. ≈ 14 h — enough to ride out a night-long proxy outage) |
| `EMAIL_OUTBOX_RETENTION_DAYS` | `30` | How long settled rows (sent or abandoned) of `email_outbox` are kept, for reference |

Links in e-mails (a computer's page, your tasks) point to `CONSOLE_BASE_URL`,
so by default to `https://<TIAI_SERVER_NAME>`.

### Without Docker

| Variable | Scope | Purpose |
|---|---|---|
| `API_BASE_URL` | Frontend build | axios baseURL, injected at build time; default `/api/v1` |
| `TIAI_TEST_DATABASE_URL` | Backend tests | Postgres DSN for the API tests |

---

## PostgreSQL application role

The backend and the worker connect with a **non-superuser** role that owns
only Tia'i's tables (`POSTGRES_APP_USER`, `tiai_app` by default). The image's
`POSTGRES_USER` account, a superuser, is now only used for initialisation and
backups. A superuser can read and write any file on the database server and
run a program there: an SQL injection or a compromised dependency on the
backend side would amount to control of the database host. Outside
`ENVIRONMENT=local`, the backend and the worker **refuse to start** if they
find themselves running as superuser.

**New installation**: set `POSTGRES_APP_PASSWORD` in the `.env`; the
[deploy/db/app-role.sh](deploy/db/app-role.sh) script creates the role when
the volume is first initialised.

**Existing database** (brought up from a version without this role), once only:

```bash
cd deploy
# 1. Add POSTGRES_APP_PASSWORD to .env (openssl rand -hex 32).
# 2. Recreate db so it sees the variable, then create the role and give it
#    the database and its tables (the script is idempotent):
docker compose up -d db
docker compose exec db sh /docker-entrypoint-initdb.d/10-app-role.sh
# 3. Bring up the rest of the stack, which now connects with this role:
docker compose pull && docker compose up -d
```

Without `POSTGRES_APP_PASSWORD`, `docker compose up` stops with a message that
points here.

## Software deployment

Install and uninstall software from the console: via **winget**, via a
**package signed** by the administrator (method B) or via an **executable from
a trusted publisher** (method A). Each method is off until a GPO opens it on
the computers. **The guide to enabling and using it is
[deploy/packages/README.en.md](deploy/packages/README.en.md)**, along with the
signing script [Sign-TiaiPackage.ps1](deploy/packages/Sign-TiaiPackage.ps1).

Server side:

| Variable | Default | Purpose |
|---|---|---|
| `PACKAGES_DIR` | `/data/packages` | Where package files are stored, one per SHA-256 hash. Mounted on the `packages` Docker volume. Cleanup of orphaned files respects an upload in progress, even one handled by another API process (lock in PostgreSQL) |
| `PACKAGE_MAX_BYTES` | `2147483648` (2 GiB) | Maximum size of an uploaded file, in bytes (from 1 MiB to 8 GiB); beyond that, the API answers with a 413 that names the limit. The console sends one file per request, and Caddy limits the whole request on the upload route only (see "Raising the maximum size" below) |
| `PACKAGE_METHOD_A_MAX_GB` | `8` | Total size, in GiB (1 to 1,024), that an **unsigned** package (method A) may declare. Keep it equal to the computers' `DeployMethodAMaxGB` registry value: beyond it, the server and the console refuse the deployment, instead of letting it fail on every computer |
| `PACKAGE_MAX_CONCURRENT_DOWNLOADS` | `20` | Downloads served at the same time by the API process. Beyond that, the agent is asked to come back later (429) without its command failing |

**Raising the maximum size.** The [Caddyfile](deploy/Caddyfile) caps the
upload route at `max_size 2050MiB`, i.e. 2 MiB **above** the
`PACKAGE_MAX_BYTES` default (2 GiB = 2,048 MiB). The margin is intentional:
Caddy counts the whole request, form headers included, and if the two were
equal a file just under the limit would get Caddy's bare 413 instead of the
API's, which says which limit applies. The rule, for another cap: Caddy's limit
stays **slightly above** `PACKAGE_MAX_BYTES`, never equal to it or below.
For 8 GiB, the most the backend accepts:

```bash
cd deploy
# 1. .env :      PACKAGE_MAX_BYTES=8589934592        (8 GiB = 8,192 MiB)
# 2. Caddyfile : max_size 8194MiB                    (@package_upload block)
docker compose up -d                          # backend and worker reread the .env
docker compose up -d --force-recreate caddy   # Caddy rereads its file
docker compose exec caddy grep max_size /etc/caddy/Caddyfile
```

`up -d` alone does not recreate `caddy`: its file is mounted from the host,
and Compose does not see that it has changed. A Caddyfile modified this way is
a local file: carry the change over at every update (§ "Updating the server").

The `packages` volume **is not in the PostgreSQL dump** (see below): back it
up separately, or keep the original installers so they can be uploaded again.

## Attachments

A line of a computer's log (an intervention entered, a maintenance line, the
closing of a check) can carry photos and PDFs: JPEG, PNG, WebP and PDF only,
recognised **by their content** (SVG, HTML, GIF, HEIC and everything else are
rejected), ten at most per line. The server never alters them and always
serves them as downloads (`Content-Disposition: attachment`, `nosniff`, CSP
`sandbox`). The console redraws JPEG and WebP photos before uploading, which
strips their EXIF metadata (a phone's GPS position).

| Variable | Default | Purpose |
|---|---|---|
| `ATTACHMENTS_DIR` | `/data/attachments` | Where files are stored, one per SHA-256 hash. Mounted on the `attachments` Docker volume, separate from `packages`. Outside `ENVIRONMENT=local`, a folder that is not a mount point causes uploads to be refused (503 `attachment.store_unavailable`, warning when the API starts): a photo written to the container layer would disappear at the next `up --force-recreate`. Viewing, downloading and deleting remain allowed |
| `ATTACHMENT_MAX_BYTES` | `5242880` (5 MiB) | Maximum size of a file, from 65,536 to 7,340,032 (7 MiB): below the 8 MB limit Caddy sets on every request other than package uploads, form headers included. Beyond that, 413 `attachment.too_large` |
| `ATTACHMENT_QUOTA_BYTES` | `2147483648` (2 GiB) | Total of the distinct files kept; `0` = no quota. Beyond that, 413 `attachment.quota_exceeded`. It protects the disk that also holds the database: its value is chosen according to that disk, hence an environment variable rather than a console setting |
| `ATTACHMENT_RETENTION_DAYS` | `0` (keep) | **Initial** retention value, in days (0 to 3,650). It is then set in **Settings** ("Attachment retention"): photos may show pupils or screens with names on them, so the duration is a choice for the school and its DPO (data protection officer) (5 years, 1,825 days, suggested) |

**Updating to this version: take the new `docker-compose.yml`.** It declares
the `attachments` volume, mounted on `backend` and, read-only, on
`db-backup`. With the new image and the old compose file, `/data/attachments`
exists in the container without being a volume: uploads answer 503
`attachment.store_unavailable` until `docker compose up -d` is run with the
new file.

Age-based purging is done by the `worker` (the database rows, every morning);
files that nothing refers to anymore are removed by the API, the only service
that mounts the volume — at startup, then every hour, and immediately after an
attachment, a line or a maintenance visit is deleted. Nothing is deleted when
the database knows no computer while the folder contains files (new or emptied
database).

Unlike packages, **attachments are backed up**: a photo of a fault cannot be
rebuilt (§ "Backups and restore").

In the console, attachments are added in the dialog of a log line (the
computer's page, "History" tab; intervention permissions:
`intervention:read` to view and download, `intervention:write` to add and
delete). A JPEG or WebP photo is always redrawn before uploading (2,560 px
per side at most, JPEG 0.85), which strips its EXIF; a PNG is redrawn if it
exceeds the limit or 2,560 px. An image preview is displayed as a `data:` URL
(Caddy's CSP only allows `'self'` and `data:` in `img-src`). The dialog grays
out adding when the volume is not mounted and warns from 90% of the quota
onward.

**Procedures per model.** At the top of the same tab, the "Procedure for this
model" card shows the note written for the computer's `hw_model` (plain text,
5,000 characters). The `procedure` permission (read, write) is granted by the
migration to the *Technicians* group only; writing is reserved for accounts not
confined to some places (`procedure.scope_limited`), with each write recorded
in the audit log along with the replaced text. "All procedures" lists the notes
and lets you remove those for models that no longer have any computer.

## Backups and restore

All of Tia'i's memory — computers, threat history, commands (who restarted
what), console accounts, e-mail queue — lives in a single PostgreSQL volume.
The compose file's `db-backup` service backs it up **with nothing to
configure**: one dump each time the service starts (first launch, server
restart), then one every 24 h, in `pg_dump`'s custom format (`-Fc`,
compressed), in `deploy/backups/` on the host. Retention is
`BACKUP_KEEP_DAYS` days (default 14) and purging only happens after a
successful dump: a broken database never makes existing backups disappear.
Only the daily dumps (`tiai-YYYYMMDD-HHMMSS.dump`, or encrypted
`.dump.age`) are purged: a manual dump under another name
(`tiai-before-operation.dump`, below) or stored in a subfolder is
never deleted.

The service runs on an image built by Compose from
`deploy/backup/Dockerfile`: that of `db` (`postgres:16-alpine`, hence a
`pg_dump` of the same version as the server) plus the encryption tool
[`age`](https://age-encryption.org), installed once at build time from
Alpine's signed repository. The first `docker compose up` builds it: it then
needs to reach the Docker registry and `dl-cdn.alpinelinux.org` (behind a
proxy, § "Docker host behind a proxy"). `docker compose pull` does not concern
it.

**Host that cannot reach `dl-cdn.alpinelinux.org`** (registry mirror only,
outbound filtering): the build fails, and with it the whole
`docker compose up` — the old containers keep running, nothing is updated.
The image is then built elsewhere and loaded onto the server, under the name
Compose gives it: `deploy-db-backup` (`<project>-db-backup`; the project is the
folder name, unless `COMPOSE_PROJECT_NAME` or `-p` is set —
`docker compose config --images` displays it).

```bash
# On a machine that can reach Docker Hub and dl-cdn.alpinelinux.org, with the
# same architecture as the server (otherwise: --platform linux/amd64), from the
# root of the repository at the target version:
docker build --pull -t deploy-db-backup deploy/backup
docker save deploy-db-backup | gzip > tiai-db-backup.tar.gz

# On the server, after copying the file there:
docker load -i tiai-db-backup.tar.gz     # "Loaded image: deploy-db-backup:latest"
cd deploy
docker compose up -d                     # the image exists: Compose does not build it
```

Redo this at every server update, instead of
`docker compose build --pull db-backup` (step 5 of § "Updating the server"),
which would fail the same way: the image embeds the `pg_dump` of
`postgres:16-alpine`, to be kept at the version of the `db` service.

Check that it is running:

```bash
docker compose logs db-backup     # "backup OK: tiai-20260825-..."
sudo ls -lh backups/              # dumps as -rw------- (root), folder as drwx------
```

The dumps are readable by their owner only (`umask 077`, `chmod 600`), and the
`deploy/backups/` folder is set back to `700` each time the service starts, if
the file system allows it; otherwise (Docker in *userns-remap* or rootless
mode, NFS share with *root squash*) the service writes so in its log
(`docker compose logs db-backup`), and it is the `chmod 700 backups` run on
the host that closes the folder. The dumps contain the password hashes and the
whole fleet inventory. The
manual dump commands below also set `umask 077` — an `sh -c`
started by `docker compose exec` does not inherit the backup script's.
By default, the dumps are **unencrypted**: anyone who reads the folder, the
disk or a copy reads the database. Encrypting them is a setting, described in
the next subsection; without it, the off-machine copy **must** be encrypted by
other means (encrypted archive, backup vault, `gpg --symmetric`…).

**A dump on the server does not protect you from the server.** Regularly copy
`deploy/backups/` off the machine (rsync, robocopy, scheduled task — the means
does not matter, what matters is that it exists), encrypted by `age` or during
the copy. To be able to rebuild the server from scratch, three things must
exist elsewhere (four with encryption):

1. a recent dump from `deploy/backups/`, and the
   `deploy/backups/attachments/` folder (the attachments, below);
2. the `deploy/.env` file (the secrets are in no dump);
3. the `deploy/certs/` certificate (mode C);
4. with encryption, the `age` **private key** — and never on the server.

**Attachments.** After each successful dump, `db-backup` copies the files of
the `attachments` volume (mounted read-only on `/attachments`) to
`deploy/backups/attachments/`, one file per SHA-256 hash: the copy is
incremental — a file already copied, unencrypted or as `.age`, is only
"touched" — and encrypted as `<hash>.age` like the dumps when
`BACKUP_ENCRYPT_RECIPIENT` is set (an unencrypted copy from before encryption
is then replaced, then deleted). The folder is `700`, each file `600`. A copy
the volume no longer contains is no longer touched and goes after
`BACKUP_KEEP_DAYS` days: a 14-day-old dump finds its photos. A failed copy is
reported in the log ("FAILED: attachment copy") and nothing is
purged; without the volume (compose file from before this version), a line
says so and the dump goes ahead on its own. **Empty volume**: the database
tells what the situation is (`psql`, the number of rows in
`intervention_attachments`). If it still references attachments (volume
lost, database restored before "Putting the attachments back") or cannot
answer (table not yet created, database unreachable): nothing is purged, and
the log says so ("empty volume, N referenced in the database", "empty volume and
database silent"). If it references none (the last one was deleted): purging happens as
usual, and the copies of the deleted photos — personal data, EXIF included —
go after `BACKUP_KEEP_DAYS` days.

### Encrypting the backups

Optional, and recommended as soon as dumps leave the machine. With
`BACKUP_ENCRYPT_RECIPIENT`, each dump is encrypted **for an `age` public
key** as it is written: `pg_dump` writes into a pipe, `age` encrypts, and no
unencrypted byte touches the disk. The file is named
`tiai-YYYYMMDD-HHMMSS.dump.age`. The server only has the public key, which can
encrypt but not decrypt: a stolen server, a recovered disk, an intercepted
off-site copy yield nothing. The private key stays elsewhere, and is only used
to restore.

> **The downside: losing the private key means losing every backup encrypted
> for it.** No one — neither Tia'i nor the author of `age` — can open them
> again. Hence two keys, below, and a restore drill once the key is stored
> away.

**1. Create the keys, on a machine other than the server** (administration
computer). `age` is installed with `apt install age`, `brew install age`,
`winget install FiloSottile.age`, or from the
[releases](https://github.com/FiloSottile/age/releases):

```bash
age-keygen -o tiai-backups.key           # prints "Public key: age1…"
age-keygen -o tiai-backups-secours.key   # a second one, for the safe
```

Each `.key` file contains a private key (`AGE-SECRET-KEY-1…`, one line)
and, as a comment, its public key (`age-keygen -y fichier.key` displays it again).
**Store the private keys** off the server and away from the backup copies:
the team's password manager, a safe, a USB stick in a safe, or even
printed — the line fits on a sheet of paper. The second key covers the loss of
the first (an administrator leaving, a lost computer).

**2. Configure.** In `deploy/.env`, the **public keys** only, separated by a
space:

```bash
BACKUP_ENCRYPT_RECIPIENT=age1… age1…
```

then `docker compose up -d db-backup` (the variable changes: Compose recreates
the service, which immediately makes a dump). The log says so:

```bash
docker compose logs --tail 5 db-backup   # "backup OK: tiai-….dump.age (…, encrypted)"
```

If encryption is requested but impossible — unreadable key, private key pasted
by mistake (rejected: remove it, and consider it compromised), image without
`age` —, the service **writes no dump**, neither unencrypted nor encrypted,
purges nothing, stops on a `FAILED: …` line that says why, and restarts in a
loop (`docker compose ps`: *Restarting*) until it is fixed. The unencrypted
dumps from before the setting remain: the daily ones go when they expire
(`BACKUP_KEEP_DAYS`), the manual ones must be deleted by hand, along with their
off-site copies.

**3. Verify a backup.** On the server, without the key, you can only see that
a file is encrypted (`head -c 21 backups/tiai-….dump.age` prints
`age-encryption.org/v1`). The real verification is done where the key is,
preferably on the off-site copy: `age` authenticates the content, and a
truncated or altered file is rejected.

```bash
age -d -i tiai-backups.key tiai-YYYYMMDD-HHMMSS.dump.age > /dev/null && echo intact
# with the PostgreSQL tools on this computer, the list of objects in the dump:
age -d -i tiai-backups.key tiai-YYYYMMDD-HHMMSS.dump.age | pg_restore -l | head
```

To go back to unencrypted dumps: empty `BACKUP_ENCRYPT_RECIPIENT`, then
`docker compose up -d db-backup`.

### Restoring

On a running stack (the database may be empty or full). An encrypted dump
(`.dump.age`) is decrypted first, see below.

The command **first empties the schema** (`DROP SCHEMA public CASCADE`), then
restores: the database returns exactly to the state of the dump.
`pg_restore --clean` alone is not enough as soon as the dump comes from an
older schema than the database: a table created since (for example
`intervention_attachments`, migration 0062) keeps a foreign key to a table in
the dump, which can then be neither dropped nor reloaded — the dump's rows do
not come back, and the backend, which then replays the migration, no longer
starts ("relation already exists"). Everything in the database is therefore
erased: if in doubt, make a manual dump first (below).

```bash
cd deploy
docker compose stop backend worker      # nobody writes to the database anymore
docker compose exec db-backup sh -c \
  'export PGPASSWORD="$POSTGRES_PASSWORD" &&
   psql -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 \
     -c "DROP SCHEMA public CASCADE" \
     -c "CREATE SCHEMA public AUTHORIZATION \"$POSTGRES_APP_USER\"" &&
   pg_restore -h db -U "$POSTGRES_USER" \
   -d "$POSTGRES_DB" --clean --if-exists --no-owner --role="$POSTGRES_APP_USER" \
   /backups/tiai-YYYYMMDD-HHMMSS.dump'
docker compose start backend worker
```

`--no-owner --role` gives the restored objects back to the application role,
including from a dump that predates this role: without them, the tables would
go back to the superuser and the backend could no longer write to them.

**Encrypted dump.** Decrypt it in the container, with the private key passed
on standard input — pasted into the terminal followed by Enter and Ctrl-D, or
redirected (`… < tiai-backups.key`, through `ssh` from the computer that
holds it): it is never written on the server. Then restore the resulting file
with the command above, and delete it: it is an unencrypted dump, and no purge
will remove it.

```bash
docker compose exec -T db-backup sh -c 'umask 077 && age -d -i - \
   -o /backups/restore-cleartext.dump /backups/tiai-YYYYMMDD-HHMMSS.dump.age'
# … pg_restore of /backups/restore-cleartext.dump (command above) …
docker compose exec db-backup rm /backups/restore-cleartext.dump
```

On a server rebuilt from scratch: first put the off-site copy of the
`.dump.age` in `deploy/backups/`, its copy of the attachments in
**`deploy/backups/attachments-to-restore/`** (not in
`backups/attachments/`), and the original `.env` (its
`BACKUP_ENCRYPT_RECIPIENT` included). `db-backup` never touches
`attachments-to-restore/`; in `backups/attachments/`, copies dated more than
`BACKUP_KEEP_DAYS` days ago would be purged as soon as a new database, which
does not reference any attachment yet, answers. "Putting the attachments
back" (below) then reads `attachments-to-restore/`; delete it by hand once
the photos have been checked in the console — the following runs will have
copied the volume again into `backups/attachments/`.

> **Rename the dump you put in place before starting the stack** (unencrypted
> or encrypted):
> `mv backups/tiai-YYYYMMDD-HHMMSS.dump.age backups/tiai-a-restaurer.dump.age`.
> Under its daily dump name, a copy that has kept its date and is more than
> `BACKUP_KEEP_DAYS` days old is **purged** by `db-backup` as soon as its first
> dump succeeds — that of the still-empty database, a few seconds after
> `docker compose up -d`, before any restore. Another name is never
> purged; delete it by hand once the restore has been verified.

**Putting the attachments back.** Restoring the database without the files
leaves rows that answer "File missing from the server"
(`attachment.file_missing`), nothing more. To put them back into the volume,
with `backend` stopped, use the `<project>-db-backup` image (it has `sh` and
`age`; its entry point is replaced by `--entrypoint sh` — the backend image's
would answer "Unknown mode: sh"). On a rebuilt server, mount
`backups/attachments-to-restore` instead of `backups/attachments`:

```bash
docker compose stop backend
# Unencrypted copy
docker run --rm --entrypoint sh -v <project>_attachments:/data \
  -v "$PWD/backups/attachments:/restore:ro" <project>-db-backup \
  -c 'for f in /restore/*; do case "$f" in *.age|*.tmp) continue;; esac; cp -n "$f" /data/; done; chown -R 10001:10001 /data'
# Encrypted copy: the private key on standard input, never written on the server outside the ephemeral container
docker run --rm -i --entrypoint sh -v <project>_attachments:/data \
  -v "$PWD/backups/attachments:/restore:ro" <project>-db-backup \
  -c 'umask 077; cat > /tmp/k; for f in /restore/*.age; do d=/data/$(basename "$f" .age); [ -e "$d" ] || age -d -i /tmp/k -o "$d" "$f"; done; chown -R 10001:10001 /data' < tiai-backups.key
docker compose start backend
```

`10001` is the uid and gid of the backend image's `tiai` account; at
startup, the entrypoint gives back to the `tiai` account any file in the
volume that does not belong to it anyway.

On restart, the backend replays the Alembic migrations if the dump comes from
an older version of the schema: restoring yesterday's dump (or the one taken
just before an upgrade) after the upgrade works, **provided the schema was
emptied before `pg_restore`** as the command above does — otherwise, the
tables that appeared since remain and block the restore. The reverse (a dump
newer than the code) is not supported.

A manual dump before a risky operation:

```bash
docker compose exec db-backup sh -c \
  'umask 077 && PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h db -U "$POSTGRES_USER" \
   -d "$POSTGRES_DB" -Fc -f /backups/tiai-before-operation.dump'
```

With encryption enabled: the same thing encrypted for the keys in
`BACKUP_ENCRYPT_RECIPIENT`, with nothing unencrypted on the disk. Check that
no `pg_dump` error is displayed: in a pipe, its failure does not make the
command fail.

```bash
docker compose exec db-backup sh -c \
  'umask 077 && PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h db -U "$POSTGRES_USER" \
   -d "$POSTGRES_DB" -Fc | age $(printf " -r %s" $BACKUP_ENCRYPT_RECIPIENT) \
   -o /backups/tiai-before-operation.dump.age'
```

> **Do the drill once.** A restore procedure that has never been run does not
> exist: on the dev stack (`docker-compose.dev.yml`), restoring a dump and
> checking that the console finds its computers again takes ten minutes, and
> it is the only way to know that the whole chain works.

---

## Updating the server

Each release publishes, in addition to the agent binaries, the server's two
images on the GitHub registry, under the release number:

```
ghcr.io/natimai-solutions/tiai-backend:<version>    # API and worker
ghcr.io/natimai-solutions/tiai-frontend:<version>   # console
```

`latest` designates the latest stable version (never an `-rc`). The version the
stack starts is `TIAI_VERSION` in `deploy/.env`: **pin it** in production
(`TIAI_VERSION=1.3.0`), so that an update is a decision and not the side effect
of the next `docker compose pull`.

**A version means the images *and* the files in `deploy/`.** The `Caddyfile`
and the backup script (`backup/backup.sh`) are not in the images: the `caddy`
and `db-backup` containers read them on the host
(§ "[Getting the deployment files](#getting-the-deployment-files)"),
and their own images do not come from Tia'i's registry — `caddy` is pulled as
is, `db-backup` built locally from `backup/Dockerfile`. Changing
`TIAI_VERSION` then running `docker compose pull` and `docker compose up -d`
therefore only updates the backend, the worker and the console: the server
would keep the old Caddyfile, the old script and the old backup image, without
the fixes the release brings to them. Hence steps 2 and 5 below, to be done at
**every** update — here from 1.2.1 to 1.3.0:

```bash
cd deploy
# 1. A dump just before. db-backup makes another one at step 5, but after the
#    migrations: this one is the only one that lets you roll back.
#    With encryption enabled: the encrypted variant (§ "Restoring").
docker compose exec db-backup sh -c \
  'umask 077 && PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -h db -U "$POSTGRES_USER" \
   -d "$POSTGRES_DB" -Fc -f /backups/tiai-avant-mise-a-jour.dump'

# 2. The deployment files, at the target version. `.env`, `certs/` and
#    `backups/` are not tracked by git: they stay as they are.
git status --short .                # a tracked file modified in place? (see below)
git fetch --tags
git checkout v1.3.0                 # the release tag

# 3. The .env against the new .env.example. The first command shows what
#    the release changed in it (variables added or removed, defaults, instructions);
#    the second names the example's variables missing from .env ("<" lines)
#    and those in .env that the example no longer knows (">" lines).
git diff v1.2.1 v1.3.0 -- .env.example
diff <(grep -oE '^#?[A-Z][A-Z0-9_]*=' .env.example | tr -d '#=' | sort -u) \
     <(grep -oE '^#?[A-Z][A-Z0-9_]*=' .env         | tr -d '#=' | sort -u)

# 4. In .env: TIAI_VERSION=1.3.0, and whatever step 3 brought up.
#    Then the permissions — to be set also on a server installed before this
#    guide asked for them (sudo if Docker created the folder, hence as root):
chmod 600 .env
chmod 700 backups

# 5. The images, then the services.
docker compose pull                 # downloads this version's images
docker compose build --pull db-backup   # up-to-date postgres:16-alpine (the one of db) + age
docker compose up -d                # recreates backend, worker and console
docker compose up -d --force-recreate caddy db-backup   # reread Caddyfile and backup.sh

# 6. Check.
docker compose ps                   # all services "healthy" within 2 min
docker compose exec caddy grep max_size /etc/caddy/Caddyfile   # the release's one (v1.3.0: 2050MiB and 8MB)
docker compose logs --tail 5 db-backup   # "backup OK: …" (", encrypted" if configured), with no "WARNING" or "FAILED"
ls -ld .env backups                 # -rw------- and drwx------
```

The backend replays the Alembic migrations when it starts.

**Why `--force-recreate`.** `docker compose up -d` only recreates a service
if its image or its definition in the compose file has changed; the content of
a mounted file is not part of that. And a file mounted on its own remains, in
the container, the one that existed when the container was created: git
replaces it on the host, the container keeps the old one. Without this
command, neither `caddy` nor `db-backup` sees the files from step 2.
Recreating `caddy` cuts off the console and the agents for a few seconds (the
agents retry on their own); recreating `db-backup` triggers a dump (two if the
image changed at step 5: `up -d` has already recreated it).

**Why `build --pull db-backup`.** The backup image is not pulled but built,
and `docker compose up` does not rebuild it by itself when it already exists.
`--pull` rebuilds it on the `postgres:16-alpine` that `docker compose pull`
has just brought for `db` (same `pg_dump` version as the server, security
fixes included), with the `Dockerfile` of the target version. It needs to
reach the Docker registry and `dl-cdn.alpinelinux.org`; on a host that
cannot, the image is built elsewhere and loaded (§ "Backups and restore",
"Host that cannot reach…") **before** `docker compose up -d`.

**The release notes** (`dev/notes-de-version-v<version>.md`, in French,
section "À faire avant de mettre à jour" — "To do before updating") say what
else a release requires: a variable that has become mandatory, a one-time
operation. Read them before step 4.

**Tracked file modified in place** — the Caddyfile, for `tls internal` or
another `max_size` (§ "Software deployment"): `git status` reports it at
step 2, and `git checkout` refuses to overwrite it if it changed between the
two versions. Set the change aside (`git stash`), switch versions, then
reapply it (`git stash pop`) and review the resulting file before step 5.

**Without git** (folder obtained from a release's "Source code" archive):
extract the new version's archive over the existing folder, instead of
step 2. `.env`, `certs/` and `backups/` are not in it and stay in place; a
file modified in place, however, is overwritten — compare it first.

```bash
# from the root of the repository (the folder that contains deploy/)
curl -L https://github.com/Natimai-Solutions/natimai-tiai/archive/refs/tags/v1.3.0.tar.gz \
  | tar -xz --strip-components=1
```

> **Upgrading to v1.2.0, which introduces the PostgreSQL application role**:
> create the role after step 4 and before step 5 (§ "PostgreSQL application
> role") — this requires the v1.2.0 files and `POSTGRES_APP_PASSWORD` in the
> `.env`. Without it, the backend refuses to start.

> **Upgrading to v1.3.0**: the new `docker-compose.yml` declares the
> `attachments` volume for attachments; without it, uploads return 503.
> `backup.sh` copies its content into `backups/attachments/`: add that folder
> to the off-server copy (§ "Backups and restore"). Migration `0060` creates
> three indexes that block writes while they are built: update outside
> working hours. The rest is in `dev/notes-de-version-v1.3.0.md` (in French).

**Rolling back**: restore the old value of `TIAI_VERSION` **and** the old
version's deployment files (`git checkout v1.2.1`), then:

```bash
# Only if the version you return to builds db-backup — its
# docker-compose.yml has a `build:` under `db-backup`, from
# v1.2.1 onward: rebuild this image, and only this one, with that
# version's Dockerfile. Not applicable to a return to v1.2.0, which pulls postgres:16-alpine.
docker compose build db-backup
docker compose up -d                                    # backend, worker and console of the old version
docker compose up -d --force-recreate caddy db-backup   # reread the old Caddyfile and the old backup.sh
```

Never `up --build` here: `--build` rebuilds the images of all started
services, dependencies included — `caddy` depends on `backend` and
`frontend`, which would be rebuilt from source (several minutes, with PyPI,
npm and Docker Hub to reach in the middle of an incident), instead of the
old version's published images; and a build failure would leave `caddy` on
the Caddyfile of the version being left. If the old version's images are no
longer on the host (`docker image ls`), run `docker compose pull` first.

This holds as long as the version being left has not migrated the database.
If it has, restore the dump taken before the upgrade (§ "Restoring") *then*
restart on the old version: a schema newer than the code is not supported.

**Building from source** rather than pulling the images (modified repository,
server without access to ghcr.io): `docker compose up -d --build`. Compose
then builds the images locally and names them like the published images.
Without access to the registry, it also builds them by itself on first
startup.

> Packages of a public repository are private when first published on
> ghcr.io: make `tiai-backend` and `tiai-frontend` public once, in each
> package's settings (*Package settings → Change visibility*), so that a
> server can pull them without credentials.

### Health and logs

Each service has a health check, read by `docker compose ps` (*STATUS*
column: `healthy` / `unhealthy`):

| Service | Healthy when |
|---|---|
| `db` | `pg_isready` responds |
| `backend` | `/health` responds **and** reports the database reachable (`"database": true`) |
| `worker` | its loop completed a pass less than 5 min ago (marker file touched every 30 s) |
| `frontend` | nginx serves the console |
| `caddy` | its admin API responds |

Docker does not restart an `unhealthy` container by itself (only a stopped
container, via `restart: unless-stopped`): the status is for diagnosis and for
external monitoring (`docker inspect --format '{{.State.Health.Status}}'
deploy-backend-1`).

Each container's logs rotate over 5 files of 10 MiB
(`docker compose logs <service>`), instead of growing until the disk is full.

---

## Signing the agent (Authenticode)

The release pipeline signs the `.exe` files **before** building the `.msi`
files around them (the service installed on each computer is therefore the
signed binary), then the `.msi` files themselves, with an RFC 3161 timestamp:
the signature remains valid after the certificate expires. The certificate is
supplied through the **repository secrets** (*Settings → Secrets and
variables → Actions*):

| Name | Type | Content |
|---|---|---|
| `SIGNING_CERT_PFX_BASE64` | secret | The code signing certificate **with its private key**, PFX export, base64-encoded |
| `SIGNING_CERT_PASSWORD` | secret | PFX password |
| `SIGNING_TIMESTAMP_URL` | variable | RFC 3161 timestamp server (default: `http://timestamp.digicert.com`) |
| `REQUIRE_SIGNING` | variable | `true`: a tagged release without a certificate fails instead of going out unsigned |

Without these secrets, the release is built as before, unsigned, with a
warning in the workflow summary.

**Internal CA certificate** (the intended case): request from AD CS a
certificate based on the *Code Signing* template, export it with its private
key as a `.pfx`, then encode it:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes('tiai-signing.pfx')) | Set-Clipboard
```

Paste it into the `SIGNING_CERT_PFX_BASE64` secret, then delete the `.pfx` from
the computer that exported it. For Windows to recognise the publisher, deploy
the certificate (without the key, as a `.cer`) to the computers' **Trusted
Publishers** store by GPO (*Computer Configuration → Policies → Windows
Settings → Security Settings → Public Key Policies*). The CA root is already
trusted on domain computers.

**Public certificate** (OV/EV from a commercial authority, useful outside the
domain): since 2023 their private key must remain in a hardware module and can
no longer be exported as PFX. Signing must then go through the authority's
service or Azure Trusted Signing, which this script does not do: replace the
workflow's "Sign the .exe files" and "Sign the .msi files" steps with the vendor's action.

**Trying without publishing**: *Actions → Release → Run workflow* builds and
signs the binaries as build artifacts, without creating a release. On a
computer, verify a downloaded binary:

```powershell
Get-AuthenticodeSignature .\tiai-agent-windows-amd64.exe | Format-List Status, SignerCertificate, TimeStamperCertificate
```

`Status` is `Valid` on a computer that trusts the CA. A signature does not
replace the GPO script's `-ExpectedHash`: the former says who produced the
binary, the latter that it is exactly the one the GPO chose.

---

## Waking computers (Wake-on-LAN)

Waking is the **only action the server performs itself**, and the only one that
can be: the computer is off, there is no agent left to talk to. What switches it
back on is a frame that its network card recognises while the rest of the
hardware sleeps — six `0xFF` bytes followed by its MAC address repeated sixteen
times — and only a machine in the same broadcast domain can put it on the wire.

Three conditions, all outside the software. None of them can be checked from the
console: the protocol acknowledges nothing, so Tia'i always reports "packet sent"
and never "computer woken". A woken computer shows up when its agent reports, a
minute after it starts.

### 1. The computer

- **BIOS/UEFI**: enable *Wake on LAN* (sometimes *Power On By PCI-E*, *Resume by
  LAN*). On a computer where the option is missing or grayed out, nothing else
  will help.
- **Network card**, in Device Manager: *Power Management* tab → "Allow this
  device to wake the computer", and *Advanced* → "Wake on Magic Packet" set to
  *Enabled*. Both settings can be driven by GPO or by script, like the rest of
  the deployment.
- **Windows Fast Startup disabled** (`powercfg /h off`, or the corresponding
  policy). With Fast Startup, "shut down" is really a hibernation, which leaves
  the card in a state where waking is hit-or-miss. It is the number one cause of
  a fleet that only half wakes up — and the reason why Tia'i's `shutdown`
  command does not use `/hybrid`.
- **Wired.** Waking over Wi-Fi (WoWLAN) depends on the card/driver pair and
  rarely works on a computer that is off.
- The computer must have **reported its MAC address at least once**, which every
  agent from this version on does — along with its subnet mask, which determines
  the broadcast address targeted. Both are shown on its page, next to the IP
  address; a dash for the MAC means the wake has nothing to target, and the
  console says so rather than claiming it sent anything.

### 2. The network

The packet is broadcast to the broadcast address of **the computer's** subnet —
derived from its last known address **and from the mask the computer itself
reported**: `10.4.7.9 /16` gives `10.4.255.255`, `192.168.1.42 /24` gives
`192.168.1.255`. Nothing to configure, then, including on a fleet that mixes
several subnet sizes; `WOL_SUBNET_PREFIXLEN` is only a fallback for a computer
whose agent is too old to report its mask. The mask used is shown on the
computer's page, next to its address.

On a flat network, there is nothing else to do. If the server is on a different VLAN from the computers,
the router must forward the directed broadcast (`ip directed-broadcast` on Cisco)
— which most refuse by default, and rightly so. Where such forwarding is not an
option, the wake cannot come from this server: a sender is needed on the
segment concerned.

### 3. The Docker host

This is the point that catches people out, and it only shows up at deployment:
the backend runs in a container on a Docker *bridge* (`br-xxxx`, created by
compose). The datagram is sent to the broadcast address of the computer's
subnet, enters the host **through that bridge** — and **by default Linux does
not forward a directed broadcast from one interface to another** (RFC 2644).
Without the setting below, the packet dies on the host and yet the console
reports a successful send, since it did send it.

The kernel only forwards if `bc_forwarding` is 1 **on `all` and on the interface
the packet enters through** — the Docker bridge, then, not the LAN card, which is
only the way out. A setting applied to the LAN card alone (what this guide used
to say) changes nothing: the wake stays silent. And the bridge's name
(`br-<id>`) changes every time the compose network is recreated, hence going
through `default`, which bridges created afterwards inherit. The provided script
does all of this, and persists it in `/etc/sysctl.d/`:

```bash
sudo sh deploy/wol/enable-directed-broadcast.sh
```

By hand, it is the equivalent of:

```bash
printf 'net.ipv4.conf.all.bc_forwarding = 1\nnet.ipv4.conf.default.bc_forwarding = 1\n' \
  | sudo tee /etc/sysctl.d/99-tiai-wol.conf
sudo sysctl -p /etc/sysctl.d/99-tiai-wol.conf
# bridges that already exist did not inherit the new `default`
for f in /proc/sys/net/ipv4/conf/br-*/bc_forwarding; do echo 1 | sudo tee "$f"; done
```

**Docker Desktop (Windows, macOS)**: containers there run in a virtual machine
behind a NAT that the host does not cross for a broadcast, and the `sysctl`
above is neither reachable nor sufficient there. The wake then cannot leave from
the stack: you need a Linux host on the computers' segment, or another sender.

The alternative on Linux is to give the `backend` service the host's network
(`network_mode: host`): the container's network stack becomes the host's and the
question goes away, but `db` is no longer reachable by its service name and the
Caddy proxy has to be reworked. Keep this for deployments that cannot touch the
`sysctl` settings.

**Check**, on the Docker host, while pressing "Wake the computer" in the
console — two captures, each telling where the packet stops:

```bash
# 1. Does the packet leave the container? (the compose bridge: docker network ls, then br-<first 12 hex chars of the id>)
sudo tcpdump -ni br-xxxx udp port 9
# 2. Does it leave the host towards the LAN? (<iface> = the LAN interface: ip -br addr)
sudo tcpdump -ni <iface> udp port 9
```

`WOL_PACKET_COUNT` frames must appear in each capture, the second with the
host's IP address as source and `ff:ff:ff:ff:ff:ff` as Ethernet destination
(`-e` to display it). Nothing in 1: the backend did not send, the command's
details say why (unknown MAC or IP). In 1 but not in 2: it is this §3,
`bc_forwarding` is missing on `all` or on the bridge. In 2 but the computer does
not start: it is §1 — or §2 if the computer is on another segment.

### 4. Remote server: the wake relayed by an agent

Everything above assumes a server **on the computers' network**. A server
hosted elsewhere — at another school, at a hosting provider — has no way of
putting a frame on their wire: no route carries a broadcast across the
Internet, and no router forwards a directed broadcast into a high school's VLAN.
What such a server does have, however, is the fleet itself: every computer
still on at the site is a machine in the right broadcast domain.

`WOL_RELAY_ENABLED=true` therefore changes what the "Wake the computer" button does:

1. the server **no longer sends anything**; it queues the wake, on the target
   computer's page, like an ordinary command (`wake_on_lan`, status "pending");
2. **the first eligible computer to contact the server** — at the heartbeat
   pace, so within the minute — receives the instruction with the MAC address
   to wake, and its agent broadcasts the magic packet on the IPv4 subnets of its
   own network cards (UDP/9, three copies). The target computer itself is never
   served: it is off, and if it is not, the wake is closed as successful at its
   first report;
3. the relay reports back on the target computer's page — "Relayed by POSTE-12 —
   magic packet sent to …" — and the woken computer shows up, as before, when
   its agent reports.

**Eligible** means *on the same wire*, and the server judges it from what the
agents report:

- the **location** first (`location` in the agent's configuration, or
  `Location` in the registry — see "Windows agent settings"): it is the setting
  made for this. A domain covers all the sites of an académie (regional
  education authority), a site name does not. A **multi-site fleet without
  locations** would relay from any computer in the domain, which often means
  from the wrong site;
- the **domain** otherwise, for a computer whose agent has no location — correct
  on a single-site fleet, and the reason to fill in locations everywhere else;
- within a site, a computer on the **same IPv4 subnet** as the target (according
  to the reported addresses and masks) takes the wake at once: its broadcast is
  sure to reach the target. Computers on another VLAN of the same site wait
  `WOL_RELAY_SUBNET_GRACE_SECONDS` — one agent cycle — before taking it in turn,
  in case nothing is on on the right segment.

If **no eligible computer is on** at the moment of the click, the wake is
refused on the spot ("No computer on at … to relay the wake") rather than left
queued until it expires: a site where everything is off has nothing to relay
with, and a computer then has to be switched on by hand — or a computer that is
never allowed to be shut down, which is the recommended setup for a site that
relies on this feature.

This mode **replaces** sending by the server, it does not add to it: a remote
server that sent into the void would report a success it cannot have. § 3
(`bc_forwarding`) no longer applies; § 1 (BIOS, card, Fast Startup) still
applies in full.

**Security.** It is the only command in the catalogue that carries an argument —
the target's MAC address — where all the others are only a type name. The agent
bounds it: the value is parsed as an EUI-48 address and nothing else (six bytes
or refusal, never a string that reaches a shell or the registry), and **the
destination is never taken from the server** — the packet goes out on the relay
computer's subnets, on UDP/9, and nowhere else. A compromised server can at
worst have machines on a relay's segment woken, which is the feature. The mode
stays disabled by default because it changes what the button does, not because
it opens anything up.

---

## Windows agent settings

### Configuration file

`C:\ProgramData\Tiai\config.yaml` (path can be overridden with `--config`):

```yaml
api_base_url: https://tiai.lycee.local    # https:// requires a trusted certificate
allow_insecure_http: false                # true only to target the direct HTTP port
enrollment_secret: <shared secret>         # prefer the registry (see below)
machine_uuid: ""                          # empty = automatic resolution
heartbeat_interval_seconds: 60
request_timeout_seconds: 10
backoff_max_seconds: 300
queue_max_items: 1000
wu_collect_interval_seconds: 21600        # Windows Update cycle (6 h) — never in the heartbeat
wu_install_timeout_seconds: 7200          # budget for an update installation (2 h)
defender_full_scan_timeout_seconds: 28800 # budget for a Defender full scan (8 h)
inventory_collect_interval_seconds: 86400 # hardware/software inventory cycle (24 h)
log_level: INFO                           # DEBUG also logs silent heartbeats
proxy_url: direct                         # direct (default) | environment | http://proxy:3128
report_session_username: true             # false = report presence without the name
report_software: true                     # false = hardware inventory only, without software
location: ""                              # computer's location ("Lycée de Tamanui"); empty = none
```

`defender_full_scan_timeout_seconds` bounds a Defender full scan: the agent's
command worker is sequential, and a scan that never returned blocked all of the
computer's subsequent commands, restart included. Eight hours covers a large
mechanical hard drive; raise it on a fleet whose full scans legitimately take
longer (the failure message says so). The quick scan (1 h) and the signature
update (30 min) have fixed timeouts: they are hang detectors, not estimates.
When the timeout is reached, the command fails but the scan may carry on in the
Defender service.

`location` is free text chosen by the deployment — nothing on a computer says
which building it is in — and empty by default. The console filters and sorts
the fleet by location, and the Wake-on-LAN relay uses it to pick a neighboring
computer (section "Waking computers", point 4). An empty value **clears** the
location stored on the server: a computer that was moved, or whose GPO removed
the setting, does not stay filed under the old one.

**Proxy.** By default the agent reaches the server **directly**, whatever the
computer's environment says. This is not Go's native behaviour, and it is
deliberate: Go's HTTP client only reads the `HTTP_PROXY`, `HTTPS_PROXY` and
`NO_PROXY` variables, never Windows' proxy settings (Internet Options,
`netsh winhttp`) nor their exception list — the "Bypass proxy server for local
addresses" box has no effect on it. A school that pushes `HTTPS_PROXY` as a
**system** variable (the one a `LocalSystem` service inherits) therefore saw
every heartbeat go to its proxy, which answered `407 Proxy Authentication
Required`: `tick failed ... Proxy Authentication Required` in `agent.log`, and
no computer enrolled. Three values:

| `proxy_url` | Effect |
|---|---|
| empty or `direct` | Direct connection, the environment is ignored (default) |
| `environment` | Honors the service's `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY`, like earlier agents |
| `http://proxy:3128` | Goes through this proxy for all requests; `http://user:password@proxy:3128` for an authenticated proxy (the password never appears in the log); `socks5://` accepted |

An invalid value is logged at startup and the agent connects directly: a
service that refused to start because of a GPO typo would be unreachable from
the console.

**Directory.** With no setting at all, the agent of a domain-joined computer
also reports, with the daily inventory, what the directory says about it: the DN
of the computer object (read from the Group Policy cache, under
`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Group Policy\State\Machine`),
the organizational unit that contains it, and the object's *Location*
attribute, read through ADSI with the machine account. These three values are
shown on the computer's page and, depending on `ROOM_SOURCE` on the server, file
the computer into a room. A computer outside the domain, or whose domain
controller is unreachable, reports what it can: the OU without the attribute, or
nothing — never an error. The block is only sent when it changes, like the rest
of the inventory; "Refresh the inventory" from the console forces a re-read.

Any missing or non-positive value falls back to its default: a partial YAML
remains usable, and **the file itself is optional** — that is the normal mode of
a GPO deployment, which then has nothing to drop or update on the computers.
Only `api_base_url` must come from one of the two sources. The computer's token
is never in this file: it is encrypted with DPAPI in `token.dat`, next to the
YAML.

### Registry override (GPO)

Values present under `HKLM\SOFTWARE\Tiai` **take precedence over the YAML**,
which lets a GPO push a single setting. It is the recommended place for the
enrolment secret, rather than in clear text in the YAML.

| Registry value | Type | YAML equivalent |
|---|---|---|
| `ApiBaseURL` | `REG_SZ` | `api_base_url` |
| `AllowInsecureHTTP` | `REG_DWORD` | `allow_insecure_http` (`1` accepts an `http://` `ApiBaseURL`; see below) |
| `EnrollmentSecret` | `REG_SZ` | `enrollment_secret` |
| `MachineUUID` | `REG_SZ` | `machine_uuid` |
| `LogLevel` | `REG_SZ` | `log_level` |
| `ProxyURL` | `REG_SZ` | `proxy_url` |
| `HeartbeatIntervalSeconds` | `REG_DWORD` | `heartbeat_interval_seconds` |
| `WUCollectIntervalSeconds` | `REG_DWORD` | `wu_collect_interval_seconds` |
| `WUInstallTimeoutSeconds` | `REG_DWORD` | `wu_install_timeout_seconds` |
| `DefenderFullScanTimeoutSeconds` | `REG_DWORD` | `defender_full_scan_timeout_seconds` |
| `InventoryCollectIntervalSeconds` | `REG_DWORD` | `inventory_collect_interval_seconds` |
| `ReportSessionUsername` | `REG_DWORD` | `report_session_username` |
| `ReportSoftware` | `REG_DWORD` | `report_software` |
| `ReportLocalAdmins` | `REG_DWORD` | `report_local_admins` (disabled if absent) |
| `ReportWingetPackages` | `REG_DWORD` | `report_winget_packages` (disabled if absent) |
| `Location` | `REG_SZ` | `location` |
| `DeployWinget` | `REG_DWORD` | — (registry only) |
| `DeployWingetAllow` | `REG_MULTI_SZ` | — (registry only) |
| `DeploySigners` | `REG_MULTI_SZ` | — (registry only) |
| `DeployPublishers` | `REG_MULTI_SZ` | — (registry only) |
| `DeployMethodAMaxGB` | `REG_DWORD` | — (registry only) |
| `DeployCacheMaxGB` | `REG_DWORD` | — (registry only) |

For intervals, `0` is ignored and means "keep the default". An empty
`ProxyURL` is ignored likewise: to cancel by GPO a proxy that a YAML names,
write the keyword `direct`. For
`ReportSessionUsername` and `ReportSoftware`, it is the **presence of the key**
that wins: `0` turns reporting off, `1` turns it back on. Same rule for
`Location`: a value that is present and empty removes the location, including
the YAML's — that is what lets a GPO linked to a site's OU set the site's name
on all its computers, and another one remove it.

`ReportSessionUsername` set to `0` stops reporting the signed-in user's name
(the console then shows presence without identity). `ReportSoftware` set to `0`
stops the **software** inventory: the registry is no longer read, the hardware
inventory keeps being reported, and the list already stored on the server is
**cleared** at the next cycle — that is what makes the guarantee verifiable
rather than declarative. Both settings are to be decided with the DPO (data
protection officer) / the CSE: combining "which software is installed" and "who
is signed in" concerns a named person.

`ReportLocalAdmins` and `ReportWingetPackages` (compliance, C5) are on the
contrary **disabled as long as the key is absent**: `1` enables them, `0` turns
them off again. The first reports the members of the local Administrators group
(account names and SIDs) — to be decided with the DPO like the session name;
when turned off, the list stored on the server is cleared at the next cycle. The
second runs `winget list --source winget` once per inventory cycle (a few
seconds, and an update of the winget index, hence an access to
`cdn.winget.microsoft.com`) to report the software known to winget and the
available version: **to be validated on a real computer** before enabling it on
the fleet — winget's behaviour under `LocalSystem` varies with the App Installer
version. The firewall (state of the three profiles, GPO setting taking
precedence) is always reported: it is not personal data.

```powershell
New-Item -Path 'HKLM:\SOFTWARE\Tiai' -Force | Out-Null
Set-ItemProperty -Path 'HKLM:\SOFTWARE\Tiai' -Name 'ApiBaseURL' -Value 'https://tiai.lycee.local'
Set-ItemProperty -Path 'HKLM:\SOFTWARE\Tiai' -Name 'EnrollmentSecret' -Value '<secret>'
```

**`http://` is refused by default** (agent released after v1.1.0): the fleet secret, then the
token, would travel in clear text over the network. An installation that targets
the backend's direct HTTP port must say so explicitly, with the
`AllowInsecureHTTP` value (`REG_DWORD` 1) or `allow_insecure_http: true` in the
YAML; the agent then reminds you of it in its log at every startup. **Set it
before updating the agent** on a fleet installed with `http://`, otherwise the
computers stop reaching the server. The agent no longer follows redirects either
(Caddy's 301 from `http://` to `https://` results in an error).

Without the option, **the service does not stop**: it stays "Running" in the
Services manager, does not contact the server, and re-reads its configuration
every 1 to 15 minutes, each time writing the line `agent: cannot run yet
(api_base_url "http://…" is http://: …)` to `agent.log`. A computer in this
state is therefore recognised by its log, not by the service's state. Setting
the value afterwards fixes it at the next attempt, without restarting the
service. Only the `run` command launched in the foreground stops on this error.
Conversely, an agent that is **already running** only reads the registry when
the service starts: withdrawing the permission (`AllowInsecureHTTP` set to 0)
only takes effect at the next restart of the service or of the computer.

**Through the GPO script** ([deploy/gpo/](deploy/gpo/README.en.md)), the value
is passed as `-AllowInsecureHttp true` or `false`; through the MSI, as the
`ALLOWINSECUREHTTP=1` or `0` property. The `Install-TiaiAgent.ps1` script is
not published with the releases (they only carry the `.exe` files, the `.msi`
files and `SHA256SUMS.txt`): it is copied to the share by hand. **Drop the new
script there before adding the parameter to the GPO**: faced with the old
script, PowerShell rejects the unknown parameter before the first line —
nothing in `deploy.log`, and no computer installed or updated, at every
startup, as long as the old script stays in place.

The six `Deploy*` values configure **software deployment** on the computer;
`DeployMethodAMaxGB` bounds the size of an unsigned package and is kept
equal to `PACKAGE_METHOD_A_MAX_GB` on the server. `DeployCacheMaxGB`
(16 by default, from 1 to 1,024 GiB) bounds the space that interrupted or
refused downloads take up together in `C:\ProgramData\Tiai\packages`: when the
service starts and before each download, the agent removes the oldest ones
beyond this ceiling (never the package in progress), in addition to those
unused for 7 days, and records each removal in `agent.log`. An unusable value
(0, above 1,024, a string) is reported in the log and the default applies.
They are read **only from the registry**, never from the YAML, and are re-read
at each command. If they are absent, every deployment is refused. Their role
and how to set them are described in
[deploy/packages/README.en.md](deploy/packages/README.en.md).

### Commands

```powershell
.\tiai-agent.exe init-config --api-url <url> [--allow-insecure-http] [--machine-uuid <uuid>] [--config <path>]
.\tiai-agent.exe run [--config <path>]   # foreground (Ctrl+C), or under the SCM
.\tiai-agent.exe install [--config <path>]  # + SYSTEM/Administrators DACL on the key and the folder
.\tiai-agent.exe repair [--config <path>]   # reapplies auto start + restart on failure + DACL
.\tiai-agent.exe start | stop | status | uninstall | version
```

`repair` is meant for computers installed by an earlier version: it set
"restart, restart, **nothing**" as recovery actions, and the SCM repeats the
last action on every subsequent failure — a computer that crashed three times
in the same day therefore stayed stopped until restarted by hand, with its
startup type still shown as *Automatic*. The command restores the three restarts
(15 s, 30 s, 2 min) and automatic startup, without touching the binary or the
enrolment. The GPO script calls it at every startup.

`install` and `repair` also restrict `HKLM\SOFTWARE\Tiai` and the data folder
(`C:\ProgramData\Tiai`) to SYSTEM + Administrators, with the same protected
DACLs as the MSI and the GPO script
(`D:P(A;CI;KA;;;SY)(A;CI;KA;;;BA)` for the key,
`D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)` for the folder): a computer installed by
hand no longer leaves the enrolment secret, the token entropy or `token.dat`
readable by users. A location that is already restricted is not rewritten; a
failure is reported as a warning without making the command fail. A custom
`--config` folder that already existed is not modified (it is reported): only
the default folder, or a folder the command has just created, is restricted.

The agent self-enrolls at first startup, stores the token it receives, and from
then on uses only that. `uninstall` only removes the service registration: the
binary, `C:\ProgramData\Tiai` and `HKLM\SOFTWARE\Tiai` stay in place.

### Enrolment: approval and secret rotation

The enrolment secret can be read on every computer (registry or GPO file). It
makes it possible to **create** a computer, not to **take the place** of an
established computer: when a `machine_uuid` that already holds a valid token
asks to enrol again, the server issues nothing. The request is recorded (date,
source address), the existing token keeps working, and the computer's page
shows a "Re-enrolment requested" banner.

**One single exception: the lost enrolment response.** An agent whose
enrolment response got lost on the way has not received its token and asks to
enrol again. This second enrolment is served **without approval** — the
previous token is cancelled, a new one issued — only if all of these conditions
are met:

- the token issued by the previous enrolment **has not yet authenticated any
  request** — heartbeat, command result, package download, whether the request
  was then accepted or refused. The server records this as a fact at enrolment
  and clears it at the first authenticated request; a token renewed by rotation
  (below) is never "unused";
- that enrolment is **less than an hour** old;
- the request presents **exactly the same fingerprint** as it did (MachineGuid,
  SMBIOS UUID, TPM hash — one component more or less counts as a difference);
- the computer is not revoked.

In every other case the request waits for approval. The takeover appears in the
audit log ("Computer enrolment resumed (lost response)").
A consequence to be aware of: between a computer's enrolment and its first
request — a few seconds normally, an hour at most — whoever holds the secret,
the `machine_uuid` and the computer's fingerprint can get the token issued in
its place. The real computer, whose token is then refused, asks to enrol
again: it takes back control if the usurped token has not been used, and
otherwise its request appears as "Re-enrolment requested", which makes the
substitution visible. As soon as a computer has talked to the server once, the
secret is no longer enough. Computers already enrolled at the time of the update
to v1.2.1 are all considered to have used their token.

- **Reinstalled computer** (reimaged, agent reinstalled, token lost): the
  banner offers **Allow re-enrolment**. The old token is cancelled and the
  agent, which retries by itself, comes back with a new token within the
  following minutes.
- **Unexpected request** (unknown address, computer working normally): do not
  allow anything. The real computer keeps its token; changing the enrolment
  secret cuts short any new attempts.

Every request and every approval appears in the audit log.
`ENROLLMENT_REENROLL_REQUIRES_APPROVAL=false` restores the old behaviour (the
secret is enough) for a fleet that is reimaged very often, with full knowledge
of the risk.

**Changing the secret** without interrupting enrolments: put the new one in
`ENROLLMENT_SECRET`, the old one in `ENROLLMENT_SECRET_PREVIOUS`, restart the
backend, push the new one by GPO. Both are accepted while the fleet receives it;
then empty `ENROLLMENT_SECRET_PREVIOUS`. Computers already enrolled are not
affected: they only use their token.

### Agent token rotation

A computer's token is no longer issued once and for all: after
`AGENT_TOKEN_ROTATE_DAYS` days (30 by default), the server offers a new one in
the heartbeat response. The agent writes it to `token.dat` (DPAPI, atomic
write), then uses it from the next request on — it is this first use that makes
the server refuse the old one. Until then the old one remains valid: a lost
response or a `token.dat` that cannot be written (full disk, antivirus) does not
cut the computer off; the agent keeps its token, logs it (`agent.log`), and the
server offers another one at the next heartbeat.

- Only agents that announce it (`supports_token_rotation`) are concerned: a
  fleet being updated safely mixes old and new agents, the old ones keeping
  their token.
- When the server is updated, the migration dates all existing tokens to the day
  it runs: the first rotations happen 30 days later, as heartbeats come in, not
  all on the same morning.
- A revocation, "Allow re-enrolment" and a re-enrollment cancel a rotation in
  progress: the offered token dies with the old one.
- Rotations are traced in the backend's application log (`app.security`:
  "token rotation offered", "token rotated"), not in the console's audit log,
  which is reserved for operators' actions.
- **Restoring a backup**: a computer whose token has rotated since the dump
  presents a token the restored database does not know. It receives a 401,
  drops its token and re-enrolls by itself with the fleet secret — the same path
  as after a restore older than its enrolment.

**Updating a computer** does not go through `uninstall` / `install` — the
service points to a path, not to a version. Stop, replace the binary, start
again: the token, the identity and the local queue are kept, so no
re-enrollment.

```powershell
.\tiai-agent.exe stop
Copy-Item .\tiai-agent-windows-amd64.exe 'C:\Program Files\Tiai\tiai-agent.exe' -Force
.\tiai-agent.exe start
```

### Logs

`C:\ProgramData\Tiai\agent.log` (rotated to `.old` beyond 5 MiB), in addition to
stderr. Set `log_level` to `DEBUG` to trace every heartbeat — the most direct
way to check that a computer is really polling during tests.

The file is opened **before** the configuration is read: a computer whose agent
does not start writes why there, where previously the service stopped without
leaving a trace anywhere (under the SCM, stderr goes nowhere). The lines to look
for, in the order of a cycle:

| Line | What it says |
|---|---|
| `agent: cannot run yet (...)` | Unusable configuration; the service retries and fixes itself as soon as it arrives |
| `agent: first heartbeat accepted by the server` | The server is reached: "identity" is no longer the last line of a healthy agent |
| `agent: wmi: "..." has not returned after 1m30s` | A WMI provider no longer responds. WMI reads are skipped, **heartbeats continue** (presence, commands) without Defender state or inventory, until `WMI reads resume` |
| `agent: no poll has completed for 10m0s — the current one is stuck in "..."` | The poll cycle no longer returns; the phase named is the one to examine |
| `panic:` followed by a Go stack | The process stopped abruptly; the stack is now written to this file, where it used to go to stderr, invisible under the SCM |
| `agent: inventory collected in ...` | The inventory was read on the computer |
| `agent: inventory reported to the server` | …and accepted by the server: the computer's page is up to date |
| `agent: the heartbeat carrying the inventory failed` | Read but not transmitted — look at the server, not the computer |
| `agent: inventory: ...` | The reading itself failed (WMI) |

---

## Organising the fleet: groups, rooms, tasks, maintenance

Everything is set from the console; nothing to deploy on the computers. The only
environment variable left to choose at installation is `ROOM_SOURCE`; the cycle,
the "due soon" window and the reminder day have an initial value in the
environment, then are changed in the Settings page (section "Backend" above).

**What is set in the console, without a restart** (Settings page): the
maintenance defaults, the usage thresholds, the monitoring thresholds (stale
signatures, inactive computer, disk almost full, computer due for replacement,
reference agent version, lifetime of a command) and the time of scheduled
e-mails. The environment only gives the starting value; a value saved in the
console takes precedence, and every change is recorded in the audit log. The
worker re-reads the summary time on every round (30 s) and never sends the
day's summary, or the week's reminder, twice when their time is moved or when
it restarts. A worker started after the summary time (update, host restart)
sends it immediately if it has not already gone out that day; it never catches
up the previous day's. The same goes for a time moved to an hour that has
already passed: the day's summary goes out immediately if it has not already
gone out.

**Computer usage.** The server counts the hours each computer is on, from the
agent's heartbeats: a gap between two heartbeats shorter than
`OFFLINE_AFTER_SECONDS` counts as on, a longer gap as off. Counting starts when
the server is updated, without deploying anything on the computers; as long as
the window is not full, the dashboard cards say so ("counted since …"). The
window and the thresholds are set in Settings, "Computer usage" card; the
`USAGE_*` variables only give their initial values.

**Permission groups.** An account can do what its groups grant it. Three groups
exist from the start: *Administrators* (all permissions, implicit), *Read
only*, *Technicians* (read + commands, routine and risky + recording
interventions, checks and maintenance + procedures per model, which *Read only*
does not read). "Groups" page to
build others — for example "runs routine commands but not risky commands, and
does not manage computers". The first account is in *Administrators*; a
database migrated from a two-role version puts its former `admin` accounts
there, and the others in *Read only*.

**Buildings and rooms.** A building carries the location, in the words the
agents report (the agent's `location` setting); a room inherits it. The console
files computers into rooms by hand (`ROOM_SOURCE=manual`) or from the directory:
`ad_ou` creates one room per organizational unit containing the computer object,
`ad_location` one per value of the object's *Location* attribute. Both readings
come from the agent, with nothing to configure (see "Windows agent settings",
*Directory* paragraph). After changing `ROOM_SOURCE`, "Re-sync from the
directory" on the Rooms page refiles the whole fleet.

The re-sync files each computer into the room named by its last directory
reading (its OU, or its *Location* attribute), creating the rooms that are
missing; a room created by hand with the same name — in a building or not — is
taken over rather than duplicated, if a majority of the computers claiming it
agree on the same OU (otherwise they stay where they are and the room is
flagged). A computer whose reading names no room is removed from its own; a
computer whose agent has **never** sent a directory reading (old agent, computer
outside the domain) stays where it is, as with a simple inventory. It does not
run in one click: the console first works out, without writing anything, how
many computers will change rooms and how many rooms will be created, and asks
for confirmation before starting the refiling (traced in the audit log).

**Reading the directory instead of trusting the agents** (`DIRECTORY_VERIFY=ldap`
or `relay`). By default, the OU, DN and location that file a computer are those
its agent declares: a forged computer with the fleet secret can therefore file
itself into someone else's room. Two ways of reading the directory:

- **`ldap`**, for a server that sees a domain controller (same network or
  VPN): the server itself reads **one** domain, with a service account;
- **`relay`**, for a server hosted elsewhere, with no route to a controller:
  designated computers read for the others. Several domains possible.

The statuses, rooms, relays and safeguards below apply to both modes, unless
stated otherwise.

*`ldap` mode.* Every `DIRECTORY_SYNC_MINUTES`, the worker connects to the first
controller in `LDAP_URL` that answers (LDAPS, or StartTLS on `ldap://`;
certificate checked with `LDAP_CA_FILE`), reads the domain's identity (SID, DNS
name, NetBIOS name), the subnets → AD sites table and, under `LDAP_BASE_DN`,
the same attributes as `relay` mode. A full read every time: a few seconds for
a few thousand objects, and it is what sees a deleted object. A failed read is
retried after 5 minutes.

- **Service account**: an ordinary domain user account is enough —
  authenticated users can read by default the computer objects, the
  configuration partition (NetBIOS names, subnets and sites) and the domain's
  SID. No write permission, no delegation; a password that does not expire, or
  one to renew in the `.env`. The server never writes to the directory.
- **Certificate**: copy the school's CA (PEM) next to the `.env`, mount it in
  the `backend` and `worker` containers (for example
  `./ldap-ca.pem:/run/tiai/ldap-ca.pem:ro`) and name it in `LDAP_CA_FILE`.
  The controller's name in `LDAP_URL` must be the one in its certificate.
- **Testing**: Settings → Directory, "Test the connection", says in one
  sentence whether the controller is unreachable, its certificate refused, the
  credentials refused or the root not found. The same page gives the last
  successful read, the number of objects read and the error of the last
  attempt. Startup is refused on an incomplete configuration or a URL that is
  neither `ldaps://` nor `ldap://`.
- No reader to designate in this mode: the computer's page shows the agent /
  directory comparison, without the designation button.

*`relay` mode.* Computers **designated** in the console
(computer's page, Identity tab, "Designate as directory reader"; permission
`settings:write`) read the computer objects of their domain, with their
**machine account** (no service account or password to provide), and the server
files the rooms according to that reading.

- **Whom to designate**: a member server or an administration computer that is
  always on, never a student computer. At least one reader per domain; with two,
  their readings are compared (a disagreement freezes the domain's moves and is
  flagged in Settings → Directory). The designation lapses by itself if the
  computer is re-enrolled, if its token is revoked or if it goes to "Identity to
  confirm". Only readers need a recent agent.
- **What the reader reads**: every `DIRECTORY_SYNC_MINUTES` (60 min by
  default), the server sends it the "Directory reading" command with the list
  of the names of the computers in its domain; the reader reads, read-only
  (`System.DirectoryServices` through PowerShell), `sAMAccountName`,
  `dNSHostName`, `objectGUID`, `distinguishedName`, `location` and the disabled
  state of each object, plus the domain's identity (DNS name, NetBIOS name,
  SID) and the subnets → sites table. The server refuses a reading from a
  computer that is not designated or from a domain other than its own. The
  machine account reads these attributes with Active Directory's default
  permissions; nothing needs to be delegated.
- **What changes**: each computer gets a status — **verified** (its declaration
  is what the directory says), **mismatch** (it declares something else:
  flagged, not blocking; a computer moved in AD and not yet restarted is in this
  case), **unknown** (no object with that name; it stays where it is and does
  not create a room) or **stale** (object disabled or deleted, or domain not
  re-read for `DIRECTORY_STALE_HOURS`). With `ROOM_SOURCE=ad_ou` or
  `ad_location`, the room follows the reading; its key now carries the domain's
  SID, so that two schools each have their own "Room 101", and existing rooms
  are taken over at the first reading. A reading that would move more than
  `DIRECTORY_CONFIRM_MOVES` computers waits for confirmation in Settings →
  Directory. The computer list can be filtered by status ("Directory: mismatch"
  from Settings) and the computer's page shows side by side what the agent
  declares and what the directory says.
- **What bounds a reader**: its designation is tied to the domain it declared
  when it was designated and to the SID of its first reading; a NetBIOS name
  designates **only one domain** on the server (two domains with the same
  NetBIOS name are not supported; a domain rebuilt under another SID is removed
  with "Forget this domain"). Two computers with the same name in a domain are
  "contested" until one is merged, deleted or revoked. Designating a reader and
  confirming moves are reserved for accounts with no place restriction. A
  reading does not take over a room created by hand: "Re-sync from the
  directory", on the Rooms page, does that, after confirmation.
- **Limit**: reading the directory proves what it says about a name, not that
  the computer *is* that name. A forged computer that takes the name of a real
  computer not yet enrolled is filed in its place; a compromised reader lies for
  its whole domain.
- **Troubleshooting**: the result of the "Directory reading" command in the
  reader's history gives the number of objects read, or the error (domain
  controller unreachable, 5-minute timeout exceeded, reading refused by the
  server). In `ldap` mode, the error is on the Settings → Directory page.
- **Stale computers**: a computer object disabled or deleted from the directory
  makes the computer "stale", without revoking its token. The list's
  "Directory: stale" filter ("See the stale computers" link in Settings →
  Directory) offers "Revoke the token" on each row, in one click and one
  confirmation (permission `machine:write`).
- **Verified Wake-on-LAN relays** (with `WOL_RELAY_ENABLED`): the server keeps
  the address each heartbeat of each computer comes from. In `ldap` mode, a
  relay is "verified" if it is verified in the directory, if the address it
  comes from is the one it declares, and if its subnet designates the same AD
  site as the target's last address. In `relay` mode, if it is verified in the
  directory and comes from the same outgoing address as the target, an address
  from which a reader of their domain was seen in the last
  `DIRECTORY_SITE_WINDOW_MINUTES` minutes. Verified relays go first; the others
  wait `WOL_RELAY_UNVERIFIED_GRACE_SECONDS`, and the wake's report says
  "unverified computer" (`WOL_RELAY_VERIFIED_ONLY=true` excludes them). A
  "stale" computer does not relay. When nothing makes it possible to locate the
  target (no reading, address in no known subnet, no reader seen from its
  address), all relays are treated as before. Limits: a site that goes out
  through several Internet connections only recognises the computers going out
  through its reader's; an outgoing address shared between subscribers (CGNAT)
  makes a computer of another subscriber recognised; behind a VPN that
  translates addresses, `ldap` mode can no longer verify relays, which then go
  after the delay.

**Checks and maintenance.** "My tasks" gathers, for each account, the checks
assigned to it and the rooms and computers whose maintenance it owns. The cycle
and the owner are set at the fleet level (Settings page), for a room or for a
computer, the most specific winning; a cycle of 0 excludes. A maintenance
session is recorded for a whole room from its page or from "My tasks", whatever
its size (the console sends it in batches of 250 computers, as a single
session); a session in which no computer was done is recorded if it says why,
without touching the due dates.
E-mails follow each account's
setting ("My account" page).

**Trends, indicators and recurring faults.** The "Trends" page (menu, just
below the dashboard, and the "Over time" link in its title bar) shows, over 3,
12 or 24 months:

- **How the fleet changes over time**: the dashboard counters, captured every
  hour by the worker (the last run of a day, in the console's time zone, is that
  day's figure) and kept per place, so that an account confined to some places
  only sees the sum of its own. **History starts at deployment**: nothing is
  reconstructed, and the page says so ("Tracked since …"). A day when the worker
  was stopped is a gap in the curve, not a zero. Threshold changes (disk almost
  full, maintenance cycle…) are flagged below the curve. Retention:
  `TREND_RETENTION_DAYS` (25 months by default).
- **The indicators**, month by month: time to close checks (median and 9th
  decile), maintenance done on time (judged against today's cycle), success of
  commands and deployments (expired or unanswered commands are counted
  separately, outside the rate). They are computed from the history already in
  the database, so limited by its retention: `COMMAND_RETENTION_DAYS` (365 days)
  and `SCHEDULE_RUN_RETENTION_DAYS` (180 days); the page warns when the
  requested period is longer.
- **Recurring faults**: "incident" interventions by model or by the computer's
  current room, relative to the number of computers in the fleet ("Per 100
  computers"); retired computers are counted separately.
- **The Excel report**: the page over the chosen period, in the console's
  language, downloaded on demand (no periodic sending).

Permissions: the page opens with read access to computers; each indicator also
requires read access to its source (checks, maintenance, commands, packages),
and faults require read access to interventions. Nothing to configure, no audit
action: the page only reads.

## Troubleshooting

| Symptom | Probable cause | Fix |
|---|---|---|
| HTTPS `curl` returns a `000` code | Untrusted self-signed certificate | `curl -k`, or import the Caddy root |
| The agent logs an x509 TLS error | Self-signed, which the agent's client refuses | Import the Caddy root into the computer's machine store (§ "Mode B"). On the production stack (mode C, fallen back to `tls internal`), it is the only fix: it has no HTTP port. With the dev override only (`docker-compose.dev.yml`), you can instead target the direct HTTP port `http://...:8800` **with** `AllowInsecureHTTP` = 1 (registry) or `--allow-insecure-http` on `init-config`; this port is only published on `127.0.0.1` unless `TIAI_DEV_BACKEND_BIND=0.0.0.0` is set in the `.env` (§ "Mode A") |
| The computer does not appear (or no longer appears) in the console, yet the `TiaiAgent` service is "Running"; `agent.log` repeats `agent: cannot run yet (api_base_url "http://..." is http://: …)` every 1 to 15 minutes | Agent released after v1.1.0: an `http://` URL is refused unless explicitly declared. The service does not stop, it waits for a usable configuration without contacting the server (the `run` command in the foreground, however, stops on this error) | Switch to `https://`, or set `AllowInsecureHTTP` = 1 (registry) / `allow_insecure_http: true` (YAML) knowingly (see § "Registry override (GPO)"). The agent starts again at the next attempt, without a restart |
| Since a change to the GPO's parameters, no computer is installed or updated; `deploy.log` has no new line | The script on the share does not know a parameter added to the GPO (`-AllowInsecureHttp` with an earlier script), or a value outside those it accepts (`1` instead of `true`): PowerShell rejects the line before the script's first statement | Copy to the share the `Install-TiaiAgent.ps1` of the target release (it is not among its files: take it from the repository, `deploy/gpo/`), **then** change the parameters; see [deploy/gpo/README.en.md](deploy/gpo/README.en.md) |
| The agent fails on `http://<server>` (port 80, without `:8800`), 301 response | Caddy redirects `http://` to `https://`, and the agent follows no redirect | Target `https://<TIAI_SERVER_NAME>` directly |
| `https://<ip>` does not answer / wrong certificate | The Caddy site is bound to a host name; `http://<ip>` redirects, `https://<ip>` has no certificate | Type the name (`TIAI_SERVER_NAME`, or a declared alias), resolved by DNS or the `hosts` file |
| The short name (`http://tiai`) gives a blank page or an error, the full name works | Stack older than the redirection of other hosts, or short name not resolved | Update the stack; check `nslookup tiai` from a computer; for `https://tiai`, declare the alias in `TIAI_SERVER_ALIASES` and put it in the certificate's SANs |
| The console loops on redirects (*too many redirects*) on a Docker host behind a proxy | Compose injects the proxy from `~/.docker/config.json` into the containers, and an earlier version of Caddy used it to reach backend and frontend | Update the stack (see § "Docker host behind a proxy"); `config.json` can stay in place |
| The browser forces HTTPS and refuses HTTP | HSTS cache from an earlier access with the production Caddyfile | Purge HSTS for this host name, or use another name for testing |
| CORS error in the console | Origin missing from `BACKEND_CORS_ORIGINS` | Add the origin in `.env`, or go through Caddy |
| `413` on a request from the agent or the console | Request body over 8 MB, refused by Caddy (`request_body` in the Caddyfile) | No legitimate upload comes close: look for the faulty agent in Caddy's logs |
| `docker compose ps` shows `unhealthy` | See § "Health and logs" | `docker compose logs <service>`; for the backend, check that `db` is healthy |
| The backend refuses to start, message "`changeme` placeholder" | `ENVIRONMENT` ≠ `local` with example secrets | Fill in the real secrets, or use the dev override |
| Caddy does not start in mode C | `deploy/certs/tiai.crt` or `.key` missing | Drop in the certificate, or change the `tls` line to `tls internal` |
| `401 auth.enrollment_secret.invalid` at enrolment | Agent secret ≠ server `ENROLLMENT_SECRET` | Align YAML/registry with the server's `.env` |
| `agent.log` shows `panic: reflect: call of reflect.Value.Uint on int32 Value` about 4 min after startup, then the service restarts (or stays stopped on an earlier agent) | The first inventory collection crashed the WMI library on `Win32_SystemEnclosure.ChassisTypes` (array delivered as int32, read as uint16). Root cause of both original symptoms: no inventory was reported, and the service died across the whole fleet | Fixed (v0.0.9); any panic in the library is also caught and returned as an error for the class concerned |
| The `TiaiAgent` service is stopped, with no message, though startup is *Automatic* | The process stopped (unreadable configuration, WMI not yet ready at startup…) and the old recovery actions — "restart, restart, nothing" — were exhausted | `tiai-agent repair` (or the GPO script at the next startup); from this version on the service retries by itself and the SCM restarts it indefinitely. Cause: `agent.log` |
| `agent.log` repeats `tick failed ... Proxy Authentication Required` (or `407`), no computer enrols | The computer pushes `HTTPS_PROXY` as a system variable and the agent, older than `proxy_url`, followed it; the exclusions in the Windows proxy settings do not apply to it | Update the agent: it now connects directly by default. On an earlier agent, set `NO_PROXY=<server host>` as a system variable and restart the service |
| A computer's page stays without hardware or software | The inventory is read but the heartbeat carrying it does not get through | Look for `the heartbeat carrying the inventory failed` in `agent.log`: this heartbeat's budget has been raised to 2 min, a remaining failure comes from the server (or a proxy) |
| A computer shown as off while it is on, `agent.log` stops after `identity`, service still *Running* | A WMI query that never returns held the library's global lock: all heartbeats blocked behind it, with no error or log line | Fixed: WMI read bounded to 90 s, then skipped until it has returned; the computer remains reachable and restartable from the console. The log names the faulty class |
| A computer appears twice, one of the two silent | SMBIOS UUID unreadable at startup (WMI not yet ready): the agent had started again with a fallback identity | Delete the ghost page; the read is now retried before any fallback, and the fallback is logged |
