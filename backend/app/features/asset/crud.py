"""Assets around a poste: read, written, moved on a merge, and the clauses
the list, the dashboard and the alerts read them through."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Date, and_, case, cast, func, not_, update
from sqlalchemy.sql.elements import ColumnElement
from sqlmodel import col, exists, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.features.asset.models import Asset, AssetKind, AssetStatus
from app.features.base import utcnow
from app.features.machine.models import Machine


async def for_machine(session: AsyncSession, machine_id: uuid.UUID) -> Asset | None:
    return (
        await session.exec(select(Asset).where(col(Asset.machine_id) == machine_id))
    ).first()


async def by_token(session: AsyncSession, token: str) -> Asset | None:
    return (
        await session.exec(select(Asset).where(col(Asset.public_token) == token))
    ).first()


def retired_clause() -> ColumnElement[bool]:
    """Postes whose asset is retired — out of the parc."""
    return exists().where(
        col(Asset.machine_id) == col(Machine.id),
        col(Asset.status) == AssetStatus.RETIRED,
    )


def in_parc_clause() -> ColumnElement[bool]:
    """Postes still in the parc: every poste but the retired ones (a poste
    with no asset at all is in the parc)."""
    return not_(retired_clause())


def in_parc_ids_clause(machine_id: Any) -> ColumnElement[bool]:
    """``in_parc_clause`` for a table that names its poste by ``machine_id``
    (a threat, an alert, a verification) without joining ``machines``."""
    return not_(
        exists().where(
            col(Asset.machine_id) == machine_id,
            col(Asset.status) == AssetStatus.RETIRED,
        )
    )


def _asset_date_expr(column: Any) -> ColumnElement[date | None]:
    """One date of a poste's asset, as SQL: NULL without an asset."""
    return (
        select(column)
        .where(col(Asset.machine_id) == col(Machine.id))
        .correlate(Machine)
        .scalar_subquery()
    )


# A date a poste reports about itself is read as its age only from here on:
# a BIOS dated 1980 or a Windows « installed » in 1970 is a clock that was
# never set, not a poste of forty years.
ESTIMATE_FLOOR = date(2000, 1, 1)

# Where an age comes from, most trusted first. The first two are written by a
# person; the others are the estimate, read off the poste.
AGE_SOURCES = ("commissioning", "purchase", "bios", "os_install", "first_seen")


@dataclass(frozen=True)
class AgeReference:
    """The date a poste's age counts from, and what says so."""

    date: date
    source: str

    @property
    def estimated(self) -> bool:
        return self.source not in ("commissioning", "purchase")


def _plausible(value: date | None, today: date) -> date | None:
    if value is None or value < ESTIMATE_FLOOR or value > today:
        return None
    return value


def estimated_reference(machine: Machine, today: date) -> AgeReference | None:
    """A poste's age when nobody wrote it down: the earliest date the poste
    is known to have existed at. Its BIOS is dated at the factory — but a
    firmware update moves that date forward; Windows was installed at some
    point — but a reinstall or a feature update moves that one too; and the
    console saw it for the first time on a given day. Each says « it existed
    by then », so the earliest of the three is the closest to the truth, and
    still errs on the side of too young."""
    candidates = [
        ("bios", _plausible(machine.bios_date, today)),
        (
            "os_install",
            _plausible(
                machine.os_install_date.date() if machine.os_install_date else None,
                today,
            ),
        ),
        ("first_seen", _plausible(machine.first_seen.date(), today)),
    ]
    known = [(value, source) for source, value in candidates if value is not None]
    if not known:
        return None
    # ``min`` keeps the first of equal dates: the order above breaks ties.
    value, source = min(known, key=lambda pair: pair[0])
    return AgeReference(value, source)


