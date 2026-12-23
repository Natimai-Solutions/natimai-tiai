"""Store one reported inventory.

Replacement semantics throughout, like ``windows_update.replace_pending`` and
unlike ``threat.upsert_threats``: what is reported *is* the machine's current
hardware and software, so what is no longer reported has to go. ``first_seen``
is excluded from every update set — it is the only historical fact these tables
carry, and re-reporting the same disk every day must not reset it.
"""

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, event, exists, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Session, SessionTransaction
from sqlalchemy.util.concurrency import await_only, in_greenlet
from sqlmodel import SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.features.asset import crud as asset_crud
from app.features.audit import crud as audit
from app.features.base import utcnow
from app.features.counter.quota import Grant, engine_of
from app.features.inventory import budget
from app.features.inventory.models import (
    Disk,
    Gpu,
    MachineSoftware,
    MemoryModule,
    Nic,
    Software,
    Volume,
    WingetPackage,
)
from app.features.inventory.schemas import InventoryReport
from app.features.machine.models import Machine

security_log = logging.getLogger("app.security")

# Columns no upsert ever overwrites: the key it conflicted on, the machine it
# belongs to, and the date it was first seen.
_NEVER_UPDATED = frozenset({"machine_id", "first_seen"})


async def _replace_set(
    session: AsyncSession,
    model: type[SQLModel],
    *,
    constraint: str,
    key: str,
    machine_id: uuid.UUID,
    rows: list[dict[str, Any]],
) -> int:
    """Make one child table match what the agent reported, and return the count.

    Upsert what is there, then delete what is not — in that order, so a row that
    is still present is never briefly absent from the console.

    Rows whose key is empty are dropped: there is nothing to conflict on, and a
    blank key would collapse every such row onto one. Duplicates within the
    report are collapsed in Python because ``ON CONFLICT DO UPDATE`` raises
    "cannot affect row a second time" when one statement carries a key twice —
    which WMI does hand out (two volumes reported under the same letter on a
    machine mid-mount, two adapters sharing a MAC on a teamed NIC).
    """
    unique: dict[Any, dict[str, Any]] = {}
    for row in rows:
        if not row[key]:
            continue
        unique[row[key]] = row
    deduped = list(unique.values())

    if deduped:
        stmt = pg_insert(model).values(deduped)
        updatable = {
            name: stmt.excluded[name]
            for name in deduped[0]
            if name != key and name not in _NEVER_UPDATED
        }
        await session.exec(
            stmt.on_conflict_do_update(constraint=constraint, set_=updatable)
        )

    # Columns off the mapped table rather than off the class: the key is a
    # string here — this helper serves six tables that agree on nothing but
    # ``machine_id`` — and ``Table.c`` is how SQLAlchemy is asked for a column by
    # name.
    columns = model.__table__.c  # type: ignore[attr-defined]
    stale = delete(model).where(columns.machine_id == machine_id)
    if deduped:
        stale = stale.where(columns[key].not_in(list(unique)))
    await session.exec(stale)

    return len(deduped)


# Where a session keeps the catalogue budget it reserved and has not
# committed yet: (engine, grant) pairs.
_RESERVED = "software_entries_reserved"

# Give-backs finished on the event loop (``_give_back_now``), kept referenced
# until done.
_giving_back: set[asyncio.Task[None]] = set()


def _give_back_now(engine: AsyncEngine, grant: Grant) -> None:
    """Return ``grant`` to the budgets from a session event, which is sync
    code: run within the greenlet of the session call that ended the
    transaction (a rollback, a close), as the driver's own calls are — done
    before that call returns. Anywhere else, finished on the event loop."""
    if in_greenlet():
        await_only(budget.release(engine, grant))
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        security_log.warning(
            "software catalogue budget not given back (no event loop): %d units",
            grant.units,
        )
        return
    task = loop.create_task(budget.release(engine, grant))
    _giving_back.add(task)
    task.add_done_callback(_giving_back.discard)


