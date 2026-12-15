import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Column, ForeignKey, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.features.base import utc_field, utcnow


class CommandType(enum.StrEnum):
    """Supported agent command types — a closed catalogue, by design.

    The wire protocol carries the *name* of a type and nothing else: no
    arguments, no command line, no script. The executable and its fixed
    arguments live in the agent's own binary, so even a compromised server can
    only ever trigger an entry of this list — never arbitrary code
    (``plan-commandes-distantes.md`` §1). Adding a command is one value here,
    one row in the agent's table and one entry in the console catalogue; the
    protocol and the schema stay untouched (``type`` is stored as a plain str).

    One value — ``WAKE_ON_LAN`` — is executed by the *server*, or relayed
    through another poste's agent, and never delivered to the agent of the
    machine it targets; see its comment below.
    """

    # Defender (Phase 1).
    QUICK_SCAN = "quick_scan"
    FULL_SCAN = "full_scan"
    UPDATE_SIGNATURES = "update_signatures"

    # Maintenance: changes something on the machine, hence a confirmation in
    # the console.
    GPO_UPDATE = "gpo_update"
    FLUSH_DNS = "flush_dns"
    TIME_RESYNC = "time_resync"
    CERT_PULSE = "cert_pulse"
    SPOOLER_RESET = "spooler_reset"
    SFC_SCAN = "sfc_scan"
    DISM_RESTORE_HEALTH = "dism_restore_health"
    DISM_COMPONENT_CLEANUP = "dism_component_cleanup"
    CHKDSK_SCAN = "chkdsk_scan"

    # Windows Update (Phase 2). Two install types rather than one carrying a
    # "drivers included" flag: the protocol deliberately carries a type name and
    # nothing else, so a variant is a value here and not a payload.
    WU_SCAN = "wu_scan"
    WU_INSTALL = "wu_install"
    WU_INSTALL_FULL = "wu_install_full"
    # Moves the update store aside so Windows rebuilds it — the repair for a
    # poste whose updates no longer search, download or install. In this family
    # rather than in Maintenance because it is Windows Update it repairs, and
    # because the search that verifies it sits right beside it in the menu.
    WU_RESET = "wu_reset"
    # Inventory (Phase 3). Forces the daily hardware/software collection to
    # run now, instead of waiting for the cycle. A read: no confirmation.
    INVENTORY_SCAN = "inventory_scan"

    # --- Power. Never triggered on the agent's own initiative, whatever it
    # reports as needing one: taking a poste down is an admin decision, taken in
    # the console behind a confirmation. The agent rations both on its own as
    # well (``agent/internal/agent/power.go``).
    REBOOT = "reboot"
    SHUTDOWN = "shutdown"
    # The one type in this enum the *targeted* agent never runs, and cannot: the
    # machine it targets is off. Two ways it is executed instead, and the row
    # always sits on the machine being woken, so that "who woke this poste, and
    # when" is answered in the same place as "who restarted it" — the
    # ``commands`` table is this product's audit trail, and a wake is an
    # administrator acting on a machine like any other:
    #
    # * by the server itself (the default), which emits the magic packet and
    #   writes the row already closed. It is never offered on a heartbeat;
    # * by a *relay* — another poste of the same site, whose agent puts the
    #   frame on the wire the server cannot reach (``WOL_RELAY_ENABLED``). The
    #   row is then queued PENDING like any command, but it is not the
    #   target's heartbeat that picks it up: the first eligible poste to
    #   contact the server claims it (``relay_machine_id``), and it is the one
    #   command whose delivery carries an argument — the MAC to wake. See
    #   ``app/features/wol/relay.py`` for what bounds that.
    WAKE_ON_LAN = "wake_on_lan"

    # Diagnostics: read-only, the value is in reading ``result_output``.
    GPO_REPORT = "gpo_report"
    NET_CONFIG = "net_config"

    # Software deployment (dev/plan-deploiement-logiciel.md). The two types that
    # break the "a type name and nothing else" rule, and knowingly: they carry
    # a package (``Command.package_id``). What bounds them is on the poste —
    # trust anchors its GPO set, never the server — not in this enum.
    PACKAGE_INSTALL = "package_install"
    PACKAGE_UNINSTALL = "package_uninstall"

    # Reading the directory (plan-lecture-annuaire.md, mode ``relay``): queued
    # by the server alone, on a poste an administrator designated as a reader,
    # never from the console's command menu. Its delivery carries the computer
    # names to read; the reading comes back on ``POST /agent/directory``.
    DIRECTORY_READ = "directory_read"


# The types the server queues itself and the console never offers.
SERVER_ONLY_COMMAND_TYPES = frozenset(
    {CommandType.WAKE_ON_LAN, CommandType.DIRECTORY_READ}
)


# The half of the catalogue that can cost somebody their work or change the
# poste for good: a group granted ``command:execute`` alone runs everything
# else — scans, cache flushes, a GPO refresh, the diagnostics — and needs
# ``risky_command:execute`` for these (``user.permissions.Resource``). The
# console's catalogue carries the same list (``services/commands.ts``, ``risky``).
#
# What qualifies: the two power actions and the update installs, which end in a
# reboot or lose unsaved work; the update-store reset and the DISM repairs,
# which rewrite system state; the spooler reset, which drops queued print jobs.
# A full scan or a chkdsk ties the poste up but changes nothing, so it stays
# everyday.
RISKY_COMMAND_TYPES = frozenset(
    {
        CommandType.REBOOT,
        CommandType.SHUTDOWN,
        CommandType.WU_INSTALL,
        CommandType.WU_INSTALL_FULL,
        CommandType.WU_RESET,
        CommandType.SPOOLER_RESET,
        CommandType.DISM_RESTORE_HEALTH,
        CommandType.DISM_COMPONENT_CLEANUP,
        CommandType.PACKAGE_INSTALL,
        CommandType.PACKAGE_UNINSTALL,
    }
)