def age_reference(
    machine: Machine, asset: Asset | None, today: date
) -> AgeReference | None:
    """The date a poste's age counts from — ``age_reference_expr``, in
    Python, with its source: when it was put in service, else when it was
    bought, else the estimate."""
    if asset is not None and asset.commissioning_date is not None:
        return AgeReference(asset.commissioning_date, "commissioning")
    if asset is not None and asset.purchase_date is not None:
        return AgeReference(asset.purchase_date, "purchase")
    return estimated_reference(machine, today)


def _plausible_expr(as_date: Any, today: date) -> ColumnElement[date | None]:
    return case((and_(as_date >= ESTIMATE_FLOOR, as_date <= today), as_date))


def _utc_date(column: Any) -> Any:
    """An instant's UTC day, whatever zone the session reads in — the day
    ``estimated_reference`` reads off the same instant."""
    return cast(func.timezone("UTC", column), Date)


def estimated_reference_expr(today: date) -> ColumnElement[date | None]:
    """``estimated_reference`` as SQL. LEAST ignores the NULLs (PostgreSQL)."""
    return func.least(
        _plausible_expr(col(Machine.bios_date), today),
        _plausible_expr(_utc_date(col(Machine.os_install_date)), today),
        _plausible_expr(_utc_date(col(Machine.first_seen)), today),
    )


def age_reference_expr(today: date) -> ColumnElement[date | None]:
    """The date a poste's age counts from: when it was put in service, when
    that is known; else when it was bought; else the estimate read off the
    poste itself."""
    return func.coalesce(
        _asset_date_expr(col(Asset.commissioning_date)),
        _asset_date_expr(col(Asset.purchase_date)),
        estimated_reference_expr(today),
    )


def aging_clause(now: datetime, years: int) -> ColumnElement[bool]:
    """Postes older than ``years`` — the renewal plan's figure, counted from
    ``age_reference_expr``."""
    cutoff = (now - timedelta(days=365 * years)).date()
    return age_reference_expr(now.date()) < cutoff


# What a duplicate's asset can fill in on the kept record's, field by field.
_PURCHASE_FIELDS = (
    "inventory_number",
    "condition",
    "purchase_date",
    "commissioning_date",
    "supplier",
    "order_reference",
    "warranty_end",
    "purchase_price",
    "borrower",
    "loan_due",
    "notes",
)


_LOAN_FIELDS = ("borrower", "loan_due")


async def dropped_asset(
    session: AsyncSession, *, source_id: uuid.UUID, target_id: uuid.UUID
) -> Asset | None:
    """The duplicate's asset a merge into ``target_id`` will drop: there is
    one only when both records have their own (``move_to``)."""
    if await for_machine(session, target_id) is None:
        return None
    return await for_machine(session, source_id)


def dropped_asset_details(asset: Asset) -> dict[str, str | None]:
    """The audit line of an asset a merge drops: what it held, the price
    recorded as set, not its value — like every asset write."""

    def text(value: object) -> str | None:
        return None if value is None else str(value)

    return {
        "inventory_number": asset.inventory_number,
        "status": asset.status,
        "purchase_date": text(asset.purchase_date),
        "commissioning_date": text(asset.commissioning_date),
        "supplier": asset.supplier,
        "order_reference": asset.order_reference,
        "warranty_end": text(asset.warranty_end),
        "purchase_price": "•" if asset.purchase_price is not None else None,
        "borrower": asset.borrower,
        "loan_due": text(asset.loan_due),
    }


