# Tia'i — Backend

*Version française : [README.md](README.md)*

FastAPI API (async) + worker (a single asyncio loop: e-mail outbox and periodic
tasks). "Features" architecture (inspired by `fastapi-ecommerce`),
SQLModel on PostgreSQL (psycopg 3), Alembic migrations. All state goes through
Postgres — pending commands, e-mails to send — there is no Redis and no external
task queue.

## Layout

```
app/
  core/        config, db, security (tokens), worker (outbox + periodic tasks)
  api/         deps + routes (agent, machines, health)
  features/    machine/ threat/ command/ notification/ (models + logic)
               user/ (accounts, groups, permissions) auth_session/ (console sessions)
               room/ (buildings, rooms, directory)
               intervention/ check/ maintenance/ setting/ (fleet operations)
               usage/ (hours switched on per computer, counted from heartbeats)
  alembic/     migrations
  scripts/     entrypoint.sh (api | worker | migrate)
```

## Local development

Dependencies managed by [**uv**](https://docs.astral.sh/uv/) (`pyproject.toml` + `uv.lock`).

```bash
uv sync                                         # creates .venv and installs deps + dev group
cp ../deploy/.env.example .env                  # adjust POSTGRES_SERVER=localhost, etc.
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

`/health` answers at the root; the versioned API is under `/api/v1`.

## Tests

```bash
uv run pytest                # unit tests (security, permissions, fingerprint)
# API tests (enroll/heartbeat): require a test Postgres database
TIAI_TEST_DATABASE_URL=postgresql+psycopg://tiai:tiai@localhost:5432/tiai_test uv run pytest
```

Adding a dependency: `uv add <pkg>` (or `uv add --dev <pkg>` for the dev group).

## Endpoints

**Agent** (auth: enrolment secret, then a per-computer token)
- `POST /api/v1/agent/enroll` — `X-Enrollment-Secret` header, returns the computer's token.
  A `machine_uuid` that already holds a valid token gets a 403
  `machine.enrollment.approval_required`: the request waits for
  `POST /api/v1/machines/{id}/allow-reenroll` from the console. Exception:
  the lost enrolment response, when the issued token has not yet been used for
  any request (`DEPLOYMENT.en.md` § "One single exception: the lost enrolment
  response").
- `POST /api/v1/agent/heartbeat` — `Authorization: Bearer <token>`, returns pending commands, and `new_token` when the token is due for renewal (see *Agent token rotation*).
- `POST /api/v1/agent/commands/{id}/result` — execution result.

**Console** (auth: user JWT backed by a server-side session, see *Console sessions*)
- `POST /api/v1/auth/login` — e-mail + password (OAuth2 password): opens a session, returns the access token and sets the session token in a cookie.
  After 5 failures less than 15 min apart, the account is locked for 15 min for the addresses that failed (for all but its usual addresses if the attempts come from 10 or more addresses); 20 failures, even spread out, within 24 h lock it for 24 h for the addresses that failed during that window (same 10-address rule), and a successful login does not lift this lock; the response remains the 401 `auth.credentials.invalid` (see *Account lockout* in `DEPLOYMENT.en.md`).
- `POST /api/v1/auth/refresh` — exchanges the cookie for a new access token (and a new cookie); `POST /api/v1/auth/logout` closes the current session.
- `GET /api/v1/auth/sessions`, `DELETE /api/v1/auth/sessions/{id}` — the account's open sessions, and closing one of them (audit `auth.session_revoked`).
- `GET  /api/v1/auth/me` — current user, their groups and their permissions.
- `GET/POST/PATCH/DELETE /api/v1/groups` — groups and their permissions (permission `user:read` / `user:write`); `GET /api/v1/groups/permissions` lists the catalogue.
- `GET /api/v1/maintenance/due?owner=me|none|<id>`, `POST /api/v1/maintenance`, `GET /api/v1/maintenance[/{id}]`, `GET/PATCH /api/v1/rooms/{id}/maintenance`, `GET/PATCH /api/v1/machines/{id}/maintenance` — maintenance: what is due per room and per owner, recording a session (overall note + per-computer note, a "maintenance" line in each computer's log, cycle restarted), cycle and owner per room and per computer (permission `maintenance:read` / `maintenance:write`). Resolution has three levels, computer › room › fleet (`features/maintenance/policy.py`), in Python for responses and in SQL for the `maintenance_state` filter, the `maintenance_due_at` sort and the dashboard counters.
- `GET/PATCH /api/v1/settings` — the fleet defaults (cycle, owner, "due soon" window; usage window and thresholds), `app_settings` table, permission `settings:read` / `settings:write` (administrators only by default).
- `POST /api/v1/machines/{id}/check`, `GET /api/v1/checks?open&assigned_to=me|none|<id>`, `PATCH /api/v1/checks/{id}`, `POST /api/v1/checks/{id}/close`, `POST /api/v1/checks/bulk`, `GET /api/v1/checks/assignable-users` — checks requested on a computer, assignable to an account, only one open per computer, closed with a note that is written to the log (permission `check:read` / `check:write`). The computer list can be filtered by `check_open`.
- `GET/POST /api/v1/machines/{id}/interventions`, `PATCH/DELETE /api/v1/interventions/{id}` — a computer's log: failure, software installation, upgrade, maintenance, check, other (permission `intervention:read` / `intervention:write`). Can be backdated; deletions and edits by someone other than the author are recorded in the audit log; merging duplicates moves the log to the computer that is kept.
- `GET/POST/PATCH/DELETE /api/v1/buildings` and `/api/v1/rooms` — buildings and rooms (permission `room:read` / `room:write`); `POST /api/v1/rooms/{id}/machines` and `POST /api/v1/rooms/unassign` move computers. The computer list can be filtered by `room_id`, `building_id`, `without_room`, `location_mismatch` and sorted by `building` / `room`. With `ROOM_SOURCE=ad_ou` or `ad_location`, the `directory` block of the inventory places computers automatically (`features/room/crud.py`, `place_from_directory`), manual assignment answers `room.placement.locked`, and `POST /api/v1/rooms/sync-directory` reclassifies the fleet from the stored readings; `GET /api/v1/rooms/config` reports the mode.
- `GET  /api/v1/machines` / `GET /api/v1/machines/{id}` — read (permission `machine:read`). The list carries each computer's hours switched on (`usage_hours`), can be filtered by `usage_hours_below` / `usage_hours_above` over `usage_days` days and sorted by `usage_hours`.
- `GET /api/v1/machines/{id}/usage?days=28&tz=<IANA>` — a computer's hours switched on, day by day in the requested time zone (permission `machine:read`).
- `POST /api/v1/commands` — queues one command per computer (permission `command:execute`, plus `risky_command:execute` for risky types).
  Optional field `ttl_minutes` (bounded to 1 min → 30 d); when omitted, the deployment
  decides via `COMMAND_DEFAULT_TTL_MINUTES` (**60** by default). Beyond that, a
  command never delivered is stale — see *Command lifecycle*.
- `POST /api/v1/machines/wake` — Wake-on-LAN wake (permission `command:execute`).
  The only action the **server** performs itself: the target computer is off,
  it has no agent to hand it to. The magic packet is broadcast on the
  computer's subnet ([features/wol/](app/features/wol/)) and the attempt is
  recorded in the command history, closed straight away — it is never
  offered to an agent. Response computer by computer: a computer with no known MAC is one
  failure among others, not an HTTP error.

## Command lifecycle

A command is born `pending` and follows a one-way path
([models.py](app/features/command/models.py)):

| Status | Written by | Meaning |
|---|---|---|
| `pending` | server | queued, not yet handed to an agent |
| `delivered` | server | handed over on a heartbeat; the agent now owns it |
| `running` | agent | long-running command (`sfc`, `dism`, `chkdsk`) reporting that it has started |
| `succeeded` / `failed` | agent | final verdict |
| `expired` | server | never delivered within its time limit |

An agent can only post `running`, `succeeded` or `failed`: an agent that
could write `pending` or `expired` would rewrite the queue it is only
supposed to drain. `succeeded`, `failed` and `expired` are **terminal** — a `running`
that arrives late does not reopen a closed command.

### Expiry

`expires_at` is fixed at creation: `utcnow() + ttl_minutes`, the latter
falling back to `COMMAND_DEFAULT_TTL_MINUTES` (**60 min**) when the request does not
carry it. It comes into play in three places:

- **Delivery** — a heartbeat is only handed the commands still
  within their time limit ([agent.py](app/api/routes/agent.py)). A computer switched back on after
  three weeks does not run the scan requested in the meantime.
- **Sweep** — the worker moves overdue `pending` commands to `expired` every
  5 min ([worker.py](app/core/worker.py)); creating and tracking commands
  trigger the same sweep along the way, so that the console never shows
  a dead `pending`.
- **Deduplication** — an overdue command no longer blocks queuing the same
  type on that computer (`machines_with_open_command`).

**Only `pending` commands go stale.** Once delivered, the command belongs
to the agent and its verdict is authoritative: a command handed to an agent that never
came back stays `delivered` in the history — this is the expected
behaviour, not a forgotten row. Moving it to `expired` would say "never
delivered", which is false, and if the agent eventually answers — a computer
switched back on after weeks replays its local queue of results — its verdict
is written on the original row. Past its time limit, it simply stops
locking its type on that computer. That does not mean it is kept *indefinitely*
either: see *Retention* below.

### Retention

The history does not grow forever: every morning (08:00 UTC,
[worker.py](app/core/worker.py)) the worker purges **finished** commands — `succeeded`,
`failed`, `expired` — and `delivered` commands left without a result, whose last
event (verdict, failing that delivery, failing that creation) is older than
`COMMAND_RETENTION_DAYS` (**365** by default, `0` = keep). An orphaned `delivered`
command is therefore only kept for the retention period: beyond it, the verdict
it was waiting for will no longer come. A `pending` or `running` command is
**never** purged, whatever its age: the former is still due (the
sweep will expire it), the latter is a command an agent said it was running.

The same slot purges the audit log beyond `AUDIT_RETENTION_DAYS`
(**730**, `0` = keep) and password reset tokens that
expired or were used more than a day ago
([password_reset_retention.py](app/features/password_reset_retention.py)).
Like the outbox and usage counter purges, each one deletes
by age, never by content.

## Auditing bulk actions

A command on a single computer is tracked by its row (`created_by`). A
command targeting a **set** — the whole fleet, a domain, a location, a
status, or several listed computers — also writes a `command.bulk` entry
to the audit log, in the same transaction: type, target as
requested, number created, number skipped (already in progress), time to live applied.
It is the only trace of a filter that matched nothing and of skipped computers,
which have no row. Waking several computers with Wake-on-LAN likewise writes
`machine.wake_bulk` (targeted computers, wakes sent or handed off, failures, relay mode).

## Agent token rotation

A computer's token is renewed every `AGENT_TOKEN_ROTATE_DAYS` days
(**30**, `0` = never), without ever cutting off the agent
([token_rotation.py](app/features/machine/token_rotation.py)):

1. a heartbeat authenticated with the current token, from an agent that advertises
   `supports_token_rotation`, receives `new_token` once the age is reached; the
   server keeps only its hash, in `pending_token_hash`. The current token
   remains valid;
2. as long as the agent comes back with the current token (lost response, unable
   to write on the computer), each heartbeat offers it a **new** one,
   which replaces the previous one: a token nobody received does not remain
   valid;
3. the first request — whatever the agent endpoint — carrying the
   offered token promotes it: it becomes the current token, the old one is refused from
   then on, `token_issued_at` restarts. The promotion is logged (`app.security`), not
   audited: it is machine traffic, once a month per computer.

An agent that does not advertise the capability (older version) is never
offered anything. Revocation, "allow re-enrollment" and re-enrollment
clear a pending offered token. Migration `0025` dates all
existing tokens to when it ran, so that the whole fleet does not rotate on the same
morning.

## Fleet operations: rooms, checks, maintenance, log

Four workstreams delivered together (see `dev/plan-salles-maintenance-interventions.md` (in French)),
migrations `0016` to `0021`, each with its own permission resource:

| Object | Tables | What it holds |
|---|---|---|
| Buildings and rooms (`room`) | `buildings`, `rooms`, `machines.room_id` | A building carries the location (the site the agent reports), a room inherits it. A computer whose agent names a different site from its room is **flagged** (`location_mismatch`), never refused. `ROOM_SOURCE` makes the directory place computers (OU or Location attribute, read by the agent along with the inventory) instead of the console. |
| Log (`intervention`) | `interventions` | Every human intervention on a computer, as a timeline; closed checks and maintenance sessions write their line there (`check_id`, `maintenance_id`). |
| Checks (`check`) | `machine_checks` | "Go and look at this computer": instructions, assignee, only one open per computer (partial index), closed with a dated note. |
| Maintenance (`maintenance`, `settings`) | `maintenances`, `app_settings`, `*.maintenance_cycle_days`, `*.maintenance_owner_id`, `machines.last_maintenance_at` | Cycle and owner resolved computer › room › fleet (`features/maintenance/policy.py`, in Python for responses and in SQL for filters and counters); one session = one visit, one log line per computer done, the cycle restarted. |

The three built-in groups receive the permissions for these resources through the
migrations that create them; administrators implicitly have everything.

## Computer usage

Delivered according to `dev/plan-utilisation-postes.md`, migration `0023`. No
change to the agent: each heartbeat credits the gap since the
previous one when it is shorter than `OFFLINE_AFTER_SECONDS`, the same rule
as the "on" indicator (`features/usage/accounting.py`).

| Piece | Where | What it does |
|---|---|---|
| Counters | `machine_uptime_hourly` | Seconds switched on per computer and per UTC hour, capped at 3,600; added by an upsert on each heartbeat, merged with duplicates, purged beyond `USAGE_RETENTION_DAYS`. |
| Reading | `features/usage/crud.py` | A window of N days covers the N × 24 full hours before the current hour, plus the current one. The same bound serves the list, its filter and its sort, the export and the dashboard; a computer enrolled during the window is never "rarely used". |
| Settings | `app_settings` (`usage.*`) | Window and thresholds, with the `USAGE_*` variables as initial values (`setting/crud.py`, `usage_policy`). |

## Console sessions

Migration `0024`, [features/auth_session/](app/features/auth_session/). A
login creates an `auth_sessions` row; the access token (JWT, `type=access`,
`sid` = the session, `ACCESS_TOKEN_EXPIRE_MINUTES`) is only accepted while
that row is open — a primary-key lookup, joined to the account, on
every request ([deps.py](app/api/deps.py)). The session token
(`<id>.<secret>`, only its SHA-256 is stored) travels in the
`tiai_refresh` cookie (`HttpOnly`, `SameSite=Strict`, `Path=/api/v1/auth`, `Secure`
outside `local`):

| Event | Effect |
|---|---|
| `POST /auth/refresh` with the current token | new access token, new session token; expiry pushed back by `REFRESH_TOKEN_EXPIRE_DAYS`, capped at `created_at + SESSION_MAX_DAYS` |
| … with the previous token, within 30 s | two tabs refreshed at the same time: access token, cookie left as is |
| … with an already exchanged token, after that | presumed theft: the session is revoked for both holders, `presumed theft` line in the `app.security` log |
| password change / reset, deactivation | all of the account's sessions revoked, in the same transaction |
| account deletion | sessions deleted (`ON DELETE CASCADE`) |

`crud.purge_expired_sessions` deletes expired or revoked sessions
(they no longer authorise anything); it is meant for the worker's daily
cleanup. `password_changed_at` remains a second line of defense: a token issued before a
password change is refused whatever its session.

Logging in costs one bcrypt check in every case — against a dummy
hash for an unknown address or a deactivated account —, and addresses
are compared and stored in lowercase (unique index on `lower(email)`).

## Users, groups & permissions

Operators log in with a **JWT** (e-mail + password, bcrypt hash). What
an account can do is the **union of its groups' permissions**
([models.py](app/features/user/models.py): `groups`, `group_permissions`,
`user_groups`). A group is a named set of `resource:action`
permissions, composed from the console (`/groups`). Three groups are
built in and created by migration `0016`, then by
[seed_admin.py](app/scripts/seed_admin.py) on each startup if they are missing:

| Built-in group | Key | Default permissions |
|---|---|---|
| Administrators | `admin` | **all**, implicitly — including those of future resources; cannot be modified |
| Read only | `readonly` | `machine:read`, `threat:read`, `command:read`, `room:read`, `intervention:read`, `check:read`, `maintenance:read` |
| Technicians | `technician` | read only + `command:execute` + `risky_command:execute` + `intervention:write` + `check:write` + `maintenance:write` |

Built-in groups can be renamed and, except for administrators, modified
like the others; they cannot be deleted. No change may leave
the console without an active account holding `user:write` (error `user.lockout`), and
nobody modifies their own groups.

**No escalation** (`permissions.escalation`, error `auth.permission.escalation`,
403): an account that is not an administrator only grants what it holds.
It only composes a group from its own permissions, neither modifies nor
deletes a group that grants more — the Administrators group first and
foremost —, only places an account (creation or modification) in groups
that do not exceed its own permissions, and does not touch — modification, deactivation,
deletion, password reset — an account more powerful than
itself. The Administrators group is out of reach even for an account that
held the entire catalogue: it also grants future permissions.
Every refusal is logged (`app.security`, "privilege escalation refused").

Authorisation goes through `(resource, action)` permissions
([permissions.py](app/features/user/permissions.py)): routes ask for a
capability via `require_permission(Resource.X, Action.Y)`, never a hard-coded
group test. The catalogue (`PERMISSION_CATALOGUE`) is what the console's grid
offers; a permission outside the catalogue is refused on write.

Commands are split in two: `command:execute` opens `POST /commands`
and Wake-on-LAN wake; the types in `RISKY_COMMAND_TYPES`
([command/models.py](app/features/command/models.py) — restart, shutdown,
update installation, Windows Update reset, DISM
repairs, spooler reset) additionally require `risky_command:execute`,
checked in the route since the type is in the body.

The first admin is created at startup from `FIRST_ADMIN_EMAIL` /
`FIRST_ADMIN_PASSWORD` (script [seed_admin.py](app/scripts/seed_admin.py)).