# The types that carry a package, and must.
PACKAGE_COMMAND_TYPES = frozenset(
    {CommandType.PACKAGE_INSTALL, CommandType.PACKAGE_UNINSTALL}
)


class CommandStatus(enum.StrEnum):
    """Lifecycle of a queued command."""

    PENDING = "pending"
    DELIVERED = "delivered"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXPIRED = "expired"


# What an agent is allowed to report on POST /agent/commands/{id}/result. The
# rest of the lifecycle is the server's to write: an agent that could post
# "pending" or "expired" would be rewriting the queue it is only meant to drain.
AGENT_REPORTABLE_STATUSES = frozenset(
    {CommandStatus.RUNNING, CommandStatus.SUCCEEDED, CommandStatus.FAILED}
)

# States a command never leaves. A late "running" must not reopen one of these.
TERMINAL_STATUSES = frozenset(
    {CommandStatus.SUCCEEDED, CommandStatus.FAILED, CommandStatus.EXPIRED}
)


class Command(SQLModel, table=True):
    """A command queued for a single machine (one row per target, even in broadcast)."""

    __tablename__ = "commands"
    __table_args__ = (
        Index("ix_commands_machine_status", "machine_id", "status"),
        Index("ix_commands_expires_at", "expires_at"),
        Index("ix_commands_type_status", "type", "status"),
        # The success indicators (C9) read the commands finished in a period;
        # the expired ones, which keep ``finished_at`` NULL, are served by
        # ``ix_commands_expires_at``.
        Index("ix_commands_finished_at", "finished_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    machine_id: uuid.UUID = Field(
        sa_column=Column(ForeignKey("machines.id", ondelete="CASCADE"), nullable=False)
    )
    # Stored as plain strings; CommandType/CommandStatus are str enums used as
    # constants (members compare/serialize as their values, e.g. "quick_scan").
    type: str
    status: str = Field(default=CommandStatus.PENDING)
    created_by: str | None = None
    created_at: datetime = utc_field(default_factory=utcnow)
    expires_at: datetime = utc_field()
    delivered_at: datetime | None = utc_field(default=None, nullable=True)
    started_at: datetime | None = utc_field(default=None, nullable=True)
    finished_at: datetime | None = utc_field(default=None, nullable=True)
    # When the poste's own verdict (succeeded / failed) was recorded. Set, the
    # command is closed for good: a replayed or contradictory verdict is
    # ignored. NULL on a closure the server made itself — TTL expiry, no
    # answer, package refused, poste merged — which a late verdict from the
    # poste still overrides, the poste knowing better what it ran.
    agent_verdict_at: datetime | None = utc_field(default=None, nullable=True)
    result_output: str | None = None
    error: str | None = None
    # What the console words the verdict from, in its reader's language (plan
    # ``dev/plan-console-bilingue.md``, I3 and I5): a code and its parameters
    # — the server's own (``command.texts``) or the agent's
    # (``message_code``). It words the ``error`` of a failed command, the
    # ``result_output`` of a succeeded one; the French text stays beside it.
    # NULL on a row stored before, on a verdict from an older agent, and on
    # the output of a Windows tool, which reads as written.
    result_code: str | None = Field(default=None, max_length=64)
    result_params: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )
    # Set on a ``wake_on_lan`` alone: the poste whose agent emitted — or is
    # about to emit — the magic packet on behalf of ``machine_id``, which is
    # off. NULL while no poste has claimed it, and always NULL on every other
    # type and on a wake the server emitted itself. ON DELETE SET NULL: the
    # relay being retired must not erase the target's history.
    relay_machine_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(ForeignKey("machines.id", ondelete="SET NULL"), nullable=True),
    )
    # A relayed ``wake_on_lan`` alone: whether the relay that took it was one
    # the server placed on the target's site (plan-lecture-annuaire.md §4.2).
    # False: a relay it could not vouch for, which the verdict says. NULL:
    # nothing could be checked (no directory reading, no reader seen).
    relay_verified: bool | None = None
    # A ``wake_on_lan`` alone: the relays that claimed it and never answered,
    # whose claim was released (``wol.relay.release_stale_claims``). They are
    # not handed it again — a relay that drops wakes would otherwise take the
    # same one back on its next heartbeat until it expired (audit B29).
    released_relay_ids: list[str] | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )
    # Set on the package types alone: the package to install or remove. SET
    # NULL so that deleting a package leaves the history readable.
    package_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("packages.id", ondelete="SET NULL"), nullable=True, index=True
        ),
    )
    # The package as it was when the deployment was queued (audit T08, T09):
    # a digest of everything the poste would run, compared at delivery so that
    # a package changed since — by whoever holds package:write — is not what
    # gets run; and the SHA-256 of its files, which stay downloadable (and on
    # disk) while the command is open, whatever happens to the package.
    # Created by a schedule's run (``features.schedule``), and for a
    # deployment in rings, at which stage. SET NULL: the run purged, the
    # command stays history.
    schedule_run_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            ForeignKey("schedule_runs.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    schedule_stage: int | None = None
    package_digest: str | None = Field(default=None, max_length=64)
    package_files: list[str] | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )
