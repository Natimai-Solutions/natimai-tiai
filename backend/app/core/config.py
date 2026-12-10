import ipaddress
import os
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AnyUrl,
    BeforeValidator,
    Field,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_core import MultiHostUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_list(v: Any) -> list[str] | str:
    """Parse a comma-separated string into a list (env-friendly)."""
    if isinstance(v, str) and not v.startswith("["):
        return [i.strip() for i in v.split(",") if i.strip()]
    if isinstance(v, list | str):
        return v
    raise ValueError(v)


# Minimum lengths enforced outside `local`. SECRET_KEY signs every console JWT
# (HS256 wants 32 bytes of key); the enrollment secret only opens /agent/enroll,
# behind a rate limit, but is shared by the whole parc.
SECRET_MIN_LENGTHS = {
    "SECRET_KEY": 32,
    "ENROLLMENT_SECRET": 16,
    "ENROLLMENT_SECRET_PREVIOUS": 16,
}


# An address as the console accepts one (``app.api.fields.Email``, which
# reuses this): one @, a dotted domain, no spaces — special-use domains such
# as ``.local`` included.
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class Settings(BaseSettings):
    """Application settings, loaded from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore"
    )

    PROJECT_NAME: str = "Tia'i"
    # The language of the mail sent to an account that chose none — the test
    # e-mail included, for an administrator who chose none. The console
    # itself follows each account's choice, else its browser. French by
    # default: an installation that does not set it writes the mail it
    # always wrote.
    DEFAULT_LANGUAGE: Literal["fr", "en"] = "fr"
    API_V1_STR: str = "/api/v1"
    # Production unless told otherwise: a deploy `.env` that forgets this line
    # must get the secret guard below, not skip it. Dev and tests opt out
    # explicitly (docker-compose.dev.yml, tests/conftest.py).
    ENVIRONMENT: Literal["local", "staging", "production"] = "production"
    SECRET_KEY: str = "changeme"
    # The key the second factors' secrets are sealed with (C7). Empty: derived
    # from SECRET_KEY — then changing SECRET_KEY (« déconnecter tout le
    # monde ») also makes every second factor unreadable, and each account
    # falls back on its backup codes. Set it once and keep it.
    TOTP_ENCRYPTION_KEY: str = ""

    # --- Console auth (admin users) ---
    # A console login is a server-side session (``auth_sessions``) seen through
    # two tokens. The access token is a short JWT the console keeps in memory
    # and sends on every call: short, because it is the one a script injected
    # into the page could read, and because a stateless token cannot be taken
    # back — the session check in ``app.api.deps`` makes revocation immediate,
    # the lifetime only bounds what a stolen copy is worth.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, ge=1, le=24 * 60)
    # The refresh token lives in an HttpOnly cookie, out of the page's reach,
    # and buys a new access token. Each use pushes the session's end this far
    # ahead (sliding): an operator who opens the console every working day is
    # never asked to log in again by it.
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1, le=365)
    # ... except here: an absolute ceiling counted from the login, sliding or
    # not, so a session kept alive by a forgotten tab still ends one day and a
    # stolen refresh token cannot be milked forever.
    SESSION_MAX_DAYS: int = Field(default=30, ge=1, le=365)
    # First admin, seeded at startup if it does not exist yet.
    FIRST_ADMIN_EMAIL: str | None = None
    FIRST_ADMIN_PASSWORD: str | None = None
    # Minimum length for any password set through the API (console forms and
    # admin resets alike). Not applied to crud.create_user, used by seeding.
    PASSWORD_MIN_LENGTH: int = 12
    # Lifetime of a "forgot password" link, in minutes (5 minutes to a week).
    PASSWORD_RESET_EXPIRE_MINUTES: int = Field(default=60, ge=5, le=7 * 24 * 60)
    # The name the server is reached under — the Caddy site name, and the
    # certificate's CN/SAN. Shared with Caddy through deploy/.env; the backend
    # reads it only to derive the console URL below.
    TIAI_SERVER_NAME: str | None = None
    # Public console URL, used to build the links mailed to users (password
    # reset, a poste's fiche). Explicit when the console is reached under
    # something other than https://<TIAI_SERVER_NAME> — another port, a proxy
    # in front of Caddy; otherwise derived, see ``console_base_url``.
    # An http(s) URL when set (the empty string reads as unset).
    CONSOLE_BASE_URL: str | None = Field(
        default=None, pattern=r"^(|https?://[^\s/]+(/\S*)?)$"
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def console_base_url(self) -> str | None:
        """The console's public URL, without a trailing slash, or None.

        ``CONSOLE_BASE_URL`` when set; else ``https://<TIAI_SERVER_NAME>``,
        which is where the Compose stack serves the console. None only when
        neither is known — a bare backend outside the stack — and then no
        mail can carry a link.
        """
        if self.CONSOLE_BASE_URL:
            return self.CONSOLE_BASE_URL.rstrip("/")
        if self.TIAI_SERVER_NAME:
            return f"https://{self.TIAI_SERVER_NAME.strip().rstrip('/')}"
        return None

    # --- Agent enrollment ---
    # Shared secret deployed by GPO; only authorizes POST /agent/enroll.
    ENROLLMENT_SECRET: str = "changeme-enrollment-secret"
    # The secret being retired, still accepted while the GPO pushes the new one
    # (both are valid at once; unset it once every poste has the new value).
    ENROLLMENT_SECRET_PREVIOUS: str | None = None
    # A machine_uuid that already holds a live token cannot get a new one with
    # the fleet secret alone: the request waits for an administrator. Without
    # this, anyone holding the secret — readable on every poste — could take
    # over any poste's identity and feed the console its state. Turn off only
    # on a parc that re-images often and accepts that risk.
    ENROLLMENT_REENROLL_REQUIRES_APPROVAL: bool = True
    # Age, in days, past which a poste's token is renewed on its next
    # heartbeat — only for an agent that announces it can store a new one
    # (``supports_token_rotation``); an older agent keeps its token for life.
    # A token copied off a poste (a disk image, a backup of ProgramData) then
    # stops working within this many days without anyone revoking it. 0 turns
    # rotation off. See ``features/machine/token_rotation.py``.
    AGENT_TOKEN_ROTATE_DAYS: int = Field(default=30, ge=0, le=3650)

    # --- Remote commands ---
    # How long a queued command stays valid when the request does not carry its
    # own ``ttl_minutes``. Past it, a command *still pending* is expired: it is
    # never handed to an agent again, so a poste powered back on weeks later does
    # not run what was asked of it in the meantime. An hour is ample for a poste
    # that is on — the agent beats every 60 s; raise it on a parc whose postes
    # are only on intermittently, lower it where a command is worth nothing
    # outside the moment it was queued. Only PENDING commands are swept: once
    # delivered, the command belongs to the agent.
    #
    # Bounded like the request field (1 min → 30 d), and here rather than on the
    # route so that a mistyped `.env` refuses to boot instead of failing every
    # queueing call.
    COMMAND_DEFAULT_TTL_MINUTES: int = Field(default=60, ge=1, le=60 * 24 * 30)
    # How long a command handed to an agent may go without a verdict before
    # the worker closes it as failed (« sans réponse du poste »): an agent
    # stopped, updated or switched off mid-command, or an older agent that
    # dropped it. The server never hands a command out twice — a reboot
    # replayed after a restart would loop — so this is what ends it. From the
    # start of the command when the agent announced one, else its delivery. A
    # verdict arriving later still wins.
    COMMAND_UNANSWERED_HOURS: int = Field(default=24, ge=1, le=24 * 30)
    # How long the command history is kept, in days, before the daily purge
    # drops it. Only rows that are over: succeeded, failed, expired — and
    # delivered ones that never got a result, whose agent has had the whole
    # window to answer. Pending and running rows are never purged, whatever
    # their age. 0 keeps the history forever.
    COMMAND_RETENTION_DAYS: int = Field(default=365, ge=0, le=3650)

    # --- Audit log ---
    # How long audit entries are kept, in days. Two years by default: long
    # enough to answer "who revoked this poste last school year", short enough
    # that the table does not grow for the life of the deployment. 0 keeps
    # every entry forever — for a deployment whose policy requires it.
    AUDIT_RETENTION_DAYS: int = Field(default=730, ge=0, le=3650)

    # --- Rate limiting ---
    # Escape hatch, not a tuning knob: the per-endpoint budgets live with the
    # limiters (app.core.ratelimit). Off only for a deployment whose operators
    # all arrive from one shared address (VPN, proxy) and lock each other out.
    # It does not turn off the account lock below.
    RATE_LIMIT_ENABLED: bool = True
    # Failed logins (each within LOGIN_LOCKOUT_MINUTES of the previous one)
    # before an account is locked, and for how long. The lock shuts out the
    # addresses that failed on the account (app.features.user.addresses).
    LOGIN_MAX_FAILED_ATTEMPTS: int = Field(default=5, ge=1, le=100)
    LOGIN_LOCKOUT_MINUTES: int = Field(default=15, ge=1, le=24 * 60)
    # Once this many distinct addresses have failed on one account within
    # LOGIN_LOCKOUT_MINUTES, its lock shuts out every address but those that
    # opened the account within LOGIN_KNOWN_ADDRESS_DAYS (audit S03).
    LOGIN_SIEGE_ADDRESSES: int = Field(default=10, ge=2, le=1000)
    LOGIN_KNOWN_ADDRESS_DAYS: int = Field(default=30, ge=1, le=365)
    # Slow guessing (audit T06): failures spaced more than
    # LOGIN_LOCKOUT_MINUTES apart never add up to the lock above — four
    # guesses a quarter of an hour, forever. This many failures within
    # LOGIN_SLOW_WINDOW_HOURS of the first one set a second lock for that
    # many hours, which shuts out the addresses that failed since the first
    # (and, past LOGIN_SIEGE_ADDRESSES of them, all but the usual ones).
    # Left unset, each follows the quick value it must stay beyond
    # (``_account_limits_hold_together``): four times the attempts, twice
    # the duration, never below the default written here.
    LOGIN_SLOW_MAX_FAILED_ATTEMPTS: int = Field(default=20, ge=2, le=1000)
    LOGIN_SLOW_WINDOW_HOURS: int = Field(default=24, ge=1, le=24 * 7)
    # --- Sign-in through the directory: OpenID Connect (C7) ---
    # Off by default. Entra ID first: OIDC_ISSUER is then
    # https://login.microsoftonline.com/<tenant id>/v2.0 — a tenant, never
    # « common » or « organizations », whose tokens any tenant could mint.
    OIDC_ENABLED: bool = False
    OIDC_ISSUER: str = ""
    OIDC_CLIENT_ID: str = ""
    OIDC_CLIENT_SECRET: str = ""
    # The label of the login page's button: « Se connecter avec Microsoft ».
    OIDC_LABEL: str = "Microsoft"
    # Where the provider sends the browser back. Empty: derived from the
    # console URL (``console_base_url``) + /api/v1/auth/oidc/callback — the
    # value to register on the provider's side, exactly.
    OIDC_REDIRECT_URI: str = ""
    # The claim carrying the directory groups (Entra: « groups », object ids).
    OIDC_GROUPS_CLAIM: str = "groups"
    # Outbound proxy for the calls to the provider (discovery, keys, token),
    # as MAILGUN_PROXY_URL is for Mailgun alone.
    OIDC_PROXY_URL: str | None = None
    OIDC_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)

    # --- Outbound webhooks (C8) ---
    # Hosts a webhook may reach although they resolve to an internal address
    # (an in-house Mattermost), and the only ones http:// is accepted for.
    # Exact host names, comma-separated. Everything else must be public and
    # https: a webhook makes the server send requests where it is told.
    WEBHOOK_ALLOWED_HOSTS: Annotated[list[str] | str, BeforeValidator(parse_list)] = []
    # Outbound proxy for the webhook calls alone, as MAILGUN_PROXY_URL is.
    WEBHOOK_PROXY_URL: str | None = None
    WEBHOOK_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)
    # Attempts before a delivery is given up: 1 min doubling to 1 h between
    # two, so about a day in all at 30 (about two hours at 8).
    WEBHOOK_MAX_ATTEMPTS: int = Field(default=30, ge=1, le=100)
    # How long delivered or abandoned deliveries are kept, as history.
    WEBHOOK_DELIVERY_RETENTION_DAYS: int = Field(default=30, ge=1)

    # Second factor (C7): codes wrong in a row, on any challenge, before the
    # account's second factor is locked for LOGIN_LOCKOUT_MINUTES. Counted
    # per account: a new password login gives a new challenge, not a new
    # budget against the 10^6 codes.
    SECOND_FACTOR_MAX_FAILED_ATTEMPTS: int = Field(default=5, ge=1, le=100)
    # How long the step between the password and the code may take.
    SECOND_FACTOR_CHALLENGE_MINUTES: int = Field(default=5, ge=1, le=30)
    # « Mot de passe oublié » (audit S14, T34): counted per account *and*
    # requesting address — no new mail within this many minutes of the last
    # one asked from that address, at most this many links alive from it — so
    # a third party spending their own budget leaves the owner's whole.
    # A request never voids a link still valid.
    PASSWORD_RESET_COOLDOWN_MINUTES: int = Field(default=5, ge=0, le=60)
    PASSWORD_RESET_MAX_LIVE_LINKS: int = Field(default=3, ge=1, le=10)
    # ... and, whatever the addresses, at most this many links alive for one
    # account: the inbox is not flooded from a botnet. A request from one of
    # the account's usual addresses (LOGIN_KNOWN_ADDRESS_DAYS) is held to its
    # own budget only.
    PASSWORD_RESET_ACCOUNT_MAX_LIVE_LINKS: int = Field(default=10, ge=1, le=100)
    # Heartbeats one poste may send per minute (429 beyond). The agent sends
    # one per heartbeat_interval_seconds (60 by default), plus one at a
    # restart (audit S21).
    AGENT_HEARTBEAT_MAX_PER_MINUTE: int = Field(default=12, ge=2, le=600)
    # New software catalogue entries one poste may create per 24 hours. Below
    # 2,000 (the most one inventory carries), a poste's first inventory may
    # take more than a day to be complete on a fresh catalogue (audit S21).
    SOFTWARE_NEW_ENTRIES_PER_DAY: int = Field(default=2000, ge=100, le=1_000_000)
    # New software catalogue entries all postes together may create per 24
    # hours. The per-poste budget does not bound postes forged with the
    # enrollment secret, each with a budget of its own; this one does. A poste
    # is granted the smaller of what is left of its own budget and of this.
    SOFTWARE_NEW_ENTRIES_PER_DAY_FLEET: int = Field(
        default=50_000, ge=1000, le=10_000_000
    )

    # --- CORS ---
    BACKEND_CORS_ORIGINS: Annotated[
        list[AnyUrl] | str, BeforeValidator(parse_list)
    ] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def refresh_cookie_secure(self) -> bool:
        """Whether the refresh cookie carries ``Secure``.

        Everywhere but ``local``: outside it the console is only ever served
        through Caddy over HTTPS, and a refresh token must never cross the
        network in clear. ``local`` is the Quasar dev server on plain HTTP,
        where a ``Secure`` cookie would simply never be stored.
        """
        return self.ENVIRONMENT != "local"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def all_cors_origins(self) -> list[str]:
        """All allowed CORS origins."""
        return [str(o).rstrip("/") for o in self.BACKEND_CORS_ORIGINS]

    # --- PostgreSQL ---
    POSTGRES_SERVER: str = "db"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "tiai"
    POSTGRES_PASSWORD: str = ""
    POSTGRES_DB: str = "tiai"

    # Async connection pool (psycopg 3). Load is light (~1–3 req/s for 1000
    # endpoints, plan §2.2) but the backend and the worker share Postgres, so
    # the pool is tunable per deployment.
    POSTGRES_POOL_SIZE: int = Field(default=20, ge=1)
    POSTGRES_MAX_OVERFLOW: int = Field(default=10, ge=0)
    POSTGRES_POOL_TIMEOUT: int = 30

    @computed_field  # type: ignore[prop-decorator]
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        """Async SQLAlchemy DSN (psycopg 3)."""
        return str(
            MultiHostUrl.build(
                scheme="postgresql+psycopg",
                username=self.POSTGRES_USER,
                password=self.POSTGRES_PASSWORD,
                host=self.POSTGRES_SERVER,
                port=self.POSTGRES_PORT,
                path=self.POSTGRES_DB,
            )
        )

    # --- Outgoing e-mail ---
    # Who receives what is not configured here: it is a per-account setting read
    # from the ``users`` table (``EmailPreference``). These say how mail leaves,
    # never to whom.
    #
    # Two ways out, chosen by EMAIL_PROVIDER: the Mailgun HTTP API (the
    # historical channel, and the default so existing deployments keep
    # working untouched) or a plain SMTP server — an establishment's own relay,
    # a Microsoft 365 / Google Workspace account, any provider with an SMTP
    # endpoint. Whichever is chosen, mail is "enabled" only once that provider
    # has what it needs (``alerts_enabled``); the other provider's variables
    # are then simply ignored.
    #
    # All of these but the Mailgun proxy and timeout are *initial* values: the
    # page Paramètres can store its own, field by field, and a stored value
    # wins (``app.features.setting.email_policy``). Every sender reads that
    # resolved policy, never these fields directly — ``alerts_enabled`` and its
    # siblings below describe the environment alone.
    EMAIL_PROVIDER: Literal["mailgun", "smtp"] = "mailgun"
    # Sender shared by both providers. The MAILGUN_FROM_* names below still
    # work and take over when these are empty, so a deployment written before
    # SMTP existed does not have to be renamed.
    # Same shape check as the console's « Adresse d'expéditeur » (``api.fields.
    # Email``): a typo here would otherwise surface as every mail refused.
    EMAIL_FROM_EMAIL: str | None = Field(
        default=None, pattern=f"^(|{EMAIL_PATTERN.strip('^$')})$"
    )
    EMAIL_FROM_NAME: str | None = None

    # --- Mailgun ---
    MAILGUN_API_BASE_URL: str = "https://api.mailgun.net/v3"
    MAILGUN_DOMAIN: str | None = None
    MAILGUN_API_KEY: str | None = None
    MAILGUN_FROM_EMAIL: str | None = None
    MAILGUN_FROM_NAME: str | None = "Tia'i"
    MAILGUN_TIMEOUT_SECONDS: int = 10
    # Outbound HTTP proxy for the Mailgun client alone (e.g. "http://10.0.0.1:3128").
    # School networks often force outbound traffic through a proxy; a dedicated
    # variable keeps that detour scoped to this one client — the standard
    # HTTP_PROXY/HTTPS_PROXY names would be honoured by every process handed the
    # environment, Caddy included, which must keep talking to its upstreams
    # directly.
    MAILGUN_PROXY_URL: str | None = None

    # --- SMTP ---
    # Empty host = SMTP is not configured (and, with EMAIL_PROVIDER=smtp, no
    # mail leaves the console). Port 587 + STARTTLS is what most providers
    # expect today; "tls" is implicit TLS on 465; "none" is for a relay on the
    # local network that speaks plain SMTP on 25 and authenticates by source
    # address. Credentials are optional for the same reason.
    SMTP_HOST: str | None = None
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_SECURITY: Literal["starttls", "tls", "none"] = "starttls"
    # Off only for an internal relay presenting a certificate the container
    # cannot verify (self-signed, private CA not mounted). Credentials still
    # travel encrypted; what is lost is the proof of who is at the other end.
    SMTP_VERIFY_TLS: bool = True
    # The console's bounds for the same field (``email_policy.TIMEOUT_MIN``…).
    SMTP_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=120)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def email_from_email(self) -> str | None:
        """Sender address, whichever provider is in use."""
        return self.EMAIL_FROM_EMAIL or self.MAILGUN_FROM_EMAIL

    @computed_field  # type: ignore[prop-decorator]
    @property
    def email_from_name(self) -> str:
        """Sender display name, whichever provider is in use."""
        return self.EMAIL_FROM_NAME or self.MAILGUN_FROM_NAME or self.PROJECT_NAME

    @computed_field  # type: ignore[prop-decorator]
    @property
    def mailgun_configured(self) -> bool:
        """Whether the Mailgun provider has what it needs to send."""
        return bool(self.MAILGUN_DOMAIN and self.MAILGUN_API_KEY)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def smtp_configured(self) -> bool:
        """Whether the SMTP provider has what it needs to send."""
        return bool(self.SMTP_HOST and self.email_from_email)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def alerts_enabled(self) -> bool:
        """Whether the environment alone configures the selected provider."""
        if self.EMAIL_PROVIDER == "smtp":
            return self.smtp_configured
        return self.mailgun_configured

    # --- E-mail outbox ---
    # Every mail is a row in ``email_outbox`` before it is a Mailgun request or
    # an SMTP session;
    # the worker drains the table and retries failures with an exponential
    # backoff (1 min doubling to a 1 h ceiling). After this many attempts —
    # roughly 14 hours, enough to ride out a night-long proxy or mail-provider
    # outage — the row is marked abandoned and kept with its last error.
    EMAIL_MAX_ATTEMPTS: int = Field(default=20, ge=1)
    # How long sent and abandoned rows stay in the table before the daily purge
    # drops them. Pending rows are never purged: a mail still owed is not
    # clutter, whatever its age.
    EMAIL_OUTBOX_RETENTION_DAYS: int = Field(default=30, ge=0)

    # --- Notifications sent to console accounts ---
    # Hour (UTC) the daily digest goes out. The parc this console was built for
    # sits at UTC-10, where 18:00 UTC is 08:00 local — a digest that lands with
    # the morning coffee rather than in the middle of the night. Move it to suit
    # the deployment: the job reads the fleet's current state, so the hour only
    # decides when someone is told, never what they are told.
    # Bounded, because the failure is silent: a daily job aimed at hour 25
    # never comes due on any day, so the digest would simply never run and
    # nothing would say why.
    DIGEST_HOUR_UTC: int = Field(default=18, ge=0, le=23)
    # A detection older than this never triggers an immediate alert. A poste
    # enrolling for the first time hands over Defender's *entire* detection
    # history in one heartbeat; without this, joining a machine to the parc
    # would mail out years-old threats as if they had just happened.
    THREAT_ALERT_MAX_AGE_HOURS: int = 24
    # How many machines or detections a single mail spells out before falling
    # back on "… et N autres". A digest is a nudge to open the console, not a
    # report to work from — and a fleet-wide outage must not send a mail with
    # three hundred lines in it.
    NOTIFICATION_MAX_ITEMS: int = Field(default=10, ge=1)

    # --- Defender freshness policy ---
    # A machine is "up to date" if signatures are younger than this many days.
    # Bounded like the page Paramètres bounds the setting that overrides it.
    SIGNATURE_MAX_AGE_DAYS: int = Field(default=3, ge=0, le=365)
    # A machine is considered inactive after this many days without heartbeat.
    INACTIVE_AFTER_DAYS: int = Field(default=30, ge=1, le=3650)
    # A machine counts as *online* (powered on, agent reachable) when its last
    # heartbeat is younger than this. Three times the agent's 60 s default poll,
    # not one: a single missed beat — a network blip, a server restart, the
    # agent's own retry back-off — must not flash the whole parc as off. Three
    # minutes still flips a poste within a few minutes of a real shutdown.
    # Raise it in step with `heartbeat_interval_seconds` on a slower parc.
    OFFLINE_AFTER_SECONDS: int = 180

    # --- Inventory thresholds ---
    # Below this much free space on the system volume, a poste is counted on the
    # dashboard and can be filtered for. Ten percent because that is roughly
    # where Windows Update starts failing to stage a cumulative update — the
    # symptom being a poste that quietly stops patching, which is the other
    # module's problem and this one's early warning.
    LOW_DISK_FREE_PERCENT: int = Field(default=10, ge=1, le=99)
    # Past this age — read off the BIOS date, the only age a poste knows about
    # itself — a machine is counted as due for renewal. Five years is a default,
    # not a policy: parcs amortise on their own schedule, hence a setting.
    HARDWARE_AGING_YEARS: int = 5

    # --- Agent version ---
    # The version every poste should be running. Left empty, the reference is
    # the highest version reported anywhere on the parc — right the morning
    # after a deployment, with no call to GitHub a server on an internal
    # network could not make. Set it to flag against a chosen version instead:
    # a parc rolling out to a pilot group first does not want the rest of the
    # fleet reported as behind on the pilot's account.
    AGENT_EXPECTED_VERSION: str | None = None

    # --- Maintenance ---
    # The parc-wide cycle, in days, a poste is due for a maintenance visit
    # after — unless its room or itself says otherwise, and unless the console
    # has written another default (``app_settings``, page Paramètres), which
    # then wins over this. Ninety days is a starting point, not a policy.
    MAINTENANCE_DEFAULT_CYCLE_DAYS: int = Field(default=90, ge=0, le=3650)
    # How many days before its due date a poste is reported "à échéance".
    MAINTENANCE_DUE_SOON_DAYS: int = Field(default=14, ge=0, le=365)
    # The morning of the week each maintenance owner is reminded of what is
    # due, 0 = Monday … 6 = Sunday, at DIGEST_HOUR_UTC. Behind each account's
    # e-mail setting like the digest; an owner with nothing due gets nothing.
    MAINTENANCE_REMINDER_WEEKDAY: int = Field(default=0, ge=0, le=6)

    # --- Usage (heures allumées) ---
    # How long a poste has been on over a sliding window, counted from the
    # heartbeats themselves (``app.features.usage``). The three below are only
    # the *initial* values: the console writes its own (``app_settings``, page
    # Paramètres), which then win — every parc has its own working week, and
    # 10 h / 30 h are examples, not a policy.
    # The window the statistics look back over, in days.
    USAGE_WINDOW_DAYS: int = Field(default=7, ge=1, le=90)
    # Below this many hours on over the window, a poste counts as little used.
    USAGE_LOW_HOURS: int = Field(default=10, ge=0)
    # Above this many hours, a poste counts as always on.
    USAGE_HIGH_HOURS: int = Field(default=30, ge=1)
    # How long the hourly counters are kept. A storage policy rather than a
    # question about usage, hence environment only: a full year plus a margin,
    # so "the same week last year" stays answerable. 300 postes write ~7 200
    # rows a day.
    USAGE_RETENTION_DAYS: int = Field(default=400, ge=1)

    # --- Trends (``app.features.trend``) ---
    # How long the daily photos of the dashboard's counters are kept, in days.
    # 25 months by default: twelve months shown, and the twelve before them
    # to compare with. At least 400, so that the twelve months shown are
    # always there. A storage policy, hence environment only.
    TREND_RETENTION_DAYS: int = Field(default=760, ge=400, le=3650)

    # --- Alerts (``app.features.alert``) ---
    # A closed catalogue of rules evaluated by the worker over what the postes
    # already report. These are the initial values; the console's own
    # (``app_settings``, page Paramètres) win once written.
    # A restart Windows Update asked for, still not done after this many days.
    ALERT_REBOOT_PENDING_DAYS: int = Field(default=7, ge=1, le=365)
    # Which postes the « volume système non chiffré » rule looks at: only the
    # ones that leave the building (``laptops``: laptops and tablets), or all.
    ALERT_UNENCRYPTED_SCOPE: Literal["laptops", "all"] = "laptops"
    # How many days before a poste's warranty ends (``assets``) it is raised.
    ALERT_WARRANTY_DAYS: int = Field(default=30, ge=1, le=365)
    # How long a resolved alert is kept, as the poste's history. Open ones
    # are never purged.
    ALERT_RETENTION_DAYS: int = Field(default=400, ge=1)

    # --- Schedules (dev/plan-evolutions-itil.md, C3) ---
    # The zone the console plans in: an hour in UTC means nothing to whoever
    # plans « mercredi à 18 h ». Initial value only — changed in Paramètres.
    CONSOLE_TIMEZONE: str = "Pacific/Tahiti"
    # How long a command created by a schedule waits for its poste: a poste
    # woken takes minutes to call in. Initial value of each new schedule.
    SCHEDULE_COMMAND_TTL_MINUTES: int = Field(default=180, ge=10, le=60 * 24)
    # How long a schedule's run history is kept.
    SCHEDULE_RUN_RETENTION_DAYS: int = Field(default=180, ge=1)

    # --- Two-person approval of mass actions (C10) ---
    # Above APPROVAL_THRESHOLD postes, a command at risk (and a schedule at
    # risk) waits for a second account's approval instead of being queued.
    # Off by default. Initial values only — changed in Paramètres, where it
    # cannot be turned on with fewer than two accounts able to approve.
    APPROVAL_ENABLED: bool = False
    APPROVAL_THRESHOLD: int = Field(default=40, ge=2, le=10000)
    # How long a request waits for its decision, in hours.
    APPROVAL_TTL_HOURS: int = Field(default=24, ge=1, le=168)
    # How long a decided request is kept, in days.
    APPROVAL_RETENTION_DAYS: int = Field(default=180, ge=1)

    # --- Reports from the postes' users (C4) ---
    # Whether a label's QR code opens the report form to whoever scans it,
    # without an account. Off by default: the first unauthenticated entry
    # point that is not the agent. Initial value only — changed in Paramètres.
    REPORTS_ENABLED: bool = False
    # How long a report — its contact with it — is kept once handled.
    REPORT_RETENTION_DAYS: int = Field(default=90, ge=1)

    # --- Compliance of the postes (C5) ---
    # How many days a critical or important Windows update may stay pending
    # before the « correctifs » check fails: a Patch Tuesday must not turn
    # the whole parc red overnight. Initial value — changed in Paramètres.
    COMPLIANCE_PATCH_GRACE_DAYS: int = Field(default=14, ge=0, le=365)

    # --- Software licences (C6) ---
    # How many days before a licence's end it is shown « bientôt échue », on
    # the Logiciels page, the dashboard and in the daily digest. Initial
    # value — changed in Paramètres.
    LICENSE_EXPIRY_DAYS: int = Field(default=60, ge=1, le=365)

    # --- Rooms ---
    # How postes are filed into rooms. ``manual``: from the console, by hand.
    # ``ad_ou``: by the organisational unit the computer object sits in — the
    # agent reads its own DN off the registry, no directory round trip — one
    # room per OU, named after it. ``ad_location``: by the "location"
    # attribute of the computer object (the Emplacement field of ADUC), which
    # the agent reads through ADSI. In either directory mode the console can
    # no longer move a poste by hand: the directory is the source of truth,
    # and a placement it would overwrite on the next inventory is a placement
    # nobody can rely on. Rooms created this way keep their name, building and
    # settings editable — only the membership is the directory's.
    ROOM_SOURCE: Literal["manual", "ad_ou", "ad_location"] = "manual"

    # --- Reading the directory (dev/plan-lecture-annuaire.md) ---
    # ``off``: the DN, OU and location the agents report are taken as they
    # are. ``relay``: postes designated in the console (« lecteurs
    # d'annuaire ») read the computer objects of their domain through ADSI,
    # and the server files and checks the postes by that reading instead.
    # ``ldap``: the server binds to a domain controller itself (one domain),
    # with a read-only service account (``LDAP_*`` below), from the worker.
    DIRECTORY_VERIFY: Literal["off", "relay", "ldap"] = "off"
    # How often each reader is asked for a full reading, in minutes.
    DIRECTORY_SYNC_MINUTES: int = Field(default=60, ge=5, le=24 * 60)
    # Past this, a reading not renewed is « périmée » and verifies nothing.
    DIRECTORY_STALE_HOURS: int = Field(default=72, ge=1, le=24 * 30)
    # A reading that would move more postes than this at once waits for an
    # administrator's confirmation.
    DIRECTORY_CONFIRM_MOVES: int = Field(default=20, ge=1, le=100_000)
    # Mode ``relay`` (plan §4.2): how long the source address a reader was
    # last seen from names its site — the egress the relays of the site
    # share — for the verified wake relays.
    DIRECTORY_SITE_WINDOW_MINUTES: int = Field(default=30, ge=1, le=24 * 60)
    # Mode ``ldap``: the domain controllers of ONE domain, tried in order
    # (``ldaps://dc1.lycee.local,ldaps://dc2.lycee.local``). ``ldap://`` goes
    # through StartTLS; without it only with LDAP_ALLOW_PLAINTEXT.
    LDAP_URL: Annotated[list[str] | str, BeforeValidator(parse_list)] = []
    # A read-only service account (simple bind) and the root of the computer
    # objects. The password never leaves the server: no API returns it, no
    # log writes it.
    LDAP_BIND_DN: str = ""
    LDAP_BIND_PASSWORD: str = ""
    LDAP_BASE_DN: str = ""
    # The CA that signed the DCs' certificates (PEM file). Empty: the
    # system's trust store.
    LDAP_CA_FILE: str = ""
    LDAP_ALLOW_PLAINTEXT: bool = False
    # Per operation: connecting, binding, one page of a search.
    LDAP_TIMEOUT_SECONDS: int = Field(default=15, ge=1, le=300)

    # --- Wake-on-LAN ---
    # The magic packet is emitted by the server, not by an agent: the machine it
    # targets is off, and the whole point is to reach it anyway. What it needs is
    # a destination on the poste's own network segment — a NIC in standby only
    # ever sees frames broadcast on the wire it is plugged into.
    #
    # WOL_SUBNET_PREFIXLEN is a *fallback*. The mask normally comes from the
    # poste itself — its agent reads it off the adapter and reports it with the
    # address — which is the only source that can be right on a parc where /16
    # and /24 segments coexist. This applies to a poste whose agent predates that
    # reporting, or whose adapter did not expose a mask: 192.168.1.42 at /24 →
    # 192.168.1.255. Bounded to /8–/30: a /31 or /32 has no broadcast address
    # to aim at, and wider than /8 is a typo.
    WOL_SUBNET_PREFIXLEN: int = Field(default=24, ge=8, le=30)
    # Explicit broadcast addresses, comma-separated. When set they *replace* the
    # derived one and every poste is woken through all of them — the answer for a
    # server that must reach segments it has no address on, and the only way to
    # wake a poste that has never reported an address.
    WOL_BROADCAST_ADDRESSES: Annotated[
        list[str] | str, BeforeValidator(parse_list)
    ] = []
    # UDP/9 (discard) by convention. The port is immaterial to the hardware — a
    # NIC in standby matches the magic pattern anywhere in the frame — so this
    # only ever matters to a firewall on the way.
    WOL_PORT: int = Field(default=9, ge=1, le=65535)
    # UDP over a broadcast is unacknowledged and dropped without notice; three
    # copies cost three datagrams and remove the single-loss case.
    WOL_PACKET_COUNT: int = Field(default=3, ge=1, le=20)

    # --- Wake-on-LAN relayed by an agent ---
    # For a server that is nowhere near the postes — hosted off-site, or in a
    # cloud — and therefore cannot put a frame on their wire at all. Enabled,
    # the server stops emitting and instead hands the wake to *another poste of
    # the same site*: the first machine sharing the target's location (or, for
    # a target with no location, its domain) to contact the server receives the
    # target's MAC and broadcasts the magic packet on its own subnets. Off by
    # default because it changes what the wake button does, and because the
    # relay is the one command in the catalogue that carries an argument — the
    # agent bounds it (an EUI-48, its own subnets only), but it is still a
    # choice a deployment makes knowingly. Either mode, never both: a remote
    # server emitting into the void would only report a success it cannot have.
    WOL_RELAY_ENABLED: bool = False

    # Software deployment (dev/plan-deploiement-logiciel.md). Where uploaded
    # package files are kept — one file per SHA-256 — and the largest file
    # accepted. The Caddy route that receives them is sized to match
    # (deploy/Caddyfile: 2050 MiB, just above 2 GiB, so this bound answers).
    PACKAGES_DIR: str = "/data/packages"
    PACKAGE_MAX_BYTES: int = Field(default=2 * 1024**3, ge=1024**2, le=8 * 1024**3)
    # Package downloads served at once by one API process; beyond it agents
    # are told to retry (429 + Retry-After), without failing their command.
    PACKAGE_MAX_CONCURRENT_DOWNLOADS: int = Field(default=20, ge=1, le=500)
    # What an unsigned package (method A) may weigh in all, in GiB, before the
    # postes refuse to download it. Must match the fleet's DeployMethodAMaxGB
    # (GPO, default 8): the server and the console only predict what the
    # agent decides, and say "sign it" instead of queueing a sure failure.
    PACKAGE_METHOD_A_MAX_GB: int = Field(default=8, ge=1, le=1024)
    # Attachments of the journal (C11, dev/plan-procedures-pieces-jointes.md).
    # Where they are kept — one file per SHA-256, the ``attachments`` volume,
    # distinct from the packages' — and the largest file accepted: under the
    # 8 MB Caddy puts on every request but a package upload, with the room of
    # the multipart headers.
    ATTACHMENTS_DIR: str = "/data/attachments"
    ATTACHMENT_MAX_BYTES: int = Field(default=5 * 1024**2, ge=64 * 1024, le=7 * 1024**2)
    # The total of the distinct files the journal names, in bytes; 0 = none.
    # Here and not in the console: it protects the disk the database is on,
    # which only the operator sees (plan §5).
    ATTACHMENT_QUOTA_BYTES: int = Field(default=2 * 1024**3, ge=0)
    # The first value of the console's setting ``attachments.retention_days``:
    # attachments older than this many days are deleted; 0 keeps them.
    ATTACHMENT_RETENTION_DAYS: int = Field(default=0, ge=0, le=3650)
    # How long a relayed wake waits for a poste to claim it before expiring. Ten
    # minutes and not the general command TTL: a wake nobody relayed within ten
    # minutes is a site with nothing on, and a magic packet an hour late meets
    # a poste somebody already switched on by hand.
    WOL_RELAY_TTL_MINUTES: int = Field(default=10, ge=1, le=60 * 24)
    # A poste on the *same subnet* as the target claims the wake at once; a
    # poste merely on the same site waits this long first, leaving the better
    # placed one — the one whose broadcast is certain to reach the target — a
    # heartbeat's head start. Slightly above the agent's 60 s poll so that
    # head start is a full cycle. Zero disables the preference.
    WOL_RELAY_SUBNET_GRACE_SECONDS: int = Field(default=90, ge=0)
    # Who may relay (audit S19, B29): an agent is taken on its word for its
    # site and its address, so a poste enrolled minutes ago, one whose
    # identity is to be confirmed, or one too old to know the command, is
    # not handed the wakes of a site.
    WOL_RELAY_MIN_AGE_MINUTES: int = Field(default=60, ge=0, le=60 * 24 * 30)
    WOL_RELAY_MIN_AGENT_VERSION: str = "1.0.0"
    # A claimed wake with no verdict after this long goes back to the queue,
    # for another relay to take (the claiming poste switched off, or dropped
    # it). Within the wake's own TTL.
    WOL_RELAY_CLAIM_TIMEOUT_SECONDS: int = Field(default=180, ge=30, le=3600)
    # Verified relays (plan-lecture-annuaire.md §4.2, with DIRECTORY_VERIFY):
    # where the server can check that a poste is on the target's site, a
    # poste it cannot vouch for waits this long before taking a wake — the
    # verified ones go first. ``WOL_RELAY_VERIFIED_ONLY`` leaves it out
    # altogether. Where nothing can be checked (no reading, no reader seen),
    # every relay is as before.
    WOL_RELAY_UNVERIFIED_GRACE_SECONDS: int = Field(default=180, ge=0, le=3600)
    WOL_RELAY_VERIFIED_ONLY: bool = False
    # Who may tell the API the client's address (X-Forwarded-For), besides
    # loopback: CIDR networks, and host names resolved in the compose network
    # (Caddy's service). Anyone else's header is ignored (audit S28).
    TRUSTED_PROXIES: Annotated[list[str] | str, BeforeValidator(parse_list)] = []
    TRUSTED_PROXY_HOSTS: Annotated[list[str] | str, BeforeValidator(parse_list)] = [
        "caddy"
    ]
    # A TRUSTED_PROXIES entry wider than a /24 (IPv4) or a /64 (IPv6) is
    # refused at start: every client inside it could name its own address
    # (audit S28). True accepts it, for a network made of proxies only.
    TRUSTED_PROXIES_ALLOW_WIDE: bool = False
    # The OpenAPI schema and its pages (/docs, /redoc): a map of every route
    # and field, served only in local development unless asked (audit S36).
    EXPOSE_OPENAPI: bool = False
    # The subnets a wake may be broadcast on when the server emits it itself
    # (CIDR list). Empty: the private ranges (RFC 1918). An address reported
    # by an agent outside them is not a destination (audit S35).
    WOL_ALLOWED_NETWORKS: Annotated[list[str] | str, BeforeValidator(parse_list)] = []

    @field_validator("WOL_ALLOWED_NETWORKS", mode="after")
    @classmethod
    def _wol_allowed_networks_are_ipv4_cidrs(
        cls, value: list[str] | str
    ) -> list[str] | str:
        """Refuse to start on an entry that is not an IPv4 network.

        An entry the wake cannot read was skipped, and a list made only of
        such entries allowed nothing: every direct wake was then refused,
        with nothing at startup to say why.
        """
        entries = [value] if isinstance(value, str) else value
        for entry in entries:
            try:
                network = ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"WOL_ALLOWED_NETWORKS: {entry!r} is not a network in CIDR "
                    "notation (expected e.g. 10.4.0.0/16)"
                ) from exc
            if not isinstance(network, ipaddress.IPv4Network):
                raise ValueError(
                    f"WOL_ALLOWED_NETWORKS: {entry!r} is not an IPv4 network "
                    "(Wake-on-LAN is broadcast over IPv4 only)"
                )
        return value

    @model_validator(mode="after")
    def _usage_thresholds_hold_together(self) -> Self:
        """The same rules the console's PATCH /settings enforces, on the
        values the environment seeds: a low threshold at or above the high
        one, or a high one no poste can reach within the window, would make
        the dashboard wrong from the first boot — and refuse every later
        patch that leaves the bad field alone."""
        if self.USAGE_LOW_HOURS >= self.USAGE_HIGH_HOURS:
            raise ValueError(
                "USAGE_LOW_HOURS must be below USAGE_HIGH_HOURS "
                f"({self.USAGE_LOW_HOURS} >= {self.USAGE_HIGH_HOURS})"
            )
        if self.USAGE_HIGH_HOURS > 24 * self.USAGE_WINDOW_DAYS:
            raise ValueError(
                f"USAGE_HIGH_HOURS ({self.USAGE_HIGH_HOURS}) exceeds the "
                f"{24 * self.USAGE_WINDOW_DAYS} hours of USAGE_WINDOW_DAYS"
            )
        return self

    @model_validator(mode="after")
    def _account_limits_hold_together(self) -> Self:
        """The slow-guessing lock must sit beyond the quick one, and the
        account-wide reset ceiling at or above one address's budget: the other
        way round, the one meant to be generous would be the one that bites
        (audit T06, T34).

        The slow lock's two variables came after the quick one's: a ``.env``
        that raised LOGIN_MAX_FAILED_ATTEMPTS to 20, or the lock to a day,
        was valid before them and must still boot. So a slow value the
        operator did not write follows the quick one — four times the
        attempts (the ratio of the defaults), twice the duration, and never
        below its own default. Only what was written is refused.
        """
        if "LOGIN_SLOW_MAX_FAILED_ATTEMPTS" not in self.model_fields_set:
            self.LOGIN_SLOW_MAX_FAILED_ATTEMPTS = max(
                self.LOGIN_SLOW_MAX_FAILED_ATTEMPTS, 4 * self.LOGIN_MAX_FAILED_ATTEMPTS
            )
        if "LOGIN_SLOW_WINDOW_HOURS" not in self.model_fields_set:
            self.LOGIN_SLOW_WINDOW_HOURS = max(
                self.LOGIN_SLOW_WINDOW_HOURS, -(-2 * self.LOGIN_LOCKOUT_MINUTES // 60)
            )
        if self.LOGIN_SLOW_MAX_FAILED_ATTEMPTS <= self.LOGIN_MAX_FAILED_ATTEMPTS:
            raise ValueError(
                "LOGIN_SLOW_MAX_FAILED_ATTEMPTS must be above "
                f"LOGIN_MAX_FAILED_ATTEMPTS ({self.LOGIN_SLOW_MAX_FAILED_ATTEMPTS} "
                f"<= {self.LOGIN_MAX_FAILED_ATTEMPTS})"
            )
        if self.LOGIN_SLOW_WINDOW_HOURS * 60 <= self.LOGIN_LOCKOUT_MINUTES:
            raise ValueError(
                "LOGIN_SLOW_WINDOW_HOURS must be longer than LOGIN_LOCKOUT_MINUTES "
                f"({self.LOGIN_SLOW_WINDOW_HOURS} h <= "
                f"{self.LOGIN_LOCKOUT_MINUTES} min)"
            )
        if self.PASSWORD_RESET_ACCOUNT_MAX_LIVE_LINKS < (
            self.PASSWORD_RESET_MAX_LIVE_LINKS
        ):
            raise ValueError(
                "PASSWORD_RESET_ACCOUNT_MAX_LIVE_LINKS must be at least "
                "PASSWORD_RESET_MAX_LIVE_LINKS "
                f"({self.PASSWORD_RESET_ACCOUNT_MAX_LIVE_LINKS} < "
                f"{self.PASSWORD_RESET_MAX_LIVE_LINKS})"
            )
        return self

    @model_validator(mode="after")
    def _trusted_proxies_are_proxies(self) -> Self:
        """Refuse to start on a TRUSTED_PROXIES entry wider than a /24 (IPv4)
        or a /64 (IPv6), unless TRUSTED_PROXIES_ALLOW_WIDE says so.

        Whoever sits inside a trusted network writes the X-Forwarded-For the
        API believes: a whole school LAN listed there let any poste on it pick
        the address it is rate-limited, locked out and audited under (audit
        S28). A proxy is one address, a handful at most. An IPv6 entry inside
        the IPv4-mapped range (::ffff:0:0/96) is measured as the IPv4 network
        it covers. Unreadable entries are left to ``net.trusted_proxy``, which
        grants them nothing.
        """
        if self.TRUSTED_PROXIES_ALLOW_WIDE:
            return self
        entries = (
            [self.TRUSTED_PROXIES]
            if isinstance(self.TRUSTED_PROXIES, str)
            else self.TRUSTED_PROXIES
        )
        mapped = ipaddress.IPv6Network("::ffff:0:0/96")
        for entry in entries:
            try:
                network = ipaddress.ip_network(entry, strict=False)
            except ValueError:
                continue
            prefix, floor = network.prefixlen, 24
            if isinstance(network, ipaddress.IPv6Network):
                if network.subnet_of(mapped):
                    prefix -= 96
                elif mapped.subnet_of(network):
                    prefix = 0
                else:
                    floor = 64
            if prefix < floor:
                raise ValueError(
                    f"TRUSTED_PROXIES: {entry!r} is wider than a /{floor}: every "
                    "client in it could choose the address the API sees. List "
                    "the proxies' own addresses (or use TRUSTED_PROXY_HOSTS), or "
                    "set TRUSTED_PROXIES_ALLOW_WIDE=true if that whole network "
                    "is made of proxies"
                )
        return self

    @model_validator(mode="after")
    def _ldap_is_complete(self) -> Self:
        """Mode ``ldap`` refuses to start on a half-written configuration,
        or on a cleartext bind nobody asked for (plan §5, §7): the service
        account's password would cross the network readable."""
        if self.DIRECTORY_VERIFY != "ldap":
            return self
        urls = [self.LDAP_URL] if isinstance(self.LDAP_URL, str) else self.LDAP_URL
        urls = [u for u in urls if u]
        missing = [
            name
            for name, value in (
                ("LDAP_URL", urls),
                ("LDAP_BIND_DN", self.LDAP_BIND_DN),
                ("LDAP_BIND_PASSWORD", self.LDAP_BIND_PASSWORD),
                ("LDAP_BASE_DN", self.LDAP_BASE_DN),
            )
            if not value
        ]
        if missing:
            raise ValueError("DIRECTORY_VERIFY=ldap needs " + ", ".join(missing))
        for url in urls:
            scheme = url.split("://", 1)[0].lower() if "://" in url else ""
            if scheme not in ("ldap", "ldaps"):
                raise ValueError(f"LDAP_URL: {url!r} is not an ldaps:// or ldap:// URL")
        if self.LDAP_CA_FILE and not os.path.isfile(self.LDAP_CA_FILE):
            raise ValueError(f"LDAP_CA_FILE: {self.LDAP_CA_FILE!r} is not a file")
        return self

    @model_validator(mode="after")
    def _refuse_weak_secrets(self) -> Self:
        """Fail fast outside `local` when a secret is empty or a placeholder.

        Guards against an incomplete deploy `.env`: booting production with
        `SECRET_KEY=changeme` would make every console JWT forgeable (plan §7).
        Placeholders in code defaults and deploy/.env.example all start with
        "changeme". The two keys that gate access also have a minimum length:
        `SECRET_KEY=secret` is no placeholder, and no better.
        """
        if self.ENVIRONMENT == "local":
            return self
        for name in (
            "SECRET_KEY",
            "ENROLLMENT_SECRET",
            "ENROLLMENT_SECRET_PREVIOUS",
            "POSTGRES_PASSWORD",
            "FIRST_ADMIN_PASSWORD",
        ):
            value: str | None = getattr(self, name)
            if value is None:
                continue
            if not value or value.startswith("changeme"):
                raise ValueError(
                    f"{name} is empty or still a 'changeme' placeholder; refusing "
                    f"to start in {self.ENVIRONMENT} (see deploy/.env.example)"
                )
        # The first administrator is created from it without going through
        # the console's password rule (audit S33).
        if (
            self.FIRST_ADMIN_PASSWORD is not None
            and len(self.FIRST_ADMIN_PASSWORD) < self.PASSWORD_MIN_LENGTH
        ):
            raise ValueError(
                f"FIRST_ADMIN_PASSWORD must be at least {self.PASSWORD_MIN_LENGTH} "
                f"characters (PASSWORD_MIN_LENGTH); refusing to start in "
                f"{self.ENVIRONMENT}"
            )
        for name, minimum in SECRET_MIN_LENGTHS.items():
            secret: str | None = getattr(self, name)
            if secret is not None and len(secret) < minimum:
                raise ValueError(
                    f"{name} must be at least {minimum} characters; refusing to "
                    f"start in {self.ENVIRONMENT} (generate one with "
                    f"`openssl rand -hex 32`)"
                )
        return self


settings = Settings()