async def move_to(
    session: AsyncSession, *, source_id: uuid.UUID, target_id: uuid.UUID
) -> None:
    """A merge: the duplicate's asset follows the poste. When the kept record
    already has its own, the two describe one machine: the kept one wins,
    the duplicate's fills only what it leaves empty — the inventory number
    on the sticker among them — and is then dropped. Left unbound instead, it
    would be a nameless asset no confined account sees, holding its
    inventory number out of their reach. A label printed from the
    duplicate's token stops resolving: the kept one's is to be printed. The
    route records what the dropped asset held (``dropped_asset_details``)."""
    # Its peripherals follow too: they were plugged into one machine all along.
    await session.exec(
        update(Asset)
        .where(col(Asset.host_machine_id) == source_id)
        .values(host_machine_id=target_id)
    )
    target = await for_machine(session, target_id)
    source = await for_machine(session, source_id)
    if target is not None and source is not None:
        filled = {
            name: getattr(source, name)
            for name in _PURCHASE_FIELDS
            if getattr(target, name) is None
            and getattr(source, name) is not None
            # A loan means something only on an asset on loan.
            and (name not in _LOAN_FIELDS or target.status == AssetStatus.ON_LOAN)
        }
        # The inventory number is unique: the duplicate goes before the kept
        # record takes it.
        await session.delete(source)
        await session.flush()
        for name, value in filled.items():
            setattr(target, name, value)
        if filled:
            target.updated_at = utcnow()
            session.add(target)
        return
    await session.exec(
        update(Asset)
        .where(col(Asset.machine_id) == source_id)
        .values(machine_id=target_id)
    )


# --- Peripherals ------------------------------------------------------------------


async def peripherals_of(session: AsyncSession, machine_id: uuid.UUID) -> list[Asset]:
    """The equipment plugged into a poste, by kind then name."""
    rows = await session.exec(
        select(Asset)
        .where(col(Asset.host_machine_id) == machine_id)
        .order_by(col(Asset.kind), func.lower(func.coalesce(col(Asset.name), "")))
    )
    return list(rows.all())


@dataclass(frozen=True)
class DetectedScreen:
    """A screen as an agent read it off its EDID."""

    serial: str
    manufacturer: str | None = None
    model: str | None = None
    manufacture_year: int | None = None


async def attach_detected_screens(
    session: AsyncSession,
    machine: Machine,
    screens: list[DetectedScreen],
    now: datetime,
) -> list[tuple[Asset, bool]]:
    """File the screens an agent sees connected as peripherals of its poste;
    return the ones created or moved — with whether
    each was created — for the caller to record.

    A screen is known by its serial number among the screens — the one thing
    a person reads off the sticker and the EDID both carry. Known, it is
    attached here (it was moved, or entered by hand before any agent saw
    it) and only what was empty is filled in: what a person wrote stays.
    Unknown, it is created.

    Never detaches: a screen missing from today's list is a laptop off its
    dock or a screen switched off, and a person detaches what really left.
    """
    changed: list[tuple[Asset, bool]] = []
    for screen in screens:
        found = (
            await session.exec(
                select(Asset)
                .where(
                    col(Asset.kind) == AssetKind.SCREEN,
                    col(Asset.machine_id).is_(None),
                    func.lower(col(Asset.serial_number)) == screen.serial.lower(),
                )
                .order_by(
                    # Of two screens sharing a serial, the one of that make.
                    (
                        func.lower(func.coalesce(col(Asset.manufacturer), ""))
                        == (screen.manufacturer or "").lower()
                    ).desc(),
                    col(Asset.created_at),
                )
                .limit(1)
            )
        ).first()
        created = found is None
        if found is None:
            found = Asset(
                kind=AssetKind.SCREEN,
                name=screen.model or screen.manufacturer or screen.serial,
                serial_number=screen.serial,
                updated_by="agent",
            )
        moved = found.host_machine_id != machine.id
        if moved:
            found.host_machine_id = machine.id
            found.updated_at = now
            found.updated_by = "agent"
            # Seen plugged in: no longer on a shelf.
            if found.status == AssetStatus.IN_STOCK:
                found.status = AssetStatus.IN_SERVICE
            changed.append((found, created))
        for name in ("manufacturer", "model", "manufacture_year"):
            if getattr(found, name) is None:
                setattr(found, name, getattr(screen, name))
        found.detected_at = now
        session.add(found)
    return changed