async def _reserve_until_commit(
    session: AsyncSession, machine_key: str, wanted: int
) -> int | None:
    """Reserve catalogue entries for this poste, charged only if the
    session's transaction commits. How many were granted; None when the
    budgets could not be asked at all — nothing granted either, but not
    because the poste or the fleet spent them. Never raises for the budgets'
    sake.

    The budget is taken at once, committed apart (``budget.reserve``) — two
    heartbeats in flight, in this process or another, must not both be
    granted the same units — and given back when the transaction ends any
    other way than by a commit: a heartbeat that fails further down rolls
    its catalogue rows back, and must not have paid for them.
    """
    # The transaction whose end decides: begun now if it was not.
    await session.connection()
    try:
        grant = await budget.reserve(session, machine_key, wanted)
    except budget.Unavailable:
        # The budgets could not be asked — their connection refused or not
        # opened in time, their lock held by a process that froze. Nothing
        # granted: the list is cut as when the budget is spent, flagged
        # partial and asked for again later, which the agent already knows.
        # A heartbeat must not fail, nor wait, for the catalogue's
        # bookkeeping. Logged where it failed, once for all the postes.
        return None
    if grant is None:
        return 0
    sync = session.sync_session
    held: list[tuple[AsyncEngine, Grant]] | None = sync.info.get(_RESERVED)
    if held is None:
        held = sync.info[_RESERVED] = []
        reserved = held

        def keep(committed: Session) -> None:
            # A savepoint released is not the commit: only the outermost one.
            if not committed.in_nested_transaction():
                reserved.clear()

        def give_back(_ended: Session, transaction: SessionTransaction) -> None:
            if transaction.parent is not None:
                return
            pending = list(reserved)
            reserved.clear()
            for engine, spent in pending:
                _give_back_now(engine, spent)

        # On this session alone, and gone with it.
        event.listen(sync, "after_commit", keep)
        event.listen(sync, "after_transaction_end", give_back)
    held.append((engine_of(session), grant))
    return grant.units


async def _catalogue_ids(
    session: AsyncSession, triples: list[tuple[str, str, str]], machine_id: uuid.UUID
) -> dict[tuple[str, str, str], int]:
    """Ensure a catalogue row per (name, version, publisher), and return their ids.

    Two statements rather than one: ``ON CONFLICT DO NOTHING`` returns nothing
    for the rows that already existed, and on the second machine of a parc that
    is nearly all of them — so the ids have to be read back.

    The entries the catalogue does not hold yet are created within the
    poste's daily budget and the fleet's (``budget.software_quota``,
    ``software_fleet_quota``): beyond them they are left out — of the
    catalogue and of this poste's list — rather than let one token, or many
    forged ones, grow the shared catalogue without bound (audit S21). The
    budget is spent only if the transaction commits.
    """
    if not triples:
        return {}

    async def known() -> dict[tuple[str, str, str], int]:
        found = await session.exec(
            select(Software).where(
                tuple_(
                    col(Software.name), col(Software.version), col(Software.publisher)
                ).in_(triples)
            )
        )
        return {
            (s.name, s.version, s.publisher): s.id
            for s in found.all()
            if s.id is not None
        }

    ids = await known()
    new = [t for t in triples if t not in ids]
    if not new:
        return ids
    granted = await _reserve_until_commit(session, str(machine_id), len(new))
    if granted is None:
        # Not this poste's doing, and already said once (``quota.take``).
        return ids
    if granted < len(new):
        security_log.warning(
            "software catalogue budget exhausted for machine %s: %d new entries "
            "left out (budget left: %d for the poste, %d for the fleet)",
            machine_id,
            len(new) - granted,
            await budget.poste_budget_left(session, str(machine_id)),
            await budget.fleet_budget_left(session),
        )
    if not granted:
        return ids
    now = utcnow()
    rows = [
        {"name": name, "version": version, "publisher": publisher, "first_seen": now}
        for name, version, publisher in new[:granted]
    ]
    stmt = pg_insert(Software).values(rows)
    await session.exec(stmt.on_conflict_do_nothing(constraint="uq_software_identity"))
    return await known()


async def replace_software(
    session: AsyncSession, machine_id: uuid.UUID, reports: list[Any]
) -> bool:
    """Make this machine's software list match what was reported. Returns
    False when part of it was left out (the catalogue budget ran out).

    Entries without a name are dropped — the registry carries plenty, and
    "Applications et fonctionnalités" hides them for the same reason.
    """
    named = [r for r in reports if r.name]
    triples = sorted({(r.name, r.version, r.publisher) for r in named})
    ids = await _catalogue_ids(session, triples, machine_id)

    now = utcnow()
    rows: list[dict[str, Any]] = []
    for r in named:
        software_id = ids.get((r.name, r.version, r.publisher))
        if software_id is None:  # beyond the catalogue budget
            continue
        rows.append(
            {
                "machine_id": machine_id,
                "software_id": software_id,
                "install_date": r.install_date,
                "arch": r.arch,
                "source": r.source,
                "install_location": r.install_location,
                "first_seen": now,
                "last_seen": now,
            }
        )
    await _replace_set(
        session,
        MachineSoftware,
        constraint="uq_machine_software_identity",
        key="software_id",
        machine_id=machine_id,
        rows=rows,
    )
    return len(ids) == len(triples)


def _stamped(row: dict[str, Any], machine_id: uuid.UUID, now: Any) -> dict[str, Any]:
    """Add the columns every child row carries, whatever its table."""
    return {**row, "machine_id": machine_id, "first_seen": now, "last_seen": now}


async def apply_inventory(
    session: AsyncSession, machine: Machine, report: InventoryReport
) -> None:
    """Write one reported inventory onto a machine and its child tables.

    Lives here rather than inline in the heartbeat route, unlike the Defender
    and session blocks: this one is twenty-five columns and seven tables, and
    the route's job is to decide *whether* a block applies, not to spell out
    what each one means.

    The caller commits.
    """
    # Cardinality-one facts. Straight assignment and not conditional per field:
    # the block as a whole is what is optional (an absent block leaves everything
    # alone), and within a block a NULL is the agent saying it could not read
    # that one value — a motherboard serial the OEM never flashed does not stay
    # at the value some earlier agent guessed.
    machine.hw_manufacturer = report.hw_manufacturer
    machine.hw_model = report.hw_model
    machine.hw_serial = report.hw_serial
    machine.hw_chassis_type = report.hw_chassis_type
    machine.hw_is_virtual = report.hw_is_virtual
    machine.hw_hypervisor = report.hw_hypervisor
    machine.mb_manufacturer = report.mb_manufacturer
    machine.mb_model = report.mb_model
    machine.mb_serial = report.mb_serial
    machine.bios_vendor = report.bios_vendor
    machine.bios_version = report.bios_version
    machine.bios_date = report.bios_date
    machine.secure_boot = report.secure_boot
    machine.tpm_version = report.tpm_version
    machine.cpu_model = report.cpu_model
    machine.cpu_manufacturer = report.cpu_manufacturer
    machine.cpu_cores = report.cpu_cores
    machine.cpu_threads = report.cpu_threads
    machine.cpu_speed_mhz = report.cpu_speed_mhz
    machine.cpu_count = report.cpu_count
    machine.ram_total_mb = report.ram_total_mb
    machine.ram_slots_total = report.ram_slots_total
    machine.ram_slots_used = report.ram_slots_used
    machine.os_architecture = report.os_architecture
    machine.os_install_date = report.os_install_date
    machine.last_boot_time = report.last_boot_time

    now = utcnow()

    if report.memory_modules is not None:
        await _replace_set(
            session,
            MemoryModule,
            constraint="uq_inv_memory_machine_slot",
            key="slot",
            machine_id=machine.id,
            rows=[
                _stamped(m.model_dump(), machine.id, now) for m in report.memory_modules
            ],
        )
    if report.disks is not None:
        await _replace_set(
            session,
            Disk,
            constraint="uq_inv_disks_machine_device",
            key="device_id",
            machine_id=machine.id,
            rows=[_stamped(d.model_dump(), machine.id, now) for d in report.disks],
        )
    if report.volumes is not None:
        await _replace_set(
            session,
            Volume,
            constraint="uq_inv_volumes_machine_letter",
            key="letter",
            machine_id=machine.id,
            rows=[_stamped(v.model_dump(), machine.id, now) for v in report.volumes],
        )
        # Derived here, from the same list that was just stored, so the column
        # and the table can never disagree about one machine. A report that
        # names no system volume clears them rather than keeping a stale figure:
        # a disk figure nobody can date is worse than none.
        system = next((v for v in report.volumes if v.is_system), None)
        machine.system_volume_total_mb = system.total_mb if system else None
        machine.system_volume_free_mb = system.free_mb if system else None

    if report.nics is not None:
        await _replace_set(
            session,
            Nic,
            constraint="uq_inv_nics_machine_key",
            key="key",
            machine_id=machine.id,
            rows=[_stamped(n.model_dump(), machine.id, now) for n in report.nics],
        )
    if report.gpus is not None:
        await _replace_set(
            session,
            Gpu,
            constraint="uq_inv_gpus_machine_name",
            key="name",
            machine_id=machine.id,
            rows=[_stamped(g.model_dump(), machine.id, now) for g in report.gpus],
        )
    if report.monitors and not report.hw_is_virtual:
        attached = await asset_crud.attach_detected_screens(
            session,
            machine,
            [
                asset_crud.DetectedScreen(
                    serial=m.serial,
                    manufacturer=m.manufacturer,
                    model=m.model,
                    manufacture_year=m.manufacture_year,
                )
                for m in report.monitors
            ],
            now,
        )
        for asset, created in attached:
            audit.record(
                session,
                actor="agent",
                action="asset.create" if created else "asset.update",
                resource_type="asset",
                resource_id=str(asset.id),
                details={
                    "host_machine_id": str(machine.id),
                    "serial_number": asset.serial_number,
                    "model": asset.model,
                },
            )
    complete = True
    if report.software is not None:
        complete = await replace_software(session, machine.id, report.software)
        # Said on the poste, not only in a log: a list cut short reads like
        # any other in the console, and nothing else would complete it.
        machine.software_truncated_at = None if complete else now

    # Compliance readings (C5): applied with the block, absent means none.
    fw = report.firewall
    machine.firewall_domain = fw.domain if fw else None
    machine.firewall_private = fw.private if fw else None
    machine.firewall_public = fw.public if fw else None
    machine.local_admins = (
        [a.model_dump() for a in report.local_admins]
        if report.local_admins is not None
        else None
    )
    if report.winget_packages is not None:
        await _replace_set(
            session,
            WingetPackage,
            constraint="uq_inv_winget_machine_id",
            key="winget_id",
            machine_id=machine.id,
            rows=[
                _stamped(
                    {
                        "winget_id": p.id,
                        "name": p.name,
                        "version": p.version,
                        "available": p.available,
                    },
                    machine.id,
                    now,
                )
                for p in report.winget_packages
            ],
        )
        machine.winget_reported_at = now
    elif report.winget_reporting:
        # Switched on, and winget failed or timed out this once: yesterday's
        # reading is worth more than none.
        pass
    elif machine.winget_reported_at is not None:
        await session.exec(
            delete(WingetPackage).where(col(WingetPackage.machine_id) == machine.id)
        )
        machine.winget_reported_at = None

    # Written last, and only once everything above landed: the pair is what says
    # "the console's picture of this machine is this inventory, taken then". A
    # hash stored ahead of a failed write would have the next cycle skip the
    # repair (see the short-circuit in the heartbeat route).
    # Not stored when the software list was cut short: the same report sent
    # again (an agent restart) is applied again, within the next budget.
    machine.inventory_hash = (report.hash or None) if complete else None
    machine.inventory_last_seen = now


async def purge_orphan_software(session: AsyncSession, older_than: datetime) -> int:
    """Drop the catalogue entries no poste has installed any more, first seen
    before ``older_than``. The catalogue is shared and fed by every agent's
    report: without this it only ever grows (audit S21). Commits."""
    result = await session.exec(
        delete(Software)
        .where(col(Software.first_seen) < older_than)
        .where(~exists().where(col(MachineSoftware.software_id) == col(Software.id)))
    )
    await session.commit()
    return result.rowcount or 0
