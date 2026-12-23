"""Console-facing endpoints: list and inspect managed machines."""

import base64
import json
import math
import re
import uuid
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, computed_field
from sqlalchemy import (
    Subquery,
    and_,
    case,
    exists,
    false,
    func,
    literal,
    or_,
    true,
)
from sqlalchemy.sql.elements import ColumnElement, UnaryExpression
from sqlmodel import col, select

from app.api import machine_export
from app.api.csv_export import csv_response
from app.api.deps import (
    CurrentPermissions,
    CurrentScope,
    CurrentUser,
    ExportLanguage,
    SessionDep,
    require_permission,
)
from app.api.xlsx_export import xlsx_response
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.features.alert import crud as alert_crud
from app.features.alert.models import MachineAlert
from app.features.asset import crud as asset_crud
from app.features.asset import win11
from app.features.asset.models import Asset
from app.features.audit import crud as audit
from app.features.base import contains, utcnow
from app.features.check import crud as check_crud
from app.features.check.models import MachineCheck
from app.features.command import texts as command_texts
from app.features.compliance import crud as compliance_crud
from app.features.compliance.checks import Check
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
from app.features.license import crud as license_crud
from app.features.license.models import License
from app.features.machine import crud as machine_crud
from app.features.machine import token_rotation
from app.features.machine.agent_version import FleetVersions, fleet_versions
from app.features.machine.fingerprint import trustworthy_smbios_uuid
from app.features.machine.models import Machine
from app.features.machine.status import (
    MachineStatus,
    ScanFilter,
    WindowsUpdateFilter,
    agent_outdated_clause,
    disk_free_percent,
    effective_signature_age,
    effective_up_to_date,
    is_online,
    low_disk_clause,
    online_clause,
    ram_clause,
    reenroll_pending_clause,
    scan_clause,
    status_clause,
    windows_update_clause,
)
from app.features.maintenance import policy as maintenance_policy
from app.features.maintenance.policy import MaintenanceState
from app.features.package import crud as package_crud
from app.features.room import crud as room_crud
from app.features.room.models import Building, Room
from app.features.setting import crud as setting_crud
from app.features.setting.crud import FleetPolicy, MaintenancePolicy, UsagePolicy
from app.features.threat.models import Threat
from app.features.usage import crud as usage_crud
from app.features.usage.models import SECONDS_PER_HOUR
from app.features.user.models import Language, User
from app.features.user.permissions import Action, Resource, has_permission
from app.features.user.scope import Scope, machine_clause, machine_visible, restrict
from app.features.windows_update.models import WindowsUpdate
from app.features.wol import dispatch as wol_dispatch

router = APIRouter(
    prefix="/machines",
    tags=["machines"],
    dependencies=[Depends(require_permission(Resource.MACHINE, Action.READ))],
)


class MachineOut(BaseModel):
    """Machine summary for the console list/detail views."""

    id: uuid.UUID
    machine_uuid: str
    hostname: str | None
    domain: str | None
    # The site, as the agent's configuration names it. In the list because it
    # is what the list is scanned by on a multi-site parc — "which postes are
    # at Tamanui" — and null for every poste whose deployment set none.
    location: str | None
    # Where the console placed the poste (``features/room``): its room, the
    # room's building, and the site those two resolve to. Defaults rather than
    # required, because a ``MachineOut`` is also built off a bare ``Machine``
    # (duplicate candidates); the list and the fiche fill them in.
    room_id: uuid.UUID | None = None
    room_name: str | None = None
    building_id: uuid.UUID | None = None
    building_name: str | None = None
    # The site the room says — its building's, or its own.
    room_location: str | None = None
    # The agent and the room disagree on the site. A finding, not a refusal:
    # it is what reveals a GPO aimed at the wrong OU or a poste moved without
    # its room. False when either side has no opinion.
    location_mismatch: bool = False
    # A verification somebody asked for is open on this poste. In the list
    # because it is what the list is filtered by to see what is waiting.
    check_open: bool = False
    check_assigned_to: str | None = None
    # What the directory read says of the agent's word
    # (plan-lecture-annuaire): verified / mismatch / unknown / stale.
    directory_status: str | None = None
    # The compliance summary the worker keeps (C5): « 7 sur 9 ».
    compliance_passed: int | None = None
    compliance_total: int | None = None
    # Maintenance, as it resolves for this poste (``maintenance/policy.py``):
    # when it is due, where it stands, who owns it. Null due = excluded.
    last_maintenance_at: datetime | None = None
    maintenance_due_at: datetime | None = None
    maintenance_state: str | None = None
    maintenance_owner: str | None = None
    ip_address: str | None
    os_version: str | None
    agent_version: str | None
    is_up_to_date: bool | None
    needs_verification: bool
    # Enrollment states an administrator has to act on, in the list and not
    # only on the fiche: a re-enrollment held for approval, and a revoked
    # token (``allow-reenroll`` lifts both).
    token_revoked: bool = False
    reenroll_requested: bool = False
    signature_version: str | None
    # Which antivirus guards the poste. In the list and not only in the detail:
    # on a mixed parc it is the column that explains an "outdated" Defender
    # reading, and the one people filter on. "" = no antivirus registered at all,
    # None = never reported (see the model).
    av_product_name: str | None
    av_product_enabled: bool | None
    av_product_signatures_up_to_date: bool | None
    av_product_is_defender: bool | None
    session_user_present: bool | None
    session_username: str | None
    # In the list and not only in the detail: "which postes are missing patches"
    # and "which are waiting on a restart" are the two questions this phase
    # exists to answer, and both are answered by scanning a column. NULL on the
    # count = never reported (see the model).
    wu_pending_count: int | None
    wu_reboot_required: bool
    # Three inventory fields in the list and not the twenty-five the fiche
    # shows: this payload serves a thousand rows, and the questions a list
    # answers are "quel modèle" and "lesquels n'ont plus de place". The rest is
    # one machine's business and lives in the detail.
    hw_model: str | None
    ram_total_mb: int | None
    system_volume_total_mb: int | None
    system_volume_free_mb: int | None
    last_seen: datetime
    # Hours on over the usage window (``usage_days`` on the list, the fiche's
    # own on the detail), to the tenth. None = the poste was enrolled inside
    # the window and has not had one to be used in; a poste never seen on in
    # it reads 0. Filled from the joined aggregate, never stored.
    usage_hours: float | None = None

    model_config = {"from_attributes": True}

    # Derived here rather than stored, and served rather than left to the client:
    # the cadence it is read against is a server setting, and computing it at
    # serialization time keeps the answer free of any client clock skew.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_online(self) -> bool:
        """Whether the agent has phoned home within the online window."""
        return is_online(self.last_seen, utcnow(), settings.OFFLINE_AFTER_SECONDS)


def _place(out: MachineOut, machine: Machine, placement: room_crud.Placement) -> None:
    """Fill a payload's room fields from a resolved placement."""
    room, building = placement.room, placement.building
    out.room_id = room.id if room else None
    out.room_name = room.name if room else None
    out.building_id = building.id if building else None
    out.building_name = building.name if building else None
    out.room_location = placement.location
    out.location_mismatch = room_crud.location_mismatch(
        machine.location, placement.location
    )


def _reenroll_pending(machine: Machine) -> bool:
    """Python twin of ``status.reenroll_pending_clause``."""
    return machine.reenroll_requested_at is not None and not machine.token_revoked


def _enrollment_state(out: MachineOut, machine: Machine) -> None:
    """Fill the payload's derived enrollment flag."""
    out.reenroll_requested = _reenroll_pending(machine)


def _machine_out(
    machine: Machine,
    room: Room | None,
    building: Building | None,
    check: MachineCheck | None = None,
    names: dict[uuid.UUID, str] | None = None,
    policy: MaintenancePolicy | None = None,
    now: datetime | None = None,
    fleet: FleetPolicy | None = None,
    orphaned: AbstractSet[uuid.UUID] = frozenset(),
) -> MachineOut:
    """A list row, with its placement, open request and maintenance standing
    as the joined query and the policy give them."""
    out = MachineOut.model_validate(machine)
    _enrollment_state(out, machine)
    if fleet is not None:
        # Judged now, not at the last heartbeat (``effective_up_to_date``).
        out.is_up_to_date = effective_up_to_date(
            machine, now or utcnow(), fleet.signature_max_age_days
        )
    _place(out, machine, room_crud.Placement(room=room, building=building))
    if check is not None:
        out.check_open = True
        # An assignee who no longer reaches the poste is nobody: the request
        # is « à prendre » here as in « Mes tâches » (``orphaned_open_checks``).
        if check.assigned_to_id and names and check.id not in orphaned:
            out.check_assigned_to = names.get(check.assigned_to_id)
    if policy is not None:
        res = maintenance_policy.resolve(machine, room, policy, now or utcnow())
        out.last_maintenance_at = machine.last_maintenance_at
        out.maintenance_due_at = res.due_at
        out.maintenance_state = res.state.value
        out.maintenance_owner = (
            names.get(res.owner_id) if names and res.owner_id else None
        )
    return out


async def _orphaned_checks(session: SessionDep, rows: Sequence[Any]) -> set[uuid.UUID]:
    """The rows' open requests whose assignee no longer reaches the poste."""
    return await check_crud.orphaned_open_checks(
        session,
        check_ids=[
            check.id
            for _m, _room, _b, check, _seconds in rows
            if check is not None and check.assigned_to_id
        ],
    )


def _owner_ids(rows: list[Any], policy: MaintenancePolicy) -> set[uuid.UUID]:
    """Every account a page's rows may name: assignees, owners at each level."""
    ids: set[uuid.UUID] = set()
    if policy.owner_id:
        ids.add(policy.owner_id)
    for m, room, _b, check, _seconds in rows:
        if m.maintenance_owner_id:
            ids.add(m.maintenance_owner_id)
        if room is not None and room.maintenance_owner_id:
            ids.add(room.maintenance_owner_id)
        if check is not None and check.assigned_to_id:
            ids.add(check.assigned_to_id)
    return ids


async def _assignee_names(
    session: SessionDep, checks: list[MachineCheck | None]
) -> dict[uuid.UUID, str]:
    """Display names of the accounts the page's open requests are assigned to."""
    ids = {c.assigned_to_id for c in checks if c is not None and c.assigned_to_id}
    return await setting_crud.user_names(session, ids)


class PendingUpdateOut(BaseModel):
    """An update WUA reports as applicable and not yet installed on this machine."""

    id: int
    update_id: str
    kb: str | None
    title: str
    severity: str | None
    type: str
    categories: str | None
    is_downloaded: bool
    size_mb: float | None
    first_seen: datetime
    last_seen: datetime

    model_config = {"from_attributes": True}


class MemoryModuleOut(BaseModel):
    """One physical memory stick."""

    id: int
    slot: str
    capacity_mb: int | None
    type: str | None
    speed_mhz: int | None
    manufacturer: str | None
    serial: str | None
    form_factor: str | None

    model_config = {"from_attributes": True}


class DiskOut(BaseModel):
    """One physical drive."""

    id: int
    device_id: str
    model: str | None
    serial: str | None
    firmware: str | None
    media_type: str | None
    bus_type: str | None
    size_mb: int | None
    health_status: str | None
    is_removable: bool

    model_config = {"from_attributes": True}


class VolumeOut(BaseModel):
    """One fixed logical volume.

    ``used_mb`` is not here either: the console subtracts. Two figures that can
    contradict each other about one number is what deriving avoids.
    """

    id: int
    letter: str
    label: str | None
    filesystem: str | None
    total_mb: int | None
    free_mb: int | None
    is_system: bool
    encryption_status: str | None

    model_config = {"from_attributes": True}


class NicOut(BaseModel):
    """One network adapter.

    The elected address is on the machine itself (``ip_address``,
    ``mac_address``) and is *not* one of these rows: it is re-read every
    heartbeat because it is the wake target, while this list is a day old.
    """

    id: int
    name: str | None
    mac: str | None
    type: str | None
    speed_mbps: int | None
    is_up: bool
    is_virtual: bool
    ip_address: str | None
    ip_prefix_length: int | None
    is_dhcp: bool | None
    gateway: str | None
    driver_version: str | None

    model_config = {"from_attributes": True}


class GpuOut(BaseModel):
    """One display adapter."""

    id: int
    name: str
    chipset: str | None
    memory_mb: int | None
    driver_version: str | None
    driver_date: date | None
    resolution: str | None

    model_config = {"from_attributes": True}


class InstalledSoftwareOut(BaseModel):
    """One program installed on this machine, catalogue identity included.

    ``software_id`` rides along because it is the parc-wide handle: it is what
    "qui d'autre a ce logiciel" is asked with, and what a deployed package will
    hang on.
    """

    software_id: int
    name: str
    version: str
    publisher: str
    install_date: date | None
    arch: str | None
    source: str | None
    install_location: str | None
    first_seen: datetime


class OpenCheckOut(BaseModel):
    id: uuid.UUID
    requested_by: str
    assigned_to_id: uuid.UUID | None
    assigned_to_name: str | None
    # False when the assignee no longer reaches the poste: the request is
    # « à prendre », and the fiche says who had it and why it is free again.
    assignee_reachable: bool = True
    instructions: str | None
    # Coded instructions of a request the server opened for an alert.
    instructions_code: str | None = None
    instructions_params: dict[str, Any] | None = None
    created_at: datetime


class Windows11Out(BaseModel):
    """Whether the hardware can take Windows 11 (``asset.win11.readiness``):
    a verdict and each part — ok, fail, check, unknown."""

    verdict: str
    tpm: str
    ram: str
    disk: str
    architecture: str
    secure_boot: str
    processor: str


class ComplianceCheckOut(BaseModel):
    """One compliance check of the fiche, computed live (C5)."""

    check: str
    state: str
    detail: dict[str, Any] = {}


class WingetPackageOut(BaseModel):
    winget_id: str
    name: str | None
    version: str | None
    available: str | None

    model_config = {"from_attributes": True}


class HardwareAgeOut(BaseModel):
    """The date a poste's age counts from (``asset.crud.age_reference``) —
    the one the renewal filter reads — and what says so: ``commissioning`` or
    ``purchase`` when a person wrote it on the asset, else an estimate read
    off the poste (``bios``, ``os_install``, ``first_seen``)."""

    reference_date: date
    source: Literal["commissioning", "purchase", "bios", "os_install", "first_seen"]
    estimated: bool


class MachineDetailOut(MachineOut):
    """Full machine detail (Defender state, session type, fingerprint, times)."""

    hardware_age: HardwareAgeOut | None = None
    windows11: Windows11Out | None = None
    # C5: the checks, live, and the readings behind the two new ones.
    compliance: list[ComplianceCheckOut] = []
    firewall_domain: bool | None = None
    firewall_private: bool | None = None
    firewall_public: bool | None = None
    local_admins: list[dict[str, Any]] | None = None
    winget_reported_at: datetime | None = None
    winget_packages: list[WingetPackageOut] = []
    # The directory, as a reader read it, beside what the agent declares.
    dir_distinguished_name: str | None = None
    dir_ou: str | None = None
    dir_location: str | None = None
    directory_domain_sid: str | None = None
    directory_reader: bool = False
    directory_reader_since: datetime | None = None
    # DIRECTORY_VERIFY, for the fiche to offer the designation or not.
    directory_mode: str = "off"

    # The window ``usage_hours`` covers on the fiche: the console's setting.
    usage_days: int | None = None
    rtp_enabled: bool | None
    av_enabled: bool | None
    signature_last_updated: datetime | None
    signature_age_days: int | None
    last_quick_scan: datetime | None
    last_full_scan: datetime | None
    running_mode: str | None
    session_state: str | None
    session_is_remote: bool | None
    wu_last_search: datetime | None
    wu_last_install: datetime | None
    # In the detail and not in the list: nobody scans a fleet by hardware
    # address, but on one poste it is what says whether the wake button can do
    # anything at all — and it is the first thing to check against the switch
    # when a wake did not work.
    mac_address: str | None
    # The mask the poste reported for ``ip_address``. Shown next to it — an
    # address without its mask does not say which network it is on — and it is
    # what the wake broadcasts to. NULL = never reported, and the wake then falls
    # back on the server's configured default.
    ip_prefix_length: int | None
    machine_guid: str | None
    smbios_uuid: str | None
    tpm_ek_hash: str | None
    # What the domain says about the poste, as its agent last read it. On the
    # fiche whatever ROOM_SOURCE says: it is what a directory-driven placement
    # reads, and what explains one.
    ad_distinguished_name: str | None
    ad_ou: str | None
    ad_ou_dn: str | None
    ad_location: str | None
    # The verification request open on this poste, if any: who asked, who is
    # asked, what to look at. The banner of the fiche.
    open_check: OpenCheckOut | None = None
    # Lets the console show that a poste is cut off and offer the only way
    # back: « autoriser le ré-enrôlement » (the fleet secret no longer clears
    # a revocation on its own).
    token_revoked: bool
    # A re-enrollment held for approval: the fleet secret was presented for
    # this identity while it still had a live token. Shown with its source
    # address so the administrator can tell a reinstall from an impostor.
    reenroll_requested_at: datetime | None
    reenroll_requested_ip: str | None
    first_seen: datetime
    created_at: datetime
    updated_at: datetime
    # Embedded rather than served from a /machines/{id}/updates of its own: the
    # list is a few dozen rows, it is only ever read next to the state above, and
    # a second round trip would only make the page load in two steps.
    pending_updates: list[PendingUpdateOut] = []

    # --- Inventory. Cardinality-one facts as columns, the rest as lists.
    hw_manufacturer: str | None
    hw_serial: str | None
    hw_chassis_type: str | None
    hw_is_virtual: bool
    hw_hypervisor: str | None
    mb_manufacturer: str | None
    mb_model: str | None
    mb_serial: str | None
    bios_vendor: str | None
    bios_version: str | None
    bios_date: date | None
    secure_boot: bool | None
    tpm_version: str | None
    cpu_model: str | None
    cpu_manufacturer: str | None
    cpu_cores: int | None
    cpu_threads: int | None
    cpu_speed_mhz: int | None
    cpu_count: int | None
    ram_slots_total: int | None
    ram_slots_used: int | None
    os_architecture: str | None
    os_install_date: datetime | None
    last_boot_time: datetime | None
    # Deliberately not last_seen: a poste seen a minute ago whose inventory is
    # three weeks old is an anomaly the console has to be able to show.
    inventory_last_seen: datetime | None
    # The software list below is partial: the catalogue budget ran out while
    # it was applied, and the rest is taken when the agent sends it again.
    software_truncated: bool = False
    memory_modules: list[MemoryModuleOut] = []
    disks: list[DiskOut] = []
    volumes: list[VolumeOut] = []
    nics: list[NicOut] = []
    gpus: list[GpuOut] = []
    # The software list rides along with the rest for the same reason as the
    # pending updates: it is read on this page and nowhere else, and a few
    # hundred rows do not deserve a round trip of their own.
    software: list[InstalledSoftwareOut] = []
    # The version this poste's agent is measured against — the highest one on
    # the parc, or the configured one (see ``agent_version``). Served with the
    # fiche so "0.4.1" can be read as "behind 0.5.0" rather than as a string.
    agent_latest_version: str | None = None


class MachineList(BaseModel):
    """Paginated machine list."""

    items: list[MachineOut]
    total: int
    page: int
    page_size: int
    # Same reference as on the fiche, once per page rather than per row: the
    # list flags the postes below it, and a thousand rows carrying the same
    # string would be a thousand copies of one fact.
    agent_latest_version: str | None = None
    # The window ``usage_hours`` was counted over, in days: the one the request
    # asked for, else the console's setting. Served so the column header says
    # « Allumé (7 j) » without the console guessing the setting.
    usage_days: int
    # The console's two usage thresholds, so the list's « Utilisation »
    # filter offers the dashboard's own questions without a second request
    # for the whole dashboard.
    usage_low_hours: int
    usage_high_hours: int


# The list's sortable columns, keyed by their API field names. A dict lookup
# rather than getattr on user input: anything outside it is a 422, not an
# ORDER BY built from a request.
MachineSortField = Literal[
    "hostname",
    "domain",
    "location",
    # The console's placement, off the joined tables: grouping a parc by room
    # is what the column is for.
    "building",
    "room",
    # When the poste is next due: the "what do I do this week" sort. Needs
    # the policy, so ``_sort_key`` takes it.
    "maintenance_due_at",
    "av_product_name",
    "wu_pending_count",
    "session_user_present",
    "last_seen",
    # Inventory. "quel modèle" and "lequel n'a plus de place" are the two the
    # list is sorted by; the free space is a *percentage*, because 40 Go left on
    # a 4 To disk and on a 128 Go SSD are not the same news.
    "hw_model",
    "ram_total_mb",
    "disk_free_percent",
    # The agent's version, ordered the way a human reads one ("0.10.0" after
    # "0.9.0"): the sort the morning after a deployment, stragglers first.
    "agent_version",
    # Hours on over the usage window: « les moins utilisés d'abord ». Needs
    # the window, so ``_sort_key`` takes it.
    "usage_hours",
    # The compliance checks failed (C5): « les moins conformes d'abord ».
    "compliance_failed",
]

# Sorted case-folded: under a C collation "ZEUS" would otherwise come before
# "alpha", which no reader of a hostname column expects.
_CASEFOLD_SORT_FIELDS = {
    "hostname",
    "domain",
    "location",
    "av_product_name",
    "hw_model",
}


def _agent_version_rank(versions: FleetVersions | None) -> Any:
    """The agent version as a sortable rank.

    A version compare has no honest translation into an ORDER BY — a string
    sort puts "0.10.0" before "0.9.0" — but a parc only ever carries a handful
    of distinct versions, so they are ranked in Python and handed to SQL as a
    CASE: the lowest version gets 0, the reference the highest rank. A poste
    with no version reported falls through to NULL, which the clause puts
    last in both directions like every other absence.
    """
    names = [name for name, _ in versions.counts] if versions else []
    if not names:
        return col(Machine.agent_version)
    # ``counts`` is newest first; the rank must grow with the version.
    ranks = {name: rank for rank, name in enumerate(reversed(names))}
    return case(ranks, value=col(Machine.agent_version), else_=None)


@dataclass(frozen=True)
class UsageWindow:
    """The usage window a request reads: its width, where it starts, and the
    per-poste aggregate over it — built once, shared by the join, the filter,
    the sort and the rows, so the four cannot disagree on a boundary."""

    days: int
    start: datetime
    seconds: Subquery
    # The console's thresholds, whatever window the request chose.
    low_hours: int
    high_hours: int


def _usage_window(policy: UsagePolicy, days: int | None) -> UsageWindow:
    """The requested window, or the console's (``usage.window_days``)."""
    if days is None:
        days = policy.window_days
    start = usage_crud.window_start(utcnow(), days)
    return UsageWindow(
        days=days,
        start=start,
        seconds=usage_crud.seconds_by_machine(start),
        low_hours=policy.low_hours,
        high_hours=policy.high_hours,
    )


def _sort_key(
    field: MachineSortField,
    policy: MaintenancePolicy | None = None,
    versions: FleetVersions | None = None,
    usage: UsageWindow | None = None,
) -> Any:
    """The expression a sort orders by.

    Expressions and not columns, since this one was extended: the free-space
    percentage is derived from two columns and has none of its own, and it has
    to be sortable like any other.
    """
    if field == "disk_free_percent":
        return disk_free_percent()
    if field == "compliance_failed":
        return col(Machine.compliance_total) - col(Machine.compliance_passed)
    if field == "agent_version":
        return _agent_version_rank(versions)
    if field == "usage_hours" and usage is not None:
        return usage_crud.usage_hours_expr(usage.seconds, usage.start)
    if field == "maintenance_due_at" and policy is not None:
        return maintenance_policy.due_expr(policy)
    if field == "building":
        return func.lower(col(Building.name))
    if field == "room":
        return func.lower(col(Room.name))
    column = col(getattr(Machine, field))
    return func.lower(column) if field in _CASEFOLD_SORT_FIELDS else column


def _sort_clause(
    field: MachineSortField,
    descending: bool,
    policy: MaintenancePolicy | None = None,
    versions: FleetVersions | None = None,
    usage: UsageWindow | None = None,
) -> UnaryExpression[Any]:
    """ORDER BY expression for one sortable column.

    NULLs last in both directions: "never reported" is an absence, not a value,
    and it must not lead the list whichever way the reader flips the arrow.
    """
    key: Any = _sort_key(field, policy, versions, usage)
    ordered: UnaryExpression[Any] = key.desc() if descending else key.asc()
    return ordered.nulls_last()


# Characters a hand-typed MAC may carry between its bytes (Windows hyphenates,
# Cisco dots) — stripped before matching against the stored colon form.
_MAC_SEARCH_STRIP = str.maketrans("", "", ":-. ")
_HEX = re.compile(r"[0-9A-Fa-f]+")


def _search_clause(search: str) -> ColumnElement[bool]:
    """The free-search predicate: hostname, UUID, IP, antivirus — and MAC.

    The MAC leg compares hex-only forms on both sides, so "AA-BB-CC" and
    "aabb.cc" find the stored "AA:BB:CC:…" — the value on screen is whatever
    tool the administrator read it from (a switch, ipconfig), never this
    console's own notation. Only added when the term reads as hex at all: a
    hostname search must not pay for a REPLACE() over the whole fleet.
    """
    clauses = [
        contains(col(Machine.hostname), search),
        contains(col(Machine.machine_uuid), search),
        # Searchable too: going from an address in a firewall or DHCP
        # log back to the machine is the everyday use of this field.
        contains(col(Machine.ip_address), search),
        # And from a vendor name: "which postes still run the antivirus
        # we are migrating off?" is the question a mixed parc asks.
        contains(col(Machine.av_product_name), search),
    ]
    compact = search.translate(_MAC_SEARCH_STRIP)
    # Hex digits and nothing else: ``int(x, 16)`` also takes "_" (PEP 515),
    # "0x", a sign and spaces, and "_" is a LIKE wildcard (audit S26).
    # Escaped all the same.
    if _HEX.fullmatch(compact):
        clauses.append(
            contains(func.replace(col(Machine.mac_address), ":", ""), compact)
        )
    return or_(*clauses)


ExactFacet = Literal[
    "antivirus", "os_version", "hw_model", "hw_manufacturer", "cpu_model"
]
_EXACT_FACETS: frozenset[str] = frozenset(
    ("antivirus", "os_version", "hw_model", "hw_manufacturer", "cpu_model")
)


@dataclass(frozen=True)
class MachineFilters:
    """Every facet the machine list understands.

    A dataclass rather than a dozen parameters threaded twice: the CSV export is
    the same query without the pagination, and an export that silently ignored
    half the filters the reader had set would be worse than no export at all.
    """

    # Where the caller may look (``user/scope.py``); not a facet the client
    # sets but one it cannot unset, carried here so the list and both exports
    # are narrowed by the same line of ``_filtered_machines``.
    scope: Scope | None = None
    search: str | None = None
    domain: str | None = None
    # Exact, like the domain: the dropdown feeds it values the fleet reported,
    # and "Lycée" as a substring would gather every lycée of the académie.
    location: str | None = None
    # The console's placement. ``room_id`` and ``building_id`` are exact;
    # ``without_room`` selects the postes nobody placed — the ones a manual
    # classification still has to file. ``location_mismatch`` is the finding
    # the rooms page counts: agent and room disagreeing on the site.
    room_id: uuid.UUID | None = None
    building_id: uuid.UUID | None = None
    without_room: bool | None = None
    location_mismatch: bool | None = None
    # A verification request is open (true) or not (false).
    check_open: bool | None = None
    # Where the poste stands on its maintenance cycle.
    maintenance_state: MaintenanceState | None = None
    antivirus: str | None = None
    os_version: str | None = None
    status: MachineStatus | None = None
    online: bool | None = None
    wu_status: WindowsUpdateFilter | None = None
    scan_type: ScanFilter | None = None
    scan_older_than_days: int = 7
    with_active_threats: bool | None = None
    hw_model: str | None = None
    hw_manufacturer: str | None = None
    # Inventory facets a renewal plan is drawn with: which processor, how much
    # memory, which kind of poste. The memory bounds are in whole GiB — the
    # unit anyone thinks in — and inclusive on both ends.
    cpu_model: str | None = None
    hw_chassis_type: str | None = None
    ram_min_gb: int | None = None
    ram_max_gb: int | None = None
    disk_free_below: int | None = None
    software_id: int | None = None
    # The agent itself. An exact version (the dropdown feeds fleet values), or
    # "behind the reference" — the question asked the morning after a
    # deployment, and the one that names the postes it has not reached.
    agent_version: str | None = None
    agent_outdated: bool | None = None
    # Usage over a sliding window: strictly fewer / strictly more hours on
    # than these, over ``usage_days`` (the console's setting when absent).
    # Bounds rather than a closed set of buckets: the dashboard's cards ask
    # the setting's two questions, the list is where any other one is asked.
    usage_days: int | None = None
    usage_hours_below: float | None = None
    usage_hours_above: float | None = None
    # Enrollment waiting on an administrator: a re-enrollment held for
    # approval ("pending"), or a revoked token ("revoked").
    enrollment: Literal["pending", "revoked"] | None = None
    # Hardware older than the parc's renewal threshold (``hardware_aging_years``)
    # — the dashboard's « À renouveler » card, as a list.
    hardware_aging: bool | None = None
    # Postes with an open alert: of one rule, or of any (« any »).
    alert: str | None = None
    # The status of a poste's asset; « none » for a poste without one.
    asset_status: str | None = None
    # Postes the inventory says cannot take Windows 11 (``asset.win11``).
    win11_blocked: bool | None = None
    # Compliance (C5): failing / passing / unknown, and one failed check.
    compliance: Literal["failing", "passing", "unknown"] | None = None
    compliance_check: Check | None = None
    # Postes winget would upgrade this program on (a winget id, C5).
    winget_outdated: str | None = None
    # The postes carrying a program a licence covers (C6): the licence
    # itself, read by the dependency, since its patterns make the clause.
    license_id: uuid.UUID | None = None
    license: License | None = None
    # The directory's verdict (plan-lecture-annuaire); « none »: not read.
    directory_status: (
        Literal["verified", "mismatch", "unknown", "stale", "contested", "none"] | None
    ) = None
    # Postes still in the parc (true) or retired (false) — the dashboard's
    # cards open their lists with it, as their figures leave retired postes
    # out.
    in_parc: bool | None = None
    # The text facets matched exactly rather than as a substring. The console
    # asks it for a value picked from its dropdown, so that « OptiPlex 7010
    # (12) » lists those 12 postes and not the « OptiPlex 7010 AIO » too; a
    # value typed by hand keeps the substring that gathers a whole range.
    exact: frozenset[ExactFacet] = frozenset()


def _exact_facets(raw: str | None) -> frozenset[ExactFacet]:
    """``exact=hw_model,cpu_model`` → the facets named; an unknown one is a 422
    rather than a filter silently broader than asked."""
    if not raw:
        return frozenset()
    names = {part.strip() for part in raw.split(",") if part.strip()}
    unknown = sorted(names - _EXACT_FACETS)
    if unknown:
        raise AppError(
            code=ErrorCode.REQUEST_VALIDATION_ERROR,
            status_code=422,
            message=f"Unknown facet in exact: {', '.join(unknown)}",
        )
    return frozenset(names)  # type: ignore[arg-type]


async def _license_filter(
    session: SessionDep, license_id: uuid.UUID | None
) -> License | None:
    """The licence a ``license_id`` filter names; an unknown one is a 404
    rather than a filter that silently matches nothing."""
    if license_id is None:
        return None
    lic = await session.get(License, license_id)
    if lic is None:
        raise AppError(
            code=ErrorCode.LICENSE_NOT_FOUND, status_code=404, message="No such licence"
        )
    return lic


def _alert_filter(raw: str | None) -> str | None:
    """``alert=any`` or a rule of the catalogue; another value is a 422
    rather than a filter that silently matches nothing."""
    if raw is None or raw == "any" or alert_crud.is_known_rule(raw):
        return raw
    raise AppError(
        code=ErrorCode.REQUEST_VALIDATION_ERROR,
        status_code=422,
        message=f"Unknown alert rule: {raw}",
    )


async def machine_filters(
    scope: CurrentScope,
    session: SessionDep,
    search: str | None = None,
    domain: str | None = None,
    location: str | None = None,
    room_id: uuid.UUID | None = None,
    building_id: uuid.UUID | None = None,
    without_room: bool | None = None,
    location_mismatch: bool | None = None,
    check_open: bool | None = None,
    maintenance_state: MaintenanceState | None = None,
    antivirus: str | None = None,
    os_version: str | None = None,
    status: MachineStatus | None = None,
    online: bool | None = None,
    wu_status: WindowsUpdateFilter | None = None,
    scan_type: ScanFilter | None = None,
    scan_older_than_days: int = Query(7, ge=1),
    with_active_threats: bool | None = None,
    hw_model: str | None = None,
    hw_manufacturer: str | None = None,
    cpu_model: str | None = None,
    hw_chassis_type: str | None = None,
    ram_min_gb: int | None = Query(None, ge=1),
    ram_max_gb: int | None = Query(None, ge=1),
    disk_free_below: int | None = Query(None, ge=1, le=100),
    software_id: int | None = None,
    agent_version: str | None = None,
    agent_outdated: bool | None = None,
    usage_days: int | None = Query(None, ge=1, le=90),
    usage_hours_below: float | None = Query(None, ge=0),
    usage_hours_above: float | None = Query(None, ge=0),
    enrollment: Literal["pending", "revoked"] | None = None,
    hardware_aging: bool | None = None,
    alert: str | None = Query(
        None, description="An alert rule, or 'any': postes with an open alert"
    ),
    asset_status: Literal[
        "in_stock", "in_service", "in_repair", "on_loan", "retired", "none"
    ]
    | None = None,
    win11_blocked: bool | None = None,
    compliance: Literal["failing", "passing", "unknown"] | None = None,
    compliance_check: Check | None = None,
    winget_outdated: str | None = Query(None, max_length=200),
    license_id: uuid.UUID | None = None,
    directory_status: Literal[
        "verified", "mismatch", "unknown", "stale", "contested", "none"
    ]
    | None = None,
    in_parc: bool | None = None,
    exact: str | None = Query(
        None,
        description="Comma-separated facets matched exactly: antivirus, "
        "os_version, hw_model, hw_manufacturer, cpu_model",
    ),
) -> MachineFilters:
    """The list's facets as query parameters, shared by the list and the exports.

    One dependency rather than the same twenty parameters declared three times:
    a facet added to the list and forgotten by an export would make the export
    silently broader than the screen the reader was looking at.
    """
    return MachineFilters(
        search=search,
        domain=domain,
        location=location,
        room_id=room_id,
        building_id=building_id,
        without_room=without_room,
        location_mismatch=location_mismatch,
        check_open=check_open,
        maintenance_state=maintenance_state,
        antivirus=antivirus,
        os_version=os_version,
        status=status,
        online=online,
        wu_status=wu_status,
        scan_type=scan_type,
        scan_older_than_days=scan_older_than_days,
        with_active_threats=with_active_threats,
        hw_model=hw_model,
        hw_manufacturer=hw_manufacturer,
        cpu_model=cpu_model,
        hw_chassis_type=hw_chassis_type,
        ram_min_gb=ram_min_gb,
        ram_max_gb=ram_max_gb,
        disk_free_below=disk_free_below,
        software_id=software_id,
        agent_version=agent_version,
        agent_outdated=agent_outdated,
        usage_days=usage_days,
        usage_hours_below=usage_hours_below,
        usage_hours_above=usage_hours_above,
        enrollment=enrollment,
        hardware_aging=hardware_aging,
        alert=_alert_filter(alert),
        asset_status=asset_status,
        win11_blocked=win11_blocked,
        compliance=compliance,
        compliance_check=compliance_check,
        winget_outdated=winget_outdated,
        license_id=license_id,
        license=await _license_filter(session, license_id),
        directory_status=directory_status,
        in_parc=in_parc,
        exact=_exact_facets(exact),
        scope=scope,
    )


FiltersDep = Annotated[MachineFilters, Depends(machine_filters)]


def _facet(column: Any, value: str, exact: bool) -> Any:
    """One text facet: the value itself when ``exact``, else a substring."""
    return col(column) == value if exact else contains(col(column), value)


def _room_location() -> Any:
    """The site a poste's room says, as SQL: its building's, else its own."""
    return func.coalesce(col(Building.location), col(Room.location))


def _mismatch_clause() -> Any:
    """Agent and room both name a site, and not the same one."""
    site = _room_location()
    return (
        col(Machine.location).is_not(None)
        & site.is_not(None)
        & (col(Machine.location) != site)
    )


def _filtered_machines(
    filters: MachineFilters,
    usage: UsageWindow,
    outdated: list[str] | None = None,
    policy: MaintenancePolicy | None = None,
    *,
    fleet: FleetPolicy,
) -> Any:
    """The machine SELECT with every requested facet applied.

    Returns ``(Machine, Room | None, Building | None, MachineCheck | None,
    seconds | None)`` rows: the placement, the open verification request and
    the seconds on over the usage window are joined in rather than fetched
    per row, because they are also what facets filter on and columns sort
    by. None of the joins multiplies rows: at most one open request per poste
    (partial unique index), and the usage aggregate is grouped by poste — so
    the pagination's COUNT over this statement is still a count of postes.

    ``outdated`` is the list of agent versions ranking below the reference,
    from ``fleet_versions`` — read by the caller, because this builds a
    statement and does not touch the database.
    """
    stmt = (
        select(Machine, Room, Building, MachineCheck)
        # A fifth column, past what ``select()`` types positionally.
        .add_columns(usage.seconds.c.seconds)
        .outerjoin(Room, col(Room.id) == col(Machine.room_id))
        .outerjoin(Building, col(Building.id) == col(Room.building_id))
        .outerjoin(
            MachineCheck,
            (col(MachineCheck.machine_id) == col(Machine.id))
            & (col(MachineCheck.closed_at).is_(None)),
        )
        .outerjoin(usage.seconds, usage_crud.join_condition(usage.seconds))
    )
    stmt = restrict(stmt, machine_clause(filters.scope))
    if filters.usage_hours_below is not None or filters.usage_hours_above is not None:
        stmt = stmt.where(
            usage_crud.usage_clause(
                usage.seconds,
                usage.start,
                hours_below=filters.usage_hours_below,
                hours_above=filters.usage_hours_above,
            )
        )
    if filters.asset_status is not None:
        if filters.asset_status == "none":
            stmt = stmt.where(~exists().where(col(Asset.machine_id) == col(Machine.id)))
        else:
            stmt = stmt.where(
                exists().where(
                    col(Asset.machine_id) == col(Machine.id),
                    col(Asset.status) == filters.asset_status,
                )
            )
    if filters.in_parc is not None:
        stmt = stmt.where(
            asset_crud.in_parc_clause()
            if filters.in_parc
            else asset_crud.retired_clause()
        )
    if filters.win11_blocked is not None:
        blocked = win11.blocked_clause()
        # The complement, not the negation: a NULL in the clause (a memory
        # not read) is « not blocked », not in neither list.
        stmt = stmt.where(blocked if filters.win11_blocked else blocked.is_not(true()))
    if filters.compliance is not None:
        stmt = stmt.where(compliance_crud.filter_clause(filters.compliance))
    if filters.compliance_check is not None:
        stmt = stmt.where(compliance_crud.check_clause(filters.compliance_check))
    if filters.directory_status is not None:
        stmt = stmt.where(
            col(Machine.directory_status).is_(None)
            if filters.directory_status == "none"
            else col(Machine.directory_status) == filters.directory_status
        )
    if filters.license is not None:
        stmt = stmt.where(license_crud.machine_clause(filters.license))
    if filters.winget_outdated is not None:
        stmt = stmt.where(
            exists().where(
                col(WingetPackage.machine_id) == col(Machine.id),
                col(WingetPackage.winget_id) == filters.winget_outdated,
                col(WingetPackage.available).is_not(None),
                col(WingetPackage.available) != "",
            )
        )
    if filters.alert is not None:
        open_alert = exists().where(
            col(MachineAlert.machine_id) == col(Machine.id),
            col(MachineAlert.resolved_at).is_(None),
        )
        if filters.alert != "any":
            open_alert = open_alert.where(col(MachineAlert.rule) == filters.alert)
        stmt = stmt.where(open_alert)
    if filters.check_open is not None:
        stmt = stmt.where(
            col(MachineCheck.id).is_not(None)
            if filters.check_open
            else col(MachineCheck.id).is_(None)
        )
    if filters.maintenance_state is not None and policy is not None:
        stmt = stmt.where(
            maintenance_policy.state_clause(filters.maintenance_state, policy, utcnow())
        )
    if filters.room_id is not None:
        stmt = stmt.where(col(Machine.room_id) == filters.room_id)
    if filters.building_id is not None:
        stmt = stmt.where(col(Room.building_id) == filters.building_id)
    if filters.without_room:
        stmt = stmt.where(col(Machine.room_id).is_(None))
    if filters.location_mismatch is not None:
        stmt = stmt.where(
            _mismatch_clause() if filters.location_mismatch else ~_mismatch_clause()
        )
    if filters.agent_version:
        # Equality, like the chassis kind: a version is a closed string the
        # dropdown feeds exactly, and "0.5" as a substring of "0.5.0" and
        # "10.5.0" alike would answer a question nobody asked.
        stmt = stmt.where(col(Machine.agent_version) == filters.agent_version)
    if filters.agent_outdated is not None:
        stmt = stmt.where(agent_outdated_clause(outdated or [], filters.agent_outdated))
    if filters.search:
        stmt = stmt.where(_search_clause(filters.search))
    if filters.domain:
        stmt = stmt.where(col(Machine.domain) == filters.domain)
    if filters.location:
        stmt = stmt.where(col(Machine.location) == filters.location)
    if filters.antivirus:
        # Substring rather than equality, unlike the domain filter: the dropdown
        # feeds it exact names from the fleet, but a hand-typed "eset" must find
        # "ESET Endpoint Security" too — vendors rename their products between
        # versions and a parc runs several at once.
        stmt = stmt.where(
            _facet(
                Machine.av_product_name, filters.antivirus, "antivirus" in filters.exact
            )
        )
    if filters.os_version:
        # Substring like the antivirus filter, and for the same reason: the
        # dropdown feeds exact values, but "Windows 10" typed by hand must
        # gather every build of it.
        stmt = stmt.where(
            _facet(
                Machine.os_version, filters.os_version, "os_version" in filters.exact
            )
        )
    if filters.hw_model:
        # Substring again: "OptiPlex" has to gather the 7010 and the 7020, which
        # is how a parc is actually reasoned about.
        stmt = stmt.where(
            _facet(Machine.hw_model, filters.hw_model, "hw_model" in filters.exact)
        )
    if filters.hw_manufacturer:
        stmt = stmt.where(
            _facet(
                Machine.hw_manufacturer,
                filters.hw_manufacturer,
                "hw_manufacturer" in filters.exact,
            )
        )
    if filters.cpu_model:
        # Substring like the model: "i5-8" gathers a whole generation, which is
        # the granularity a renewal plan reasons at.
        stmt = stmt.where(
            _facet(Machine.cpu_model, filters.cpu_model, "cpu_model" in filters.exact)
        )
    if filters.hw_chassis_type:
        # Equality: the agent normalises the kind to a short closed vocabulary
        # (desktop, laptop…), and "desktop" as a substring of nothing else.
        stmt = stmt.where(col(Machine.hw_chassis_type) == filters.hw_chassis_type)
    if filters.ram_min_gb is not None or filters.ram_max_gb is not None:
        stmt = stmt.where(ram_clause(filters.ram_min_gb, filters.ram_max_gb))
    if filters.disk_free_below is not None:
        stmt = stmt.where(low_disk_clause(filters.disk_free_below))
    if filters.software_id is not None:
        # The drill-down behind every row of the software catalogue. An EXISTS
        # and not a join: a machine carries one row per program, and joining
        # would return it once per match — here there is at most one, but the
        # shape is what keeps the pagination count honest.
        stmt = stmt.where(
            exists().where(
                (col(MachineSoftware.machine_id) == col(Machine.id))
                & (col(MachineSoftware.software_id) == filters.software_id)
            )
        )
    if filters.status is not None:
        stmt = stmt.where(
            status_clause(
                filters.status,
                utcnow(),
                fleet.inactive_after_days,
                fleet.signature_max_age_days,
            )
        )
    if filters.hardware_aging is not None:
        aging = asset_crud.aging_clause(utcnow(), fleet.hardware_aging_years)
        # « Not aging » is the complement, not the negation: a poste with no
        # date its age could count from is not known to be old, and NOT of a
        # NULL comparison left it out of both lists.
        stmt = stmt.where(aging if filters.hardware_aging else aging.is_not(true()))
    if filters.enrollment == "pending":
        stmt = stmt.where(reenroll_pending_clause())
    elif filters.enrollment == "revoked":
        stmt = stmt.where(col(Machine.token_revoked).is_(True))
    if filters.online is not None:
        # Its own axis, not a MachineStatus value: "allumé maintenant" must stay
        # combinable with the antivirus statuses — the everyday question is
        # "which postes are outdated *and* on, so a scan sent now will land".
        stmt = stmt.where(
            online_clause(filters.online, utcnow(), settings.OFFLINE_AFTER_SECONDS)
        )
    if filters.wu_status is not None:
        stmt = stmt.where(windows_update_clause(filters.wu_status))
    if filters.scan_type is not None:
        cutoff = utcnow() - timedelta(days=filters.scan_older_than_days)
        stmt = stmt.where(scan_clause(filters.scan_type, cutoff))
    if filters.with_active_threats is not None:
        # Same definition as the dashboard's "avec menaces" KPI: at least one
        # threat Defender has not dealt with. False selects the complement.
        active = exists().where(
            (col(Threat.machine_id) == col(Machine.id))
            & (col(Threat.status) == "active")
        )
        stmt = stmt.where(active if filters.with_active_threats else ~active)
    return stmt


@router.get("", response_model=MachineList)
async def list_machines(
    session: SessionDep,
    filters: FiltersDep,
    sort_by: MachineSortField | None = None,
    sort_desc: bool = True,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> MachineList:
    """List machines with optional search/domain/location/antivirus/OS/status
    filters, plus the two facets the dashboard cards link to (Windows Update state and
    the presence of an active threat), a scan-freshness facet — which postes no
    quick/full scan has visited within ``scan_older_than_days`` — and the
    inventory facets: model, manufacturer, processor, chassis kind, memory
    bounds in GiB, system volume below a percentage of free space, and
    "carries this program". Sortable on the console list's own columns; the
    default order is freshest contact first.
    """
    versions = await fleet_versions(session)
    policies = await setting_crud.policies(session)
    policy = policies.maintenance
    usage = _usage_window(policies.usage, filters.usage_days)
    stmt = _filtered_machines(
        filters, usage, versions.outdated, policy, fleet=policies.fleet
    )
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    # last_seen then id behind the requested column: ties must land on the same
    # page from one request to the next, or rows duplicate and vanish across
    # page boundaries.
    if sort_by is None:
        stmt = stmt.order_by(col(Machine.last_seen).desc(), col(Machine.id))
    else:
        stmt = stmt.order_by(
            _sort_clause(sort_by, sort_desc, policy, versions, usage),
            col(Machine.last_seen).desc(),
            col(Machine.id),
        )
    rows = await session.exec(stmt.offset((page - 1) * page_size).limit(page_size))
    page_rows = rows.all()
    names = await setting_crud.user_names(session, _owner_ids(page_rows, policy))
    orphaned = await _orphaned_checks(session, page_rows)
    now = utcnow()
    items = []
    for m, room, building, check, seconds in page_rows:
        out = _machine_out(
            m, room, building, check, names, policy, now, policies.fleet, orphaned
        )
        out.usage_hours = usage_crud.usage_hours(seconds, m.first_seen, usage.start)
        items.append(out)
    return MachineList(
        items=items,
        total=total or 0,
        page=page,
        page_size=page_size,
        agent_latest_version=versions.latest,
        usage_days=usage.days,
        usage_low_hours=usage.low_hours,
        usage_high_hours=usage.high_hours,
    )


# --- neighbours: the fiche's previous/next ----------------------------------
#
# The fiche walks the list it was opened from (audit T31). The neighbours are
# computed here, by keyset comparisons on the list's own ORDER BY, rather than
# by the console reading the list in blocks: a block-reader cannot see a poste
# that moved into a block it already read, and has to give up somewhere.


@dataclass(frozen=True)
class _OrderKey:
    """One component of the list's ORDER BY, as data the keyset reads."""

    expr: Any
    descending: bool
    # Where NULL sorts. ``list_machines`` writes no NULLS clause on its
    # tie-breakers, so they take PostgreSQL's default: last ascending, first
    # descending.
    nulls_last: bool

    def clause(self, *, reverse: bool = False) -> UnaryExpression[Any]:
        descending = self.descending != reverse
        nulls_last = self.nulls_last != reverse
        ordered: UnaryExpression[Any] = (
            self.expr.desc() if descending else self.expr.asc()
        )
        return ordered.nulls_last() if nulls_last else ordered.nulls_first()


def _list_order(
    sort_by: MachineSortField | None,
    sort_desc: bool,
    policy: MaintenancePolicy,
    versions: FleetVersions,
    usage: UsageWindow,
) -> list[_OrderKey]:
    """``list_machines``'s ORDER BY, component by component: the sort column
    (``_sort_clause``: NULLs last both ways), then last contact descending,
    then id. Kept in step with it by ``test_api_machines_neighbours``, which
    walks every sort field against the list's pages."""
    tie_breakers = [
        _OrderKey(col(Machine.last_seen), descending=True, nulls_last=False),
        _OrderKey(col(Machine.id), descending=False, nulls_last=True),
    ]
    if sort_by is None:
        return tie_breakers
    key = _sort_key(sort_by, policy, versions, usage)
    return [_OrderKey(key, descending=sort_desc, nulls_last=True), *tie_breakers]


@dataclass(frozen=True)
class _Known:
    """A position component known in Python (from a cursor), not in SQL."""

    value: Any


def _bound(column: Any, value: Any) -> Any:
    """A cursor's value as a parameter of the column's type (a bare ``True``
    would not compare with ``<``)."""
    return literal(value, type_=column.type)


def _is_null(x: Any) -> Any:
    if isinstance(x, _Known):
        return true() if x.value is None else false()
    return x.is_(None)


def _not_null(x: Any) -> Any:
    if isinstance(x, _Known):
        return false() if x.value is None else true()
    return x.is_not(None)


def _same(a: Any, b: Any) -> Any:
    """``a IS NOT DISTINCT FROM b``; a cursor's NULL needs no typed parameter."""
    if isinstance(a, _Known):
        a, b = b, a
    if isinstance(b, _Known):
        return a.is_(None) if b.value is None else a == _bound(a, b.value)
    return a.is_not_distinct_from(b)


def _less(a: Any, b: Any, descending: bool) -> Any:
    """``a`` strictly ahead of ``b`` in one direction, NULLs aside."""
    if descending:
        a, b = b, a
    if isinstance(b, _Known):
        return false() if b.value is None else a < _bound(a, b.value)
    if isinstance(a, _Known):
        return false() if a.value is None else b > _bound(b, a.value)
    return a < b


def _ahead(a: Sequence[Any], b: Sequence[Any], order: Sequence[_OrderKey]) -> Any:
    """Whether position ``a`` sorts strictly before position ``b``.

    The row comparison ``(k0, k1, …) < (p0, p1, …)`` spelled out per
    component, since each has its own direction and NULL placement: equal on
    every component before, and ahead on this one — NULL included, which is
    ahead of a value when NULLs sort first and behind it when they sort last.
    """
    terms = []
    for i, key in enumerate(order):
        if key.nulls_last:
            ahead = or_(
                and_(_not_null(a[i]), _is_null(b[i])), _less(a[i], b[i], key.descending)
            )
        else:
            ahead = or_(
                and_(_is_null(a[i]), _not_null(b[i])), _less(a[i], b[i], key.descending)
            )
        terms.append(and_(*(_same(a[j], b[j]) for j in range(i)), ahead))
    return or_(*terms)


def _cursor_value(value: Any) -> Any:
    """One position component as JSON, its Python type kept."""
    if isinstance(value, datetime):
        return {"t": value.isoformat()}
    if isinstance(value, Decimal):
        return {"n": str(value)}
    if isinstance(value, float):
        return {"f": repr(value)}
    if isinstance(value, uuid.UUID):
        return {"u": str(value)}
    return value


def _cursor_decode_value(raw: Any) -> Any:
    if isinstance(raw, dict) and len(raw) == 1:
        tag, text = next(iter(raw.items()))
        if isinstance(text, str):
            if tag == "t":
                return datetime.fromisoformat(text)
            if tag == "n":
                return Decimal(text)
            if tag == "f":
                return float(text)
            if tag == "u":
                return uuid.UUID(text)
    if raw is None or isinstance(raw, bool | int | str):
        return raw
    raise ValueError("unknown cursor value")


def _encode_cursor(sort_by: str | None, sort_desc: bool, values: Sequence[Any]) -> str:
    """Where a poste stood in a sort, to walk from there later: the values of
    every ORDER BY component but the id (which the route names)."""
    payload = {
        "s": sort_by or "",
        "d": sort_desc,
        "v": [_cursor_value(v) for v in values],
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(
    cursor: str, sort_by: str | None, sort_desc: bool, width: int
) -> list[Any] | None:
    """The values a cursor carries, or None when it belongs to another sort.

    Malformed is a 422; another sort's (or a version rank against a raw
    version, the day a parc's first versions come in) is not this walk's and
    is ignored — the poste's own place is used instead.
    """
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
        values = [_cursor_decode_value(v) for v in payload["v"]]
        same_sort = payload["s"] == (sort_by or "") and payload["d"] is sort_desc
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        # ArithmeticError: ``Decimal("abc")`` raises InvalidOperation, which
        # is no ValueError.
        raise AppError(
            code=ErrorCode.REQUEST_VALIDATION_ERROR,
            status_code=422,
            message="Malformed cursor",
        ) from exc
    if not same_sort or len(values) != width:
        return None
    return values


# The Python kind each sort column reads back as: a cursor whose value is of
# another kind cannot be compared in SQL (a varchar against an integer is an
# error, not a false), and is ignored like another sort's.
_KEY_KINDS: dict[str, tuple[type, ...]] = {
    **dict.fromkeys(_CASEFOLD_SORT_FIELDS, (str,)),
    "building": (str,),
    "room": (str,),
    "maintenance_due_at": (datetime,),
    "last_seen": (datetime,),
    "wu_pending_count": (int,),
    "compliance_failed": (int,),
    "ram_total_mb": (int,),
    "session_user_present": (bool,),
    "disk_free_percent": (int, float, Decimal),
    "usage_hours": (int, float, Decimal),
}

# What an integer sort column (and the version rank) can hold.
_INT4_MIN, _INT4_MAX = -(2**31), 2**31 - 1
# Far past any percentage or number of hours, and far within what a double
# and a numeric both take: the derived sort keys are compared as either.
_NUMBER_MAX = 10**15
# And far from what either refuses at the other end: a numeric holds no
# more than 16383 digits after the point (``0E-20000`` « overflows » it),
# a double nothing finer than about 1e-308 (a smaller numeric cast to it is
# « out of range »). No percentage or number of hours needs either.
_NUMBER_EXPONENT_MIN = -1000
_NUMBER_ADJUSTED_MIN = -300


def _value_fits(value: Any, kinds: tuple[type, ...]) -> bool:
    """Whether a cursor's value is of the column's kind *and* one the column
    could hold.

    The kind alone is not enough: the value becomes a parameter cast to the
    column's type, and PostgreSQL answers one it cannot take — a NUL in a
    text, an integer past 32 bits, a numeric past its format — with an error,
    not with « no row ». A cursor is the caller's to edit; whatever it
    carries, the request must still answer.
    """
    if isinstance(value, bool):
        # Before ``int``: a bool is one in Python, not in SQL.
        return bool in kinds
    if not isinstance(value, kinds):
        return False
    if isinstance(value, str):
        return _storable_text(value)
    if isinstance(value, int):
        if kinds == (int,):
            return _INT4_MIN <= value <= _INT4_MAX
        return abs(value) <= _NUMBER_MAX
    if isinstance(value, float):
        return math.isfinite(value) and abs(value) <= _NUMBER_MAX
    if isinstance(value, Decimal):
        return (
            value.is_finite()
            and abs(value) <= _NUMBER_MAX
            and int(value.as_tuple().exponent) >= _NUMBER_EXPONENT_MIN
            and (value == 0 or value.adjusted() >= _NUMBER_ADJUSTED_MIN)
        )
    if isinstance(value, datetime):
        # Every stored instant is aware; a naive one would be read in the
        # database session's time zone, which is nobody's intent.
        return value.tzinfo is not None
    return True


def _storable_text(text: str) -> bool:
    """No NUL, which PostgreSQL refuses in a text, and no lone surrogate,
    which JSON can spell and UTF-8 cannot carry to it."""
    if "\x00" in text:
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _cursor_fits(
    values: Sequence[Any], sort_by: MachineSortField | None, versions: FleetVersions
) -> bool:
    """Whether every value of a decoded cursor can stand where the poste's
    own would in the comparison. One that cannot — tampered with, or written
    for a parc whose versions were ranked differently — is not this walk's:
    the poste's current place is used instead, never an error."""
    fields: list[str] = [] if sort_by is None else [sort_by]
    fields.append("last_seen")
    for field, value in zip(fields, values, strict=True):
        if value is None:
            continue
        if field == "agent_version":
            # A rank once the parc has versions (``_agent_version_rank``).
            kinds: tuple[type, ...] = (int,) if versions.counts else (str,)
        else:
            kinds = _KEY_KINDS[field]
        if not _value_fits(value, kinds):
            return False
    return True


class NeighbourOut(BaseModel):
    """A poste next to the open one in the list: enough to label the arrow
    and go there, and where it stands, to walk on from that place."""

    id: uuid.UUID
    hostname: str | None
    machine_uuid: str
    cursor: str


class MachineNeighbours(BaseModel):
    """The open poste's place in the list it was opened from."""

    previous: NeighbourOut | None
    next: NeighbourOut | None
    # 0-based, among the list's ``total`` postes; None (and no neighbours)
    # when the poste no longer belongs to that list — a filter it left since.
    rank: int | None
    total: int
    # Where this poste stands, to send back as ``cursor`` on a later visit.
    cursor: str | None


# Two segments, so ``/{machine_id}`` cannot swallow it whatever the order;
# declared next to the list whose query it reads.
@router.get("/{machine_id}/neighbours", response_model=MachineNeighbours)
async def machine_neighbours(
    machine_id: uuid.UUID,
    session: SessionDep,
    filters: FiltersDep,
    sort_by: MachineSortField | None = None,
    sort_desc: bool = True,
    cursor: str | None = Query(None, max_length=2048),
) -> MachineNeighbours:
    """The postes before and after this one in the list — same filters, same
    scope, same sort as ``GET /machines`` — its rank and the list's size.

    One statement: the filtered list as a CTE (read once), the poste's place
    in it, a count of the rows ahead of that place, and the nearest row on
    either side by keyset comparison on the list's exact ORDER BY.

    ``cursor`` (from a previous answer's ``previous``/``next``/``cursor``) puts
    the walk where the poste stood when it was reached, rather than where it
    stands now: on the default sort, the last contact, the open poste's own
    heartbeat would otherwise send its neighbours to the top of the list
    (audit B18). The neighbours are those of that place in the list as it is
    now. A poste no longer in the list answers ``rank: null`` and no
    neighbours; one that does not exist, or is out of the caller's scope, 404.
    """
    versions = await fleet_versions(session)
    policies = await setting_crud.policies(session)
    policy = policies.maintenance
    usage = _usage_window(policies.usage, filters.usage_days)
    order = _list_order(sort_by, sort_desc, policy, versions, usage)
    width = len(order) - 1  # every component but the id

    rows = (
        _filtered_machines(
            filters, usage, versions.outdated, policy, fleet=policies.fleet
        )
        .with_only_columns(
            col(Machine.id).label("id"),
            col(Machine.hostname).label("hostname"),
            col(Machine.machine_uuid).label("machine_uuid"),
            *(key.expr.label(f"k{i}") for i, key in enumerate(order)),
        )
        .cte("nav_rows")
    )
    row_keys = [rows.c[f"k{i}"] for i in range(len(order))]
    nav_order = [
        _OrderKey(row_keys[i], key.descending, key.nulls_last)
        for i, key in enumerate(order)
    ]
    own = [
        select(row_keys[i]).where(rows.c.id == machine_id).scalar_subquery()
        for i in range(width)
    ]
    known = _decode_cursor(cursor, sort_by, sort_desc, width) if cursor else None
    if known is not None and not _cursor_fits(known, sort_by, versions):
        known = None
    place: list[Any] = [_Known(v) for v in known] if known is not None else list(own)
    place.append(_Known(machine_id))

    others = rows.c.id != machine_id
    before = and_(others, _ahead(row_keys, place, nav_order))
    after = and_(others, _ahead(place, row_keys, nav_order))
    shown = [rows.c.id, rows.c.hostname, rows.c.machine_uuid, *row_keys[:width]]
    previous = (
        select(*shown)
        .where(before)
        .order_by(*(k.clause(reverse=True) for k in nav_order))
        .limit(1)
        .subquery("nav_previous")
    )
    following = (
        select(*shown)
        .where(after)
        .order_by(*(k.clause() for k in nav_order))
        .limit(1)
        .subquery("nav_next")
    )
    stats = (
        select(
            func.count().label("total"),
            func.count().filter(before).label("rank"),
            func.coalesce(func.bool_or(rows.c.id == machine_id), false()).label(
                "present"
            ),
        )
        .select_from(rows)
        .subquery("nav_stats")
    )
    stmt = select(
        stats.c.total,
        stats.c.rank,
        stats.c.present,
        *(c.label(f"p_{c.key}") for c in previous.c),
        *(c.label(f"n_{c.key}") for c in following.c),
        *(own[i].label(f"own{i}") for i in range(width)),
    ).select_from(stats.outerjoin(previous, true()).outerjoin(following, true()))
    result: Any = (await session.exec(stmt)).one()
    data = result._mapping

    if not data["present"]:
        # Out of the list, or not a poste this caller may see at all.
        await _require_machine(session, machine_id, filters.scope)
        return MachineNeighbours(
            previous=None, next=None, rank=None, total=data["total"], cursor=None
        )

    def neighbour(prefix: str) -> NeighbourOut | None:
        if data[f"{prefix}_id"] is None:
            return None
        values = [data[f"{prefix}_k{i}"] for i in range(width)]
        return NeighbourOut(
            id=data[f"{prefix}_id"],
            hostname=data[f"{prefix}_hostname"],
            machine_uuid=data[f"{prefix}_machine_uuid"],
            cursor=_encode_cursor(sort_by, sort_desc, values),
        )

    values = known if known is not None else [data[f"own{i}"] for i in range(width)]
    return MachineNeighbours(
        previous=neighbour("p"),
        next=neighbour("n"),
        rank=data["rank"],
        total=data["total"],
        cursor=_encode_cursor(sort_by, sort_desc, values),
    )


class AntivirusProduct(BaseModel):
    """One antivirus present in the fleet, with how many machines report it."""

    name: str
    count: int


# Declared before ``/{machine_id}``: FastAPI matches in declaration order, and
# the other way round "antivirus-products" would be parsed as a machine id.
@router.get("/antivirus-products", response_model=list[AntivirusProduct])
async def list_antivirus_products(
    session: SessionDep, scope: CurrentScope
) -> list[AntivirusProduct]:
    """Antivirus names reported across the fleet, most widespread first.

    Feeds the console's filter dropdown: which products are installed is fleet
    data, not something a client can hardcode — and the counts double as a
    one-glance inventory of a mixed parc.

    Machines that reported no product (empty name) or nothing at all (NULL) are
    left out: they are not products to filter on, and the "Non à jour" status
    filter already gathers them.
    """
    name = col(Machine.av_product_name)
    rows = await session.exec(
        restrict(select(name, func.count().label("count")), machine_clause(scope))
        .where(name.is_not(None))
        .where(name != "")
        .group_by(name)
        .order_by(func.count().desc(), name)
    )
    return [
        AntivirusProduct(name=product, count=count)
        # `if product` narrows away the NULL the SQL already excluded.
        for product, count in rows.all()
        if product
    ]


class AgentVersionOut(BaseModel):
    """One agent version present in the fleet, with how many machines run it."""

    name: str
    count: int
    # Below the reference — what makes the dropdown a deployment progress bar
    # rather than a list of strings.
    outdated: bool


class AgentVersions(BaseModel):
    """The agent versions on the parc, and the one they are measured against."""

    # The configured reference, or the highest version reported; None on an
    # empty parc.
    latest: str | None
    # Configured (``AGENT_EXPECTED_VERSION``) rather than derived from the
    # fleet: the console says which, because "latest" means two different
    # things in the two cases.
    pinned: bool
    versions: list[AgentVersionOut]


# Declared before ``/{machine_id}`` like the listings around it.
@router.get("/agent-versions", response_model=AgentVersions)
async def list_agent_versions(
    session: SessionDep, scope: CurrentScope
) -> AgentVersions:
    """Agent versions reported across the fleet, newest first, each flagged
    against the reference. Feeds the console's agent filter, and the counts
    are the deployment's progress bar ("combien restent sur 0.4.1")."""
    fleet = await fleet_versions(session, count_where=machine_clause(scope))
    behind = set(fleet.outdated)
    return AgentVersions(
        latest=fleet.latest,
        pinned=fleet.pinned,
        versions=[
            AgentVersionOut(name=name, count=count, outdated=name in behind)
            for name, count in fleet.counts
        ],
    )


class OsVersion(BaseModel):
    """One OS version present in the fleet, with how many machines report it."""

    name: str
    count: int


# Declared before ``/{machine_id}`` like the antivirus listing: FastAPI matches
# in declaration order, and "os-versions" would otherwise be read as an id.
@router.get("/os-versions", response_model=list[OsVersion])
async def list_os_versions(session: SessionDep, scope: CurrentScope) -> list[OsVersion]:
    """OS versions reported across the fleet, most widespread first.

    Feeds the console's OS filter dropdown, on the same reasoning as the
    antivirus one: which versions run on the parc is fleet data, not a list a
    client can hardcode — and the counts double as a migration progress bar
    ("how many postes are still on Windows 10").

    Machines that never reported an OS (NULL or empty) are left out: an absence
    is not a version to filter on.
    """
    name = col(Machine.os_version)
    rows = await session.exec(
        restrict(select(name, func.count().label("count")), machine_clause(scope))
        .where(name.is_not(None))
        .where(name != "")
        .group_by(name)
        .order_by(func.count().desc(), name)
    )
    return [
        OsVersion(name=version, count=count)
        # `if version` narrows away the NULL the SQL already excluded.
        for version, count in rows.all()
        if version
    ]


class FleetValue(BaseModel):
    """One distinct inventory value present in the fleet, with its count."""

    name: str
    count: int


async def _distinct_values(
    session: SessionDep, column: Any, scope: Scope | None
) -> list[FleetValue]:
    """Distinct non-empty values of one machine column, most widespread first.

    The shape ``/antivirus-products`` and ``/os-versions`` already established:
    what a parc contains is fleet data, not a list a client can hardcode, and
    the counts double as an inventory in their own right.
    """
    name = col(column)
    rows = await session.exec(
        restrict(select(name, func.count().label("count")), machine_clause(scope))
        .where(name.is_not(None))
        .where(name != "")
        .group_by(name)
        .order_by(func.count().desc(), name)
    )
    # `if value` narrows away the NULL the SQL already excluded.
    return [FleetValue(name=value, count=count) for value, count in rows.all() if value]


# Declared before ``/{machine_id}`` like the two listings above: FastAPI matches
# in declaration order, and "models" would otherwise be read as an id.
@router.get("/models", response_model=list[FleetValue])
async def list_models(session: SessionDep, scope: CurrentScope) -> list[FleetValue]:
    """Hardware models present in the fleet, most widespread first.

    The renewal plan reads this list top-down, and the console's model filter
    is fed from it.
    """
    return await _distinct_values(session, Machine.hw_model, scope)


@router.get("/manufacturers", response_model=list[FleetValue])
async def list_manufacturers(
    session: SessionDep, scope: CurrentScope
) -> list[FleetValue]:
    """Hardware manufacturers present in the fleet, most widespread first."""
    return await _distinct_values(session, Machine.hw_manufacturer, scope)


@router.get("/processors", response_model=list[FleetValue])
async def list_processors(session: SessionDep, scope: CurrentScope) -> list[FleetValue]:
    """Processor models present in the fleet, most widespread first.

    Feeds the console's processor filter. The list is read the way the model
    list is: the top is what the parc is made of, the bottom is the odd poste.
    """
    return await _distinct_values(session, Machine.cpu_model, scope)


@router.get("/chassis-types", response_model=list[FleetValue])
async def list_chassis_types(
    session: SessionDep, scope: CurrentScope
) -> list[FleetValue]:
    """Chassis kinds present in the fleet (desktop, laptop…), most common first."""
    return await _distinct_values(session, Machine.hw_chassis_type, scope)


@router.get("/locations", response_model=list[FleetValue])
async def list_locations(session: SessionDep, scope: CurrentScope) -> list[FleetValue]:
    """Sites the agents report, most populated first.

    Feeds the console's location filter, and the counts double as a head
    count per site. Postes whose agent names no site are not a site: they are
    left out here, and reached by clearing the filter.
    """
    return await _distinct_values(session, Machine.location, scope)


class ExportColumnOut(BaseModel):
    """One column the fleet export can produce, as the console's picker lists it."""

    key: str
    label: str
    group: str
    group_label: str
    kind: str
    default: bool


@router.get("/export-columns", response_model=list[ExportColumnOut])
async def list_export_columns(
    permissions: CurrentPermissions,
    lang: ExportLanguage = Language.FR,
) -> list[ExportColumnOut]:
    """The export's column catalogue, in the order the picker shows it.

    Served rather than duplicated in the console: the catalogue is what the
    export reads, and a picker offering a column the server does not know
    would produce a 422 at the moment the reader clicks « Exporter ». The
    labels are in ``lang``, the headers the file will carry.
    """
    return [
        ExportColumnOut(
            key=c.key,
            label=machine_export.column_label(c, lang),
            group=c.group,
            group_label=machine_export.group_label(c.group, lang),
            kind=c.kind,
            default=c.default,
        )
        for c in machine_export.COLUMNS
        if c.group != "asset" or has_permission(permissions, "asset", "read")
    ]


async def _export_rows(
    session: SessionDep,
    filters: MachineFilters,
    language: Language,
    zone: tzinfo | None = None,
) -> tuple[list[machine_export.ExportRow], UsageWindow]:
    """The filtered fleet, every row, hostname order.

    Unpaginated on purpose: an export of the first fifty rows is not an export.
    The filters are the same ones as the list, and they are what bounds it — a
    parc is thousands of rows, not millions.
    """
    versions = await fleet_versions(session)
    policies = await setting_crud.policies(session)
    policy = policies.maintenance
    usage = _usage_window(policies.usage, filters.usage_days)
    stmt = _filtered_machines(
        filters, usage, versions.outdated, policy, fleet=policies.fleet
    ).order_by(func.lower(col(Machine.hostname)).nulls_last(), col(Machine.id))
    rows = await session.exec(stmt)
    all_rows = rows.all()
    names = await setting_crud.user_names(session, _owner_ids(all_rows, policy))
    orphaned = await _orphaned_checks(session, all_rows)
    now = utcnow()
    machine_ids = [row[0].id for row in all_rows]
    assets = (
        {
            a.machine_id: a
            for a in (
                await session.exec(
                    select(Asset).where(col(Asset.machine_id).in_(machine_ids))
                )
            ).all()
        }
        if machine_ids
        else {}
    )
    return [
        machine_export.ExportRow(
            machine=m,
            room=room,
            building=building,
            check=check,
            check_assigned_to=(
                names.get(check.assigned_to_id)
                if check and check.assigned_to_id and check.id not in orphaned
                else None
            ),
            maintenance=maintenance_policy.resolve(m, room, policy, now),
            maintenance_owner=(
                names.get(res.owner_id)
                if (res := maintenance_policy.resolve(m, room, policy, now)).owner_id
                else None
            ),
            usage_hours=usage_crud.usage_hours(seconds, m.first_seen, usage.start),
            signature_max_age_days=policies.fleet.signature_max_age_days,
            taken_at=now,
            language=language,
            zone=zone,
            asset=assets.get(m.id),
        )
        for m, room, building, check, seconds in all_rows
    ], usage


# The fleet export, and deliberately not a per-machine one. A fiche is read on
# screen; and one machine's inventory is heterogeneous — sticks, disks, volumes,
# adapters, programs — so a spreadsheet of it is a shape nobody can pivot. What
# gets asked for is the parc: one row per poste, opened in Excel, sorted on
# whatever column the meeting is about — and with the columns the meeting is
# about, which is what ``columns`` chooses (see ``machine_export``).
@router.get("/export.csv")
async def export_machines_csv(
    session: SessionDep,
    permissions: CurrentPermissions,
    filters: FiltersDep,
    columns: str | None = None,
    tz: str | None = None,
    lang: ExportLanguage = Language.FR,
) -> Response:
    """The filtered fleet as CSV — every facet of the list, no pages.

    ``columns`` is a comma-separated list of catalogue keys (default set when
    absent); ``tz`` the IANA zone timestamps are written in (UTC when absent);
    ``lang`` the language of the file's words (French when absent).
    """
    chosen = machine_export.resolve_columns(
        columns, with_assets=has_permission(permissions, "asset", "read")
    )
    zone = machine_export.resolve_timezone(tz)
    machines, usage = await _export_rows(session, filters, lang, zone)
    texts = machine_export.EXPORT_TEXTS[lang]
    return csv_response(
        f"{texts.file_stem}.csv",
        machine_export.headers(chosen, usage_days=usage.days, language=lang),
        [
            [machine_export.csv_value(c, c.read(m), zone, lang) for c in chosen]
            for m in machines
        ],
        lang,
    )


@router.get("/export.xlsx")
async def export_machines_xlsx(
    session: SessionDep,
    permissions: CurrentPermissions,
    filters: FiltersDep,
    columns: str | None = None,
    tz: str | None = None,
    lang: ExportLanguage = Language.FR,
) -> Response:
    """The filtered fleet as an Excel workbook, with real dates and numbers.

    Same facets, same column catalogue, the same ``tz`` and ``lang`` as the
    CSV; the difference is what lands in the cells — values Excel can sort,
    filter and sum without a conversion step.
    """
    chosen = machine_export.resolve_columns(
        columns, with_assets=has_permission(permissions, "asset", "read")
    )
    zone = machine_export.resolve_timezone(tz)
    machines, usage = await _export_rows(session, filters, lang, zone)
    texts = machine_export.EXPORT_TEXTS[lang]
    return await xlsx_response(
        f"{texts.file_stem}.xlsx",
        machine_export.headers(chosen, usage_days=usage.days, language=lang),
        [
            [machine_export.xlsx_value(c, c.read(m), zone, lang) for c in chosen]
            for m in machines
        ],
        sheet_title=texts.sheet_title,
    )


class WakeRequest(BaseModel):
    """Machines to wake: one id from a machine's page, a selection from the list."""

    # Bounded rather than open: a wake is a handful of datagrams per poste, but
    # the request holds the event loop for the whole list, and nobody wakes a
    # parc of five hundred by accident.
    machine_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class WakeOut(BaseModel):
    """What the server did about one machine, in the words the console shows."""

    machine_id: uuid.UUID
    hostname: str | None
    ok: bool
    detail: str
    # What the console words ``detail`` from (``command.texts``, plan console
    # bilingue): its code and parameters. ``detail`` stays, in French.
    detail_code: str | None = None
    detail_params: dict[str, Any] = {}


class WakeResponse(BaseModel):
    """Per-machine outcomes, and the two counts a notification needs.

    Per machine and not one status for the batch: waking thirty postes of which
    two have never reported a MAC is a *partial* success, and a single "OK"
    would hide exactly the two an administrator has to go and look at.

    ``relayed`` says which mode the server is in: emitted from here, or handed
    to a poste of the site to emit. The console words its notification on it —
    "paquet émis" is a promise the relay mode cannot make yet.
    """

    results: list[WakeOut]
    woken: int
    failed: int
    relayed: bool = False


# Declared before ``/{machine_id}``, like the antivirus listing above: FastAPI
# matches in declaration order, and this path would otherwise be read as an id.
@router.post(
    "/wake",
    response_model=WakeResponse,
    dependencies=[Depends(require_permission(Resource.COMMAND, Action.EXECUTE))],
)
async def wake_machines(
    payload: WakeRequest, session: SessionDep, user: CurrentUser, scope: CurrentScope
) -> WakeResponse:
    """Broadcast a Wake-on-LAN magic packet for each machine (admin only).

    The one action in this console the *server* performs on a poste rather than
    its agent, for the only reason that could justify it: the machine is off, so
    there is no agent to ask. What travels is a frame the network adapter
    recognises while the rest of the hardware sleeps — see ``features/wol``.

    Each attempt is recorded as a ``wake_on_lan`` row in the command history,
    created already closed: it is never handed out on a heartbeat and no agent
    can pick it up. That keeps "who woke this poste, and when" in the same table
    as "who restarted it", which is where an administrator looks.

    With ``WOL_RELAY_ENABLED`` the server emits nothing itself — it is not on
    the postes' network — and the row is queued instead, for the first poste of
    the target's site to claim on its heartbeat and emit from there
    (``features/wol/relay``). Same endpoint, same history, same per-poste
    outcomes; only the sentence the console shows changes.

    Never fails as a whole. A poste without a known MAC, or without an address
    to derive a broadcast from, comes back as one failed entry among the
    others — the batch is not the unit of success here, the poste is.
    """
    rows = await session.exec(
        restrict(
            select(Machine).where(col(Machine.id).in_(payload.machine_ids)),
            machine_clause(scope),
        )
    )
    # Out of scope reads as unknown: reported like a stale id, below.
    machines = {m.id: m for m in rows.all()}
    # In the order asked, a poste named twice twice: its second wake finds
    # the first one waiting, and says so.
    known = [machines[m] for m in payload.machine_ids if m in machines]
    outcomes = iter(await wol_dispatch.wake(session, known, created_by=user.email))

    results: list[WakeOut] = []
    for machine_id in payload.machine_ids:
        outcome = next(outcomes) if machine_id in machines else None
        if outcome is None:
            # Reported rather than 404'd: one stale id in a selection of thirty
            # must not cost the other twenty-nine their wake. Nothing is
            # recorded — there is no machine left to record it against.
            unknown = command_texts.wake_unknown_machine()
            results.append(
                WakeOut(
                    machine_id=machine_id,
                    hostname=None,
                    ok=False,
                    detail=unknown.text,
                    detail_code=unknown.code,
                    detail_params=unknown.params,
                )
            )
            continue
        results.append(
            WakeOut(
                machine_id=machine_id,
                hostname=outcome.machine.hostname,
                ok=outcome.ok,
                detail=outcome.detail,
                detail_code=outcome.code,
                detail_params=outcome.params,
            )
        )

    woken = sum(1 for r in results if r.ok)
    requested = list(dict.fromkeys(payload.machine_ids))
    if len(requested) > 1:
        # A room or a selection woken in one go. Each poste already has its
        # wake_on_lan row; the entry adds what no row can say — that it was
        # one request, and how much of it failed (an unknown id leaves no row
        # at all). One poste alone is traced by its row, like any command.
        audit.record(
            session,
            actor=user.email,
            action="machine.wake_bulk",
            resource_type="machine",
            # No single machine to name: the ids are in the details.
            resource_id="",
            details={
                "machine_ids": [str(m) for m in requested],
                "woken": woken,
                "failed": len(results) - woken,
                "relayed": settings.WOL_RELAY_ENABLED,
            },
        )
    await session.commit()
    return WakeResponse(
        results=results,
        woken=woken,
        failed=len(results) - woken,
        relayed=settings.WOL_RELAY_ENABLED,
    )


async def _require_machine(
    session: SessionDep, machine_id: uuid.UUID, scope: Scope | None
) -> Machine:
    """Fetch a machine or raise the stable not-found error — the same error
    for one outside the caller's scope, which must not learn that it exists."""
    machine = await session.get(Machine, machine_id)
    if machine is None or not await machine_visible(session, machine_id, scope):
        raise AppError(
            code=ErrorCode.MACHINE_NOT_FOUND,
            status_code=404,
            message="Machine not found",
        )
    return machine


async def _machine_detail(session: SessionDep, machine: Machine) -> MachineDetailOut:
    """Build a detail payload, pending Windows updates included.

    Ordered by severity then title rather than by insertion: the reason to open
    this table is to find the critical patch, and the ``severity`` values are
    MSRC's own vocabulary, which sorts alphabetically as critical < important <
    low < moderate — no use at all. Hence the explicit CASE.
    """
    severity_rank = case(
        {
            "critical": 0,
            "important": 1,
            "moderate": 2,
            "low": 3,
        },
        value=col(WindowsUpdate.severity),
        else_=4,
    )
    rows = await session.exec(
        select(WindowsUpdate)
        .where(col(WindowsUpdate.machine_id) == machine.id)
        .order_by(severity_rank, col(WindowsUpdate.title))
    )
    detail = MachineDetailOut.model_validate(machine)
    _enrollment_state(detail, machine)
    detail.software_truncated = machine.software_truncated_at is not None
    _place(detail, machine, await room_crud.placement(session, machine.room_id))
    policies = await setting_crud.policies(session)
    # The age as it stands now, and the verdict on it — what the list and
    # the dashboard say about the same poste.
    now = utcnow()
    detail.signature_age_days = effective_signature_age(
        machine.signature_age_days, machine.signature_reported_at, now
    )
    detail.is_up_to_date = effective_up_to_date(
        machine, now, policies.fleet.signature_max_age_days
    )
    # The same figure as the machine's list row, over the console's window.
    usage = _usage_window(policies.usage, None)
    detail.usage_days = usage.days
    detail.usage_hours = usage_crud.usage_hours(
        await usage_crud.machine_seconds(session, machine.id, usage.start),
        machine.first_seen,
        usage.start,
    )
    policy = policies.maintenance
    placement = await room_crud.placement(session, machine.room_id)
    res = maintenance_policy.resolve(machine, placement.room, policy, utcnow())
    detail.last_maintenance_at = machine.last_maintenance_at
    detail.maintenance_due_at = res.due_at
    detail.maintenance_state = res.state.value
    if res.owner_id:
        detail.maintenance_owner = (
            await setting_crud.user_names(session, {res.owner_id})
        ).get(res.owner_id)
    open_check = await check_crud.open_for_machine(session, machine.id)
    if open_check is not None:
        detail.check_open = True
        assignee = (
            await session.get(User, open_check.assigned_to_id)
            if open_check.assigned_to_id
            else None
        )
        assignee_name = (assignee.full_name or assignee.email) if assignee else None
        reachable = assignee is None or open_check.id not in (
            await check_crud.orphaned_open_checks(session, check_ids=[open_check.id])
        )
        detail.check_assigned_to = assignee_name if reachable else None
        detail.open_check = OpenCheckOut(
            id=open_check.id,
            requested_by=open_check.requested_by,
            assigned_to_id=open_check.assigned_to_id,
            assigned_to_name=assignee_name,
            assignee_reachable=reachable,
            instructions=open_check.instructions,
            instructions_code=open_check.instructions_code,
            instructions_params=open_check.instructions_params,
            created_at=open_check.created_at,
        )
    detail.pending_updates = [PendingUpdateOut.model_validate(u) for u in rows.all()]
    await _attach_inventory(session, machine, detail)
    detail.agent_latest_version = (await fleet_versions(session)).latest
    readiness = win11.readiness(
        machine,
        win11.installed_ram_mb([m.capacity_mb for m in detail.memory_modules]),
    )
    detail.windows11 = Windows11Out(**asdict(readiness)) if readiness else None
    detail.compliance = [
        ComplianceCheckOut(check=r.check.value, state=r.state.value, detail=r.detail)
        for r in await compliance_crud.for_machine(session, machine, now)
    ]
    winget = await session.exec(
        select(WingetPackage)
        .where(col(WingetPackage.machine_id) == machine.id)
        .order_by(func.lower(col(WingetPackage.name)), col(WingetPackage.winget_id))
    )
    detail.winget_packages = [WingetPackageOut.model_validate(p) for p in winget.all()]
    detail.directory_mode = settings.DIRECTORY_VERIFY
    age = asset_crud.age_reference(
        machine, await asset_crud.for_machine(session, machine.id), now.date()
    )
    if age is not None:
        detail.hardware_age = HardwareAgeOut(
            reference_date=age.date, source=age.source, estimated=age.estimated
        )
    return detail


async def _attach_inventory(
    session: SessionDep, machine: Machine, detail: MachineDetailOut
) -> None:
    """Load the six inventory sets onto a detail payload.

    Six small queries rather than one join: they land in six independent lists
    with nothing in common but the machine, and a join would multiply the rows
    of each by the count of the others. Each is a handful of rows behind the
    index on ``machine_id`` — except the software list, which is the reason the
    fiche is worth a page rather than a card.

    Every set is ordered explicitly. Insertion order is WMI's enumeration order,
    which is not stable between two collections, and a fiche whose disks swap
    places on refresh reads as a change that did not happen.
    """
    memory = await session.exec(
        select(MemoryModule)
        .where(col(MemoryModule.machine_id) == machine.id)
        .order_by(col(MemoryModule.slot))
    )
    detail.memory_modules = [MemoryModuleOut.model_validate(m) for m in memory.all()]

    disks = await session.exec(
        select(Disk)
        .where(col(Disk.machine_id) == machine.id)
        .order_by(col(Disk.device_id))
    )
    detail.disks = [DiskOut.model_validate(d) for d in disks.all()]

    volumes = await session.exec(
        select(Volume)
        .where(col(Volume.machine_id) == machine.id)
        .order_by(col(Volume.letter))
    )
    detail.volumes = [VolumeOut.model_validate(v) for v in volumes.all()]

    # Connected adapters first: a laptop reports a dozen, of which one is
    # carrying the traffic, and that is the one being looked for.
    nics = await session.exec(
        select(Nic)
        .where(col(Nic.machine_id) == machine.id)
        .order_by(col(Nic.is_up).desc(), col(Nic.is_virtual), col(Nic.key))
    )
    detail.nics = [NicOut.model_validate(n) for n in nics.all()]

    gpus = await session.exec(
        select(Gpu).where(col(Gpu.machine_id) == machine.id).order_by(col(Gpu.name))
    )
    detail.gpus = [GpuOut.model_validate(g) for g in gpus.all()]

    # The one join of the six: the link table holds the install facts, the
    # catalogue holds the identity, and the console needs both on one line.
    # Ordered case-folded — under a C collation "Zoom" would come before
    # "abcde", which no reader of an alphabetical list expects.
    installed = await session.exec(
        select(MachineSoftware, Software)
        .join(Software, col(MachineSoftware.software_id) == col(Software.id))
        .where(col(MachineSoftware.machine_id) == machine.id)
        .order_by(func.lower(col(Software.name)), col(Software.version))
    )
    detail.software = [
        InstalledSoftwareOut(
            software_id=soft.id if soft.id is not None else 0,
            name=soft.name,
            version=soft.version,
            publisher=soft.publisher,
            install_date=link.install_date,
            arch=link.arch,
            source=link.source,
            install_location=link.install_location,
            first_seen=link.first_seen,
        )
        for link, soft in installed.all()
    ]


@router.get("/{machine_id}", response_model=MachineDetailOut)
async def get_machine(
    machine_id: uuid.UUID, session: SessionDep, scope: CurrentScope
) -> MachineDetailOut:
    """Fetch a single machine by id (full Defender state + fingerprint)."""
    machine = await _require_machine(session, machine_id, scope)
    return await _machine_detail(session, machine)


class UsageDayOut(BaseModel):
    """Hours on during one calendar day, in the reader's zone."""

    date: date
    hours: float


class MachineUsageOut(BaseModel):
    """One poste's hours on, day by day, for the fiche's histogram."""

    days: int
    # The zone the days were cut in, as resolved: the requested one, or UTC
    # when the name was absent or unknown — so the card can say which.
    tz: str
    total_hours: float
    daily: list[UsageDayOut]
    # When the server first saw this poste, and when it first counted any
    # hour at all: days before either are empty for want of a count, not for
    # want of use, and the card greys them out.
    first_seen: datetime
    usage_since: datetime | None


@router.get("/{machine_id}/usage", response_model=MachineUsageOut)
async def get_machine_usage(
    machine_id: uuid.UUID,
    session: SessionDep,
    scope: CurrentScope,
    days: int = Query(28, ge=1, le=90),
    tz: str | None = None,
) -> MachineUsageOut:
    """Hours on per calendar day over the last ``days`` days, today included.

    Days are cut in ``tz`` (an IANA name — the browser's; UTC when absent or
    unknown), at read time: the counters are hourly precisely so that a day
    can be the reader's day. The total is summed from the seconds rather than
    from the rounded days. It covers whole calendar days, so it is not the
    list's figure, which counts a sliding window anchored on the hour.
    """
    machine = await _require_machine(session, machine_id, scope)
    zone = machine_export.resolve_timezone(tz)
    daily = await usage_crud.daily_seconds(session, machine.id, utcnow(), days, zone)
    return MachineUsageOut(
        days=days,
        tz=str(zone),
        total_hours=round(sum(seconds for _, seconds in daily) / SECONDS_PER_HOUR, 1),
        daily=[
            UsageDayOut(date=day, hours=round(seconds / SECONDS_PER_HOUR, 1))
            for day, seconds in daily
        ],
        first_seen=machine.first_seen,
        usage_since=await usage_crud.usage_since(session),
    )


MatchReason = Literal["smbios_uuid", "tpm_ek_hash", "hostname"]


class DuplicateCandidateOut(MachineOut):
    """A machine that may be another record of the same physical poste.

    Carries *why* it is a candidate: the two anchors are hardware evidence, a
    matching hostname is a hint and nothing more. The console shows the reason
    rather than a flat list, because merging is irreversible and the decision
    is not the same one in the two cases.

    ``first_seen`` rides along, which the list payload does not carry: two
    records of one poste share its hostname, so what tells them apart is when
    each was first enrolled — the older one is usually the record being retired.
    """

    first_seen: datetime
    match_reason: MatchReason


def _hardware_contradicts(
    anchor: str | None, tpm: str, other_anchor: str | None, other_tpm: str
) -> bool:
    """Whether two records provably describe *different* physical machines.

    Only a pair of values that both exist and differ proves anything: a missing
    anchor is a missing reading, not evidence of difference, and the firmware
    constants are already filtered out by ``trustworthy_smbios_uuid``.
    """
    if anchor and other_anchor and anchor != other_anchor:
        return True
    return bool(tpm and other_tpm and tpm != other_tpm)


def _duplicate_candidate(
    machine: Machine, reason: MatchReason
) -> DuplicateCandidateOut:
    """A machine as a merge candidate, tagged with what makes it one."""
    # ``is_online`` is derived from ``last_seen`` at serialization time, so it is
    # dropped here rather than fed back in as an input.
    out = MachineOut.model_validate(machine)
    _enrollment_state(out, machine)
    base = out.model_dump(exclude={"is_online"})
    return DuplicateCandidateOut(
        **base, first_seen=machine.first_seen, match_reason=reason
    )


@router.get("/{machine_id}/duplicates", response_model=list[DuplicateCandidateOut])
async def list_duplicates(
    machine_id: uuid.UUID, session: SessionDep, scope: CurrentScope
) -> list[DuplicateCandidateOut]:
    """Candidate duplicates of this machine — the records an admin may merge.

    Three signals, strongest first:

    - **SMBIOS UUID** (plan §2.3), the motherboard's own identifier. Only when
      it identifies a single machine: the firmware constants a whitebox ships on
      every unit are excluded, or a batch of forty would each list the other
      thirty-nine as duplicates.
    - **TPM EK hash**, which survives a re-image just as well and is there when
      the SMBIOS anchor is not.
    - **Hostname**, deliberately included although it proves nothing on its own:
      the case that most needs merging — a poste whose anchor drifted, which is
      exactly what the "empreinte divergente" banner reports — leaves no *shared*
      anchor between the two records, so an anchors-only search would answer
      "aucun doublon" on the one page that offers the button. Reported as the
      weak signal it is, never for a poste that reported no hostname at all, and
      **only when the hardware does not contradict it**: two records that each
      carry a real, different SMBIOS UUID or TPM key are two machines, and no
      shared name makes them one.

      That last rule costs one real case to buy a much worse one. It keeps a
      batch of freshly imaged, not-yet-renamed postes — all still answering to
      the image's computer name — from listing each other as candidates for a
      merge that *deletes* a row; and the drift it turns away is the variant
      where both records hold a real anchor, which is indistinguishable from two
      distinct machines by any query. That variant is resolved from the merge
      dialog's manual search instead, deliberately and with both UUIDs on
      screen. The everyday drift — an old record that predates fingerprinting
      and carries no anchor at all — is not contradicted, and is still offered.

    ``machine_guid`` is not a signal here: this fleet's postes are re-imaged
    without Sysprep, which is precisely the case where clones share it — it
    would group a whole image, not the copies of one machine.
    """
    machine = await _require_machine(session, machine_id, scope)

    anchor = trustworthy_smbios_uuid(machine.smbios_uuid)
    tpm = (machine.tpm_ek_hash or "").strip()
    hostname = (machine.hostname or "").strip()

    clauses = []
    if anchor:
        clauses.append(func.lower(func.trim(col(Machine.smbios_uuid))) == anchor)
    if tpm:
        clauses.append(func.trim(col(Machine.tpm_ek_hash)) == tpm)
    if hostname:
        clauses.append(func.lower(func.trim(col(Machine.hostname))) == hostname.lower())
    if not clauses:
        return []

    rows = await session.exec(
        restrict(select(Machine), machine_clause(scope))
        .where(or_(*clauses))
        .where(col(Machine.id) != machine_id)
        .order_by(col(Machine.last_seen).desc())
    )

    candidates: list[DuplicateCandidateOut] = []
    for other in rows.all():
        reason: MatchReason
        other_anchor = trustworthy_smbios_uuid(other.smbios_uuid)
        other_tpm = (other.tpm_ek_hash or "").strip()
        if anchor and other_anchor == anchor:
            reason = "smbios_uuid"
        elif tpm and other_tpm == tpm:
            reason = "tpm_ek_hash"
        elif _hardware_contradicts(anchor, tpm, other_anchor, other_tpm):
            # Same name, demonstrably different hardware: not a duplicate, and
            # offering it would be offering to delete a live poste.
            continue
        else:
            reason = "hostname"
        candidates.append(_duplicate_candidate(other, reason))

    # Hardware evidence first, whatever their last contact: a hostname match is
    # a lead an administrator checks, an anchor match is a duplicate.
    order = {"smbios_uuid": 0, "tpm_ek_hash": 1, "hostname": 2}
    candidates.sort(key=lambda c: order[c.match_reason])
    return candidates


@router.post(
    "/{machine_id}/revoke-token",
    dependencies=[Depends(require_permission(Resource.MACHINE, Action.WRITE))],
)
async def revoke_token(
    machine_id: uuid.UUID, session: SessionDep, scope: CurrentScope, user: CurrentUser
) -> dict[str, str]:
    """Revoke a machine's token (kill-switch): its next call is rejected, and
    so is any re-enrollment attempt — the fleet-wide secret must not be enough
    to undo a revocation (plan §2.4). The way back is ``allow-reenroll``.
    """
    machine = await _require_machine(session, machine_id, scope)
    machine.token_revoked = True
    # A token offered for rotation and not yet used is a credential too.
    token_rotation.reset_rotation(machine)
    machine.updated_at = utcnow()
    audit.record(
        session,
        actor=user.email,
        action="machine.revoke_token",
        resource_type="machine",
        resource_id=str(machine.id),
        details={"hostname": machine.hostname, "machine_uuid": machine.machine_uuid},
    )
    await session.commit()
    return {"status": "revoked"}


@router.post(
    "/{machine_id}/allow-reenroll",
    dependencies=[Depends(require_permission(Resource.MACHINE, Action.WRITE))],
)
async def allow_reenroll(
    machine_id: uuid.UUID, session: SessionDep, scope: CurrentScope, user: CurrentUser
) -> dict[str, str]:
    """Let the machine enroll again with the shared secret.

    Two situations, one gesture: lifting a revocation, and approving a
    re-enrollment held because the poste still had a live token (a reinstall —
    or an impostor, which is why it is a human's call).

    The old token stays dead — ``token_hash`` is cleared rather than left in
    place, so a token stolen before never comes back to life. The poste returns
    on its next enrollment attempt with a fresh token (its agent drops a stale
    token on the first 401, and retries a held enrollment by itself).
    """
    machine = await _require_machine(session, machine_id, scope)
    _allow_reenroll(session, machine, user)
    await session.commit()
    return {"status": "reenroll-allowed"}


def _allow_reenroll(session: SessionDep, machine: Machine, user: User) -> None:
    """Clear the way for the poste's next enrollment, and audit it."""
    details = {"hostname": machine.hostname, "machine_uuid": machine.machine_uuid}
    if machine.reenroll_requested_at is not None:
        details["requested_at"] = machine.reenroll_requested_at.isoformat()
        details["requested_ip"] = machine.reenroll_requested_ip
    machine.token_revoked = False
    machine.token_hash = None
    machine.reenroll_requested_at = None
    machine.reenroll_requested_ip = None
    token_rotation.reset_rotation(machine)
    machine.updated_at = utcnow()
    audit.record(
        session,
        actor=user.email,
        action="machine.allow_reenroll",
        resource_type="machine",
        resource_id=str(machine.id),
        details=details,
    )


class ApproveReenrollRequest(BaseModel):
    """The postes whose held re-enrollment to approve, from the list."""

    machine_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class ApproveReenrollResponse(BaseModel):
    approved: int
    # Not pending (nothing held, or revoked — a revocation is lifted one
    # poste at a time, from its fiche), unknown, or outside the caller's
    # scope: told apart from none of the others, as for a single poste.
    skipped: int


@router.post(
    "/approve-reenroll",
    response_model=ApproveReenrollResponse,
    dependencies=[Depends(require_permission(Resource.MACHINE, Action.WRITE))],
)
async def approve_reenroll(
    payload: ApproveReenrollRequest,
    session: SessionDep,
    scope: CurrentScope,
    user: CurrentUser,
) -> ApproveReenrollResponse:
    """Approve the held re-enrollments of a selection at once — a room
    reinstalled over the holidays asks for thirty. Each poste is approved and
    audited exactly as from its fiche (``allow-reenroll``)."""
    requested = list(dict.fromkeys(payload.machine_ids))
    rows = await session.exec(
        restrict(
            select(Machine)
            .where(col(Machine.id).in_(requested))
            .where(reenroll_pending_clause())
            .order_by(col(Machine.id))
            .with_for_update(of=Machine),
            machine_clause(scope),
        )
    )
    machines = rows.all()
    for machine in machines:
        _allow_reenroll(session, machine, user)
    await session.commit()
    return ApproveReenrollResponse(
        approved=len(machines), skipped=len(requested) - len(machines)
    )


@router.post(
    "/{machine_id}/confirm-identity",
    response_model=MachineDetailOut,
    dependencies=[Depends(require_permission(Resource.MACHINE, Action.WRITE))],
)
async def confirm_identity(
    machine_id: uuid.UUID, session: SessionDep, scope: CurrentScope, user: CurrentUser
) -> MachineDetailOut:
    """Clear « identité à confirmer » without a merge.

    The flag says the poste's hardware anchor changed, or that another record
    shares it: a reinstall, a motherboard swap, a clone — or nothing at all,
    and then the administrator who checked says so here. Audited with the
    fingerprint they vouched for. Sticky again if the anchor moves again.
    """
    machine = await _require_machine(session, machine_id, scope)
    machine.needs_verification = False
    machine.updated_at = utcnow()
    audit.record(
        session,
        actor=user.email,
        action="machine.identity_confirmed",
        resource_type="machine",
        resource_id=str(machine.id),
        details={
            "hostname": machine.hostname,
            "machine_uuid": machine.machine_uuid,
            "smbios_uuid": machine.smbios_uuid,
            "tpm_ek_hash": machine.tpm_ek_hash,
        },
    )
    await session.commit()
    await session.refresh(machine)
    return await _machine_detail(session, machine)


class MergeRequest(BaseModel):
    """Merge the ``source`` machine into the path's target (kept) machine."""

    source_id: uuid.UUID


@router.post(
    "/{machine_id}/merge",
    response_model=MachineDetailOut,
    dependencies=[Depends(require_permission(Resource.MACHINE, Action.WRITE))],
)
async def merge_machine(
    machine_id: uuid.UUID,
    payload: MergeRequest,
    session: SessionDep,
    scope: CurrentScope,
    user: CurrentUser,
) -> MachineDetailOut:
    """Merge a duplicate record into this one (plan §8): the source's threats
    and commands are reattached here, the verification flag is cleared, and the
    source is deleted. This machine (the path id) is the one kept.

    Audited under the kept machine's id, with the source's identity in the
    details: the source row is deleted, so the trace is the only place left
    that says which record went where.
    """
    if machine_id == payload.source_id:
        raise AppError(
            code=ErrorCode.MACHINE_MERGE_SELF,
            status_code=400,
            message="Cannot merge a machine into itself",
        )
    # Both rows locked, in id order: two merges of the same pair in opposite
    # directions (A←B, B←A) would otherwise each delete the other's kept
    # record. The second one waits, then finds its pair broken: 404.
    for locked_id in sorted((machine_id, payload.source_id)):
        await session.exec(
            select(Machine.id).where(col(Machine.id) == locked_id).with_for_update()
        )
    target = await _require_machine(session, machine_id, scope)
    source = await _require_machine(session, payload.source_id, scope)
    audit.record(
        session,
        actor=user.email,
        action="machine.merge",
        resource_type="machine",
        resource_id=str(target.id),
        details={
            "hostname": target.hostname,
            "machine_uuid": target.machine_uuid,
            "source_id": str(source.id),
            "source_hostname": source.hostname,
            "source_machine_uuid": source.machine_uuid,
            # Where the merged record stood: the row is deleted, and a
            # confined reader of this entry is shown its identity only if it
            # would have seen it (``routes/audit.py``, audit S17).
            "source_location": source.location,
            "source_room_id": str(source.room_id) if source.room_id else None,
        },
    )
    # Both records had their asset: the duplicate's is dropped, what it held
    # recorded (``asset.crud.move_to``).
    dropped = await asset_crud.dropped_asset(
        session, source_id=source.id, target_id=target.id
    )
    if dropped is not None:
        audit.record(
            session,
            actor=user.email,
            action="asset.delete",
            resource_type="asset",
            resource_id=str(dropped.id),
            details={
                "machine_id": str(source.id),
                "merged_into": str(target.id),
                **asset_crud.dropped_asset_details(dropped),
            },
        )
    held_files = await machine_crud.merge_into(session, target=target, source=source)
    await session.commit()
    if held_files:
        # A deployment the merge cancelled may have been the last one holding
        # a file replaced in its package since (audit S09).
        await package_crud.sweep_store(session)
    await session.refresh(target)
    return await _machine_detail(session, target)
