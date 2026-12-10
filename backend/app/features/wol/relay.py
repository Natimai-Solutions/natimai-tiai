"""Relaying a wake through a poste that is on.

The server emits the magic packet itself when it can — when it sits on the
postes' network. A server hosted elsewhere cannot: no route carries a
broadcast across the Internet, and no router relays a directed one into a
school's VLAN. What the remote server does have is the parc itself, and every
poste still running on the site is a host on the target's wire.

So, with ``WOL_RELAY_ENABLED``, a wake is not emitted but *queued*: a
``wake_on_lan`` row on the machine to wake, PENDING, that the target's own
heartbeat never picks up (it is off, and if it is not, the wake is moot) but
that the first eligible poste to contact the server claims. Eligibility is the
one question that matters — is this poste on the same wire as the target? —
and it is answered from what the agents report:

* the **location** first, when the target has one. It is the setting made for
  this: a domain spans every site of an académie, a site name does not.
* the **domain** otherwise — the only signal left for a poste whose agent was
  deployed without a location. Right on a single-site parc, and the reason to
  set locations on any other.
* within a site, a poste on the target's **own IPv4 subnet** goes first: its
  broadcast is certain to reach the target where a poste on another VLAN of
  the same building only might. It claims at once; the others wait a
  heartbeat's worth (``WOL_RELAY_SUBNET_GRACE_SECONDS``) and then claim too,
  because a site with nothing on the right subnet still deserves a try.

What crosses the wire to the relay is the target's MAC, and that is the one
argument the command protocol has ever carried. The agent bounds it (an EUI-48
or a refusal, broadcast on its own subnets only, UDP/9), and the effect of a
forged one is bounded by construction — it wakes machines on the relay's
segment, which is the feature. The pure rules are here so they can be tested
without a database; the queries around them are thin.
"""

import ipaddress
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, or_
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.features.base import utcnow
from app.features.command import texts
from app.features.command.models import Command, CommandStatus, CommandType
from app.features.machine.agent_version import version_key
from app.features.machine.models import Machine
from app.features.machine.status import online_clause
from app.features.wol.packet import normalize_mac
from app.features.wol.sender import WakeOutcome


def shares_wire(relay: Machine, target: Machine) -> bool:
    """Whether ``relay`` may be on the same broadcast domain as ``target``.

    Location when the target has one, domain otherwise — and never the target
    itself, which is off by hypothesis. A target with neither has no peer the
    server can name, and is refused at queueing time rather than left waiting.
    """
    if relay.id == target.id:
        return False
    if target.location:
        return relay.location == target.location
    if target.domain:
        return relay.domain == target.domain
    return False


def _network(machine: Machine) -> ipaddress.IPv4Network | None:
    """The IPv4 subnet a machine reported itself on, or None."""
    if not machine.ip_address or machine.ip_prefix_length is None:
        return None
    try:
        interface = ipaddress.ip_interface(
            f"{machine.ip_address}/{machine.ip_prefix_length}"
        )
    except ValueError:
        return None
    if not isinstance(interface, ipaddress.IPv4Interface):
        return None
    return interface.network


def same_subnet(relay: Machine, target: Machine) -> bool:
    """Whether both machines reported addresses on one IPv4 subnet.

    Strict: two addresses and two masks, all four usable. A poste that never
    reported a mask is not "on the same subnet", it is unknown — and unknown
    waits the grace like a poste on another VLAN, rather than jumping the
    queue on a guess.
    """
    a = _network(relay)
    b = _network(target)
    return a is not None and a == b


# --- Verified relays (plan-lecture-annuaire.md §4.2) ------------------------
#
# The location and the address above are the agents' word. With the directory
# read by the server, it confronts them with what it observes itself: the
# source address of each heartbeat (``last_client_ip``).
#
# * mode ``ldap`` — the server is on the postes' network (or a VPN): the
#   source address is the poste's own. It must be the address the poste
#   declares, and the domain's subnets (read with the computers) name its AD
#   site, which must be the target's.
# * mode ``relay`` — the server is hosted elsewhere and only sees a site's
#   egress. A poste is on site when it comes from the address a designated
#   reader of its domain came from within ``DIRECTORY_SITE_WINDOW_MINUTES``,
#   and the target came from that same address.
#
# Either way the relay must be ``verified`` against the directory itself.
# Where nothing can be checked for a target — no reading, no subnet holding
# its address, no reader seen from its egress — every relay is as before.


@dataclass(frozen=True)
class SiteEvidence:
    """What the server knows of the sites, read once per heartbeat."""

    mode: str
    # Mode ``ldap``: domain SID → [(subnet, AD site)].
    subnets: dict[
        str, list[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, str]]
    ] = field(default_factory=dict)
    # Mode ``relay``: domain NetBIOS name (lower) → the readers' recent egress.
    egress: dict[str, frozenset[str]] = field(default_factory=dict)


def _site_of(
    address: str | None,
    subnets: list[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, str]],
) -> str | None:
    """The AD site of an address: the most specific subnet holding it."""
    if not address:
        return None
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    best: tuple[int, str] | None = None
    for network, site in subnets:
        if ip.version == network.version and ip in network:
            if best is None or network.prefixlen > best[0]:
                best = (network.prefixlen, site)
    return best[1] if best else None


def target_site(target: Machine, evidence: SiteEvidence) -> str | None:
    """The site the server can place the target on, from its own
    observation; None when it cannot — and then nothing is checked."""
    if evidence.mode == "ldap":
        if not target.directory_domain_sid:
            return None
        return _site_of(
            target.last_client_ip, evidence.subnets.get(target.directory_domain_sid, [])
        )
    if evidence.mode == "relay":
        egress = evidence.egress.get((target.domain or "").lower(), frozenset())
        if target.last_client_ip and target.last_client_ip in egress:
            return target.last_client_ip
    return None


def relay_on_site(relay: Machine, target: Machine, evidence: SiteEvidence) -> bool:
    """Whether the server itself places ``relay`` on the target's site."""
    from app.features.directory.crud import VERIFIED

    site = target_site(target, evidence)
    if site is None or relay.directory_status != VERIFIED:
        return False
    if evidence.mode == "ldap":
        if relay.directory_domain_sid != target.directory_domain_sid:
            return False
        # The address it declares is the one it comes from: no NAT, no lie.
        if not relay.last_client_ip or relay.last_client_ip != relay.ip_address:
            return False
        return (
            _site_of(
                relay.last_client_ip,
                evidence.subnets.get(relay.directory_domain_sid or "", []),
            )
            == site
        )
    if (relay.domain or "").lower() != (target.domain or "").lower():
        return False
    return relay.last_client_ip == site


def verification(
    relay: Machine, target: Machine, evidence: SiteEvidence | None
) -> bool | None:
    """True: a verified relay on the target's site. False: one the server
    cannot vouch for, where it could. None: nothing could be checked."""
    if evidence is None or target_site(target, evidence) is None:
        return None
    return relay_on_site(relay, target, evidence)


def may_claim(
    relay: Machine,
    target: Machine,
    *,
    queued_at: datetime,
    now: datetime,
    evidence: SiteEvidence | None = None,
) -> bool:
    """Whether ``relay``, heartbeating now, takes a wake queued at ``queued_at``.

    The rule with the subnet preference folded in: a same-subnet poste at once,
    any other poste of the site once the grace has run. Where the server can
    check the site (``evidence``), a relay it cannot vouch for waits
    ``WOL_RELAY_UNVERIFIED_GRACE_SECONDS`` — or, with
    ``WOL_RELAY_VERIFIED_ONLY``, never takes it.
    """
    if not shares_wire(relay, target):
        return False
    if verification(relay, target, evidence) is False:
        if settings.WOL_RELAY_VERIFIED_ONLY:
            return False
        grace = timedelta(seconds=settings.WOL_RELAY_UNVERIFIED_GRACE_SECONDS)
        return now - queued_at >= grace
    if same_subnet(relay, target):
        return True
    grace = timedelta(seconds=settings.WOL_RELAY_SUBNET_GRACE_SECONDS)
    return now - queued_at >= grace


def peer_clause(target: Machine) -> ColumnElement[bool] | None:
    """SQL for ``shares_wire`` with ``target`` fixed: the postes that could relay.

    None when nothing could — the target has neither location nor domain — so
    a caller can refuse rather than query for nobody. The self-exclusion is
    left to the caller, which has the id at hand.
    """
    if target.location:
        return col(Machine.location) == target.location
    if target.domain:
        return col(Machine.domain) == target.domain
    return None


def peer_key(target: Machine) -> tuple[str, str] | None:
    """What ``peer_clause`` compares on, as a value: the name two targets
    share when the same postes can relay for both. None like the clause."""
    if target.location:
        return ("location", target.location)
    if target.domain:
        return ("domain", target.domain)
    return None


def _site(target: Machine) -> tuple[str, str]:
    """How the message names the set of possible relays: the kind of name
    (``location`` or ``domain``) and the name."""
    if target.location:
        return ("location", target.location)
    return ("domain", target.domain or "")


@dataclass(frozen=True)
class ClaimedWake:
    """A wake handed to a relay on its heartbeat: the row, and the MAC to name."""

    command: Command
    target_mac: str


@dataclass
class WakeBatch:
    """What one request already knows, so that waking a room of thirty postes
    — or a selection of five hundred — does not ask the same two questions
    once per poste: who is on at this site, and is a wake already waiting.

    ``peers`` holds, per peer key, the trusted postes online on the site
    (target included when it is one of them); ``open_wakes`` the wake already
    open for each target, None when it was not read ahead.
    """

    now: datetime
    peers: dict[tuple[str, str], int] = field(default_factory=dict)
    open_wakes: dict[uuid.UUID, Command] | None = None


async def open_batch(session: AsyncSession, targets: Iterable[Machine]) -> WakeBatch:
    """Read ahead, in one query, the wakes already open for ``targets``."""
    now = utcnow()
    ids = [target.id for target in targets]
    open_wakes: dict[uuid.UUID, Command] = {}
    if not ids:
        return WakeBatch(now=now, open_wakes=open_wakes)
    rows = await session.exec(
        select(Command)
        .where(col(Command.machine_id).in_(ids))
        .where(col(Command.type) == CommandType.WAKE_ON_LAN.value)
        .where(
            col(Command.status).in_(
                [CommandStatus.PENDING.value, CommandStatus.DELIVERED.value]
            )
        )
        .where(col(Command.expires_at) > now)
        # Oldest first, so the newest of a target's rows is the one kept.
        .order_by(col(Command.created_at))
    )
    for command in rows.all():
        open_wakes[command.machine_id] = command
    return WakeBatch(now=now, open_wakes=open_wakes)


def relay_version_trusted(version: str | None) -> bool:
    """Whether an agent naming this version knows the relayed wake.

    No version, or none that reads as one ("dev"): nothing says the agent
    knows the command, so it is not trusted with it (audit T35). The one
    statement of the version rule: ``trusted_relay`` asks it of a poste, the
    count of online peers of each distinct version of a site.
    """
    text = (version or "").strip()
    if not text or not version_key(text)[0]:
        return False
    return version_key(text) >= version_key(settings.WOL_RELAY_MIN_AGENT_VERSION)


def _directory_stale(relay: Machine) -> bool:
    """A poste whose computer object is disabled or gone from the directory
    relays nothing (plan §4.3) — once the server reads the directory."""
    from app.features.directory.crud import STALE, enabled

    return enabled() and relay.directory_status == STALE


def _settled_online_clauses(now: datetime) -> list[ColumnElement[bool]]:
    """``trusted_relay`` minus the version, and "on right now", in SQL."""
    from app.features.directory.crud import STALE, enabled

    settled_before = now - timedelta(minutes=settings.WOL_RELAY_MIN_AGE_MINUTES)
    clauses: list[ColumnElement[bool]] = []
    if enabled():
        clauses.append(
            or_(
                col(Machine.directory_status).is_(None),
                col(Machine.directory_status) != STALE,
            )
        )
    return clauses + [
        col(Machine.needs_verification).is_(False),
        col(Machine.token_revoked).is_(False),
        or_(
            col(Machine.first_seen).is_(None),
            col(Machine.first_seen) <= settled_before,
        ),
        online_clause(True, now, settings.OFFLINE_AFTER_SECONDS),
    ]


async def _count_trusted_online(
    session: AsyncSession,
    peers: ColumnElement[bool],
    now: datetime,
    *,
    exclude_ids: Iterable[uuid.UUID] = (),
) -> int:
    """How many postes matching ``peers`` are on and trusted to relay.

    No row is loaded: the flags and the age are filtered in SQL, and the
    version rule — which has no honest translation into SQL — is applied to
    the handful of distinct versions a site carries.
    """
    stmt = (
        select(col(Machine.agent_version), func.count())
        .where(peers)
        .where(*_settled_online_clauses(now))
        .group_by(col(Machine.agent_version))
    )
    excluded = list(exclude_ids)
    if excluded:
        stmt = stmt.where(col(Machine.id).not_in(excluded))
    rows = await session.exec(stmt)
    return sum(count for version, count in rows.all() if relay_version_trusted(version))


def _is_trusted_online(machine: Machine, now: datetime) -> bool:
    """The same test as ``_count_trusted_online``, for a poste already loaded."""
    cutoff = now - timedelta(seconds=settings.OFFLINE_AFTER_SECONDS)
    return machine.last_seen >= cutoff and trusted_relay(machine, now)


async def count_online_peers(
    session: AsyncSession,
    target: Machine,
    now: datetime,
    *,
    batch: WakeBatch | None = None,
) -> int:
    """How many postes that could relay a wake for ``target`` are on right now.

    Informational: the claim happens on a later heartbeat, by whichever of
    them comes first. But "zero" at queueing time is an answer the console can
    give at once — a site with nothing on has nothing to relay with — instead
    of a wake that sits pending until it expires. Only the postes that would
    be handed it count (``trusted_relay``): an old agent online is no relay.

    With a ``batch``, the site is counted once for the request and the answer
    reused for every target that shares its peer key; the target itself is
    then taken out in Python, since it is the one row that differs.
    """
    peers = peer_clause(target)
    key = peer_key(target)
    if peers is None or key is None:
        return 0
    if batch is None:
        return await _count_trusted_online(session, peers, now, exclude_ids=[target.id])
    if key not in batch.peers:
        batch.peers[key] = await _count_trusted_online(session, peers, batch.now)
    count = batch.peers[key]
    if _is_trusted_online(target, batch.now):
        count -= 1
    return max(count, 0)


async def open_wake_for(
    session: AsyncSession, target: Machine, now: datetime
) -> Command | None:
    """The wake already waiting for (or claimed by) a relay for this target.

    A second click while the first is still inside its TTL adds nothing but
    a second packet; the console is told the first is still on its way.
    """
    rows = await session.exec(
        select(Command)
        .where(col(Command.machine_id) == target.id)
        .where(col(Command.type) == CommandType.WAKE_ON_LAN.value)
        .where(
            col(Command.status).in_(
                [CommandStatus.PENDING.value, CommandStatus.DELIVERED.value]
            )
        )
        .where(col(Command.expires_at) > now)
        .order_by(col(Command.created_at).desc())
    )
    return rows.first()


