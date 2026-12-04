"""What happened on the parc over a period — the part of a digest that a
count of the present cannot tell.

The digest's figures are states: so many postes with a threat *now*. A reader
who had the same figure yesterday cannot tell « nothing moved » from « two
were fixed and two more appeared ». These are the movements: what was
detected, opened, resolved, enrolled and closed since a given instant, on the
part of the parc an account reads.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.features.alert.models import ALL_RULES, MachineAlert
from app.features.asset import crud as asset_crud
from app.features.check.models import MachineCheck
from app.features.machine.models import Machine
from app.features.threat.models import Threat
from app.features.user.scope import Scope, machine_clause, machine_ids_clause, restrict


@dataclass(frozen=True)
class Activity:
    """The movements since ``since``."""

    since: datetime
    # Detections Defender dates in the period (``Threat.detected_at``).
    detections: int = 0
    alerts_opened: int = 0
    alerts_resolved: int = 0
    # Postes seen for the first time.
    new_machines: int = 0
    checks_closed: int = 0

    @property
    def any(self) -> bool:
        return bool(
            self.detections
            or self.alerts_opened
            or self.alerts_resolved
            or self.new_machines
            or self.checks_closed
        )


async def activity(
    session: AsyncSession, scope: Scope | None, since: datetime
) -> Activity:
    """The movements since ``since`` on the postes ``scope`` reaches. A
    retired poste is out of the parc, here as in every other figure."""

    async def count(table: type, machine_id: object, *where: object) -> int:
        stmt = restrict(
            select(func.count()).select_from(table),
            machine_ids_clause(scope, machine_id),
        ).where(asset_crud.in_parc_ids_clause(machine_id), *where)
        return await session.scalar(stmt) or 0

    rules = [r.value for r in ALL_RULES]
    new_machines = (
        await session.scalar(
            restrict(
                select(func.count()).select_from(Machine), machine_clause(scope)
            ).where(asset_crud.in_parc_clause(), col(Machine.first_seen) >= since)
        )
        or 0
    )
    return Activity(
        since=since,
        detections=await count(
            Threat, col(Threat.machine_id), col(Threat.detected_at) >= since
        ),
        alerts_opened=await count(
            MachineAlert,
            col(MachineAlert.machine_id),
            col(MachineAlert.opened_at) >= since,
            col(MachineAlert.rule).in_(rules),
        ),
        alerts_resolved=await count(
            MachineAlert,
            col(MachineAlert.machine_id),
            col(MachineAlert.resolved_at) >= since,
            col(MachineAlert.rule).in_(rules),
        ),
        new_machines=new_machines,
        checks_closed=await count(
            MachineCheck,
            col(MachineCheck.machine_id),
            col(MachineCheck.closed_at) >= since,
        ),
    )