def _elapsed_minutes(since: datetime, now: datetime) -> int:
    """Whole minutes since ``since`` — the sentence says a duration rather
    than a clock time (``texts.elapsed``)."""
    return max(0, int((now - since).total_seconds() // 60))


def _elapsed(since: datetime, now: datetime) -> str:
    """« 12 min », « 1 h 05 »: that duration, as the sentence writes it."""
    return texts.elapsed(_elapsed_minutes(since, now))


async def queue_relayed_wake(
    session: AsyncSession,
    target: Machine,
    *,
    created_by: str | None,
    batch: WakeBatch | None = None,
) -> WakeOutcome:
    """Queue a wake for ``target`` to be relayed, and say what will happen.

    Mirrors ``sender.wake`` in shape — one outcome per poste, never an
    exception — and in what it promises: a queued wake is a wake some poste
    will *emit*, and nothing about the target coming back. The row is added
    to the session; the caller commits.

    Three refusals, each recorded as a failed row like the server-side ones:
    no MAC to name, no location and no domain to find a peer by, and no peer
    on at the moment — a site where every poste is off has nothing to relay
    with, and saying so now beats a wake that expires unclaimed in ten
    minutes.

    ``batch`` is what a bulk wake read ahead (``open_batch``): with it, the
    queries here are per site rather than per poste.
    """
    now = batch.now if batch is not None else utcnow()
    mac = normalize_mac(target.mac_address)
    if mac is None:
        return _closed(
            session, target, created_by, now, ok=False, verdict=texts.wake_no_mac()
        )
    if peer_clause(target) is None:
        return _closed(
            session, target, created_by, now, ok=False, verdict=texts.wake_no_site()
        )

    if batch is not None and batch.open_wakes is not None:
        already = batch.open_wakes.get(target.id)
    else:
        already = await open_wake_for(session, target, now)
    if already is not None:
        # Not a new row: the one waiting is the one that will be emitted, and
        # its own history line is the record.
        return WakeOutcome.of(
            True,
            texts.wake_relay_already(
                already.status == CommandStatus.DELIVERED.value,
                _elapsed_minutes(already.created_at, now),
            ),
        )

    peers = await count_online_peers(session, target, now, batch=batch)
    site_kind, site = _site(target)
    if peers == 0:
        return _closed(
            session,
            target,
            created_by,
            now,
            ok=False,
            verdict=texts.wake_no_relay(site_kind, site),
        )

    ttl = timedelta(minutes=settings.WOL_RELAY_TTL_MINUTES)
    queued = Command(
        machine_id=target.id,
        type=CommandType.WAKE_ON_LAN.value,
        status=CommandStatus.PENDING.value,
        created_by=created_by,
        created_at=now,
        expires_at=now + ttl,
    )
    session.add(queued)
    if batch is not None and batch.open_wakes is not None:
        # The same poste twice in one selection: the second finds this one.
        batch.open_wakes[target.id] = queued
    return WakeOutcome.of(
        True,
        texts.wake_relay_queued(site_kind, site, peers, settings.WOL_RELAY_TTL_MINUTES),
    )


def _closed(
    session: AsyncSession,
    target: Machine,
    created_by: str | None,
    now: datetime,
    *,
    ok: bool,
    verdict: texts.Verdict,
) -> WakeOutcome:
    """Record an outcome decided here and now, as the server-side path does."""
    status = CommandStatus.SUCCEEDED if ok else CommandStatus.FAILED
    session.add(
        Command(
            machine_id=target.id,
            type=CommandType.WAKE_ON_LAN.value,
            status=status.value,
            created_by=created_by,
            created_at=now,
            expires_at=now,
            started_at=now,
            finished_at=now,
            result_output=verdict.text if ok else None,
            error=None if ok else verdict.text,
            result_code=verdict.code,
            result_params=verdict.params,
        )
    )
    return WakeOutcome.of(ok, verdict)


def trusted_relay(relay: Machine, now: datetime) -> bool:
    """Whether this poste may relay at all (audit S19, B29). Its site and
    subnet are its own word: a poste enrolled minutes ago, one whose identity
    is to be confirmed, or one whose token is revoked does not get the wakes
    of a site — nor does an agent too old to know the command, which would
    hold the wake without ever emitting it."""
    if relay.needs_verification or relay.token_revoked or _directory_stale(relay):
        return False
    min_age = timedelta(minutes=settings.WOL_RELAY_MIN_AGE_MINUTES)
    if relay.first_seen is not None and now - relay.first_seen < min_age:
        return False
    return relay_version_trusted(relay.agent_version)


async def release_stale_claims(session: AsyncSession, now: datetime) -> int:
    """Put back in the queue the wakes a relay took and never answered for —
    switched off, or dropped them — so that another one can (audit B29). The
    relay is remembered on the row and not handed the same wake again while
    another poste could take it (``_another_relay_could_take``)."""
    cutoff = now - timedelta(seconds=settings.WOL_RELAY_CLAIM_TIMEOUT_SECONDS)
    rows = await session.exec(
        select(Command)
        .where(col(Command.type) == CommandType.WAKE_ON_LAN.value)
        .where(col(Command.status) == CommandStatus.DELIVERED.value)
        .where(col(Command.relay_machine_id).is_not(None))
        .where(col(Command.delivered_at) < cutoff)
        .where(col(Command.expires_at) > now)
        # Two heartbeats releasing at once: each row once.
        .with_for_update(skip_locked=True)
    )
    released = 0
    for command in rows.all():
        previous = list(command.released_relay_ids or [])
        if str(command.relay_machine_id) not in previous:
            previous.append(str(command.relay_machine_id))
        command.released_relay_ids = previous
        command.status = CommandStatus.PENDING.value
        command.relay_machine_id = None
        command.delivered_at = None
        released += 1
    if released:
        await session.flush()
    return released


async def claim_wakes(
    session: AsyncSession, relay: Machine, now: datetime
) -> list[ClaimedWake]:
    """Hand ``relay`` every unclaimed wake it is eligible for, and mark them.

    Called from the heartbeat, after the relay's own commands. The candidates
    are the pending, unclaimed wakes whose target shares a site with this
    poste — a lookup by type and status, then the eligibility rules in
    Python, since a subnet comparison is not something to write in SQL twice.

    Two relays heartbeating in the same second can both pass and both emit:
    two magic packets wake a poste exactly once, so the race is left alone
    rather than locked against.
    """
    await release_stale_claims(session, now)
    if not trusted_relay(relay, now):
        return []
    stmt = (
        select(Command, Machine)
        .join(Machine, col(Command.machine_id) == col(Machine.id))
        .where(col(Command.type) == CommandType.WAKE_ON_LAN.value)
        .where(col(Command.status) == CommandStatus.PENDING.value)
        .where(col(Command.relay_machine_id).is_(None))
        .where(col(Command.expires_at) > now)
        .where(col(Command.machine_id) != relay.id)
    )
    claimed: list[ClaimedWake] = []
    candidates = (await session.exec(stmt)).all()
    evidence = (
        await site_evidence(session, now)
        if candidates and any(shares_wire(relay, t) for _c, t in candidates)
        else None
    )
    for command, target in candidates:
        if not may_claim(
            relay, target, queued_at=command.created_at, now=now, evidence=evidence
        ):
            continue
        released = command.released_relay_ids or []
        if str(relay.id) in released and await _another_relay_could_take(
            session, relay, target, released, now
        ):
            # Claimed it before and never answered: another relay's turn.
            continue
        mac = normalize_mac(target.mac_address)
        if mac is None:
            # Refused at queueing time, so this is a row somebody wrote by
            # hand; there is nothing to name, and no poste should be handed
            # an empty argument.
            continue
        command.relay_machine_id = relay.id
        command.relay_verified = verification(relay, target, evidence)
        command.status = CommandStatus.DELIVERED.value
        command.delivered_at = now
        claimed.append(ClaimedWake(command=command, target_mac=mac))
    return claimed


async def site_evidence(session: AsyncSession, now: datetime) -> SiteEvidence | None:
    """What the server knows of the sites right now, or None when it reads
    no directory. Two small queries: the domains' subnets, the readers."""
    from app.features.directory import crud as directory_crud
    from app.features.directory.models import DirectoryDomain

    if directory_crud.ldap_mode():
        subnets: dict[
            str, list[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, str]]
        ] = {}
        for sid, rows in (
            await session.exec(select(DirectoryDomain.sid, DirectoryDomain.subnets))
        ).all():
            parsed = []
            for row in rows or []:
                try:
                    network = ipaddress.ip_network(str(row.get("subnet")), strict=False)
                except ValueError:
                    continue
                parsed.append((network, str(row.get("site") or "")))
            subnets[sid] = parsed
        return SiteEvidence(mode="ldap", subnets=subnets)
    if directory_crud.relay_mode():
        since = now - timedelta(minutes=settings.DIRECTORY_SITE_WINDOW_MINUTES)
        readers = (
            await session.exec(
                select(Machine).where(
                    col(Machine.directory_reader).is_(True),
                    col(Machine.last_client_ip).is_not(None),
                    col(Machine.last_client_ip_at) > since,
                )
            )
        ).all()
        egress: dict[str, set[str]] = {}
        for reader in readers:
            if directory_crud.reader_ok(reader) and reader.last_client_ip:
                egress.setdefault((reader.domain or "").lower(), set()).add(
                    reader.last_client_ip
                )
        return SiteEvidence(
            mode="relay", egress={k: frozenset(v) for k, v in egress.items()}
        )
    return None


async def _another_relay_could_take(
    session: AsyncSession,
    relay: Machine,
    target: Machine,
    released: list[str],
    now: datetime,
) -> bool:
    """Whether a trusted poste of the target's site, on right now, has not yet
    been released for this wake.

    The exclusion of a released relay is a turn given to the others, and it
    only makes sense while there is an other: on a site with one relay — or
    once every relay on has dropped the wake once — holding it would leave
    the wake with no taker until its TTL, and a second click answered
    "déjà en attente". The released relay then takes it again.
    """
    peers = peer_clause(target)
    if peers is None:
        return False
    excluded = {relay.id, target.id}
    for value in released:
        try:
            excluded.add(uuid.UUID(value))
        except ValueError:
            continue
    return await _count_trusted_online(session, peers, now, exclude_ids=excluded) > 0


async def close_wakes_for_awake_machine(
    session: AsyncSession, machine: Machine, now: datetime
) -> int:
    """A machine that heartbeats is awake: its open wakes have succeeded.

    The one acknowledgement Wake-on-LAN will ever give, read off the only
    evidence there is. Pending or delivered rows alone — the server-side path
    writes its rows closed, and a relay's verdict on a row already closed here
    is dropped at the result endpoint. Returns how many were closed.
    """
    rows = await session.exec(
        select(Command)
        .where(col(Command.machine_id) == machine.id)
        .where(col(Command.type) == CommandType.WAKE_ON_LAN.value)
        .where(
            col(Command.status).in_(
                [CommandStatus.PENDING.value, CommandStatus.DELIVERED.value]
            )
        )
    )
    closed = 0
    for command in rows.all():
        command.status = CommandStatus.SUCCEEDED.value
        command.finished_at = now
        back = texts.wake_back_online()
        command.result_output = back.text
        command.result_code = back.code
        command.result_params = back.params
        closed += 1
    return closed


def relay_label(relay: Machine | None) -> str:
    """How a relayed verdict names the poste that emitted it."""
    if relay is None:
        return "un poste relais"
    return relay.hostname or str(relay.id)


__all__ = [
    "ClaimedWake",
    "WakeBatch",
    "claim_wakes",
    "close_wakes_for_awake_machine",
    "count_online_peers",
    "may_claim",
    "open_batch",
    "open_wake_for",
    "peer_clause",
    "peer_key",
    "queue_relayed_wake",
    "relay_label",
    "relay_on_site",
    "relay_version_trusted",
    "same_subnet",
    "shares_wire",
    "site_evidence",
    "target_site",
    "verification",
]
