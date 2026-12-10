"""The server's own reading of the directory, on the worker's clock (mode
``ldap``, plan-lecture-annuaire.md §3.1): a full reading every
``DIRECTORY_SYNC_MINUTES``, and what came of the last attempt for the
Paramètres page.

A full reading each time, not an incremental one on ``uSNChanged``: a parc
of a few thousand computer objects reads in seconds (plan §3.1, « Volume »),
and a full reading is also what notices an object deleted from the
directory, which an incremental one never sees.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings as env
from app.features.directory import crud as directory_crud
from app.features.directory import ldap
from app.features.setting import crud as setting_crud

logger = logging.getLogger(__name__)

KEY_LDAP_STATE = "directory.ldap_state"
# A failed attempt is retried sooner than a full interval: a DC rebooted at
# night must not leave the parc unread for the next hour — but not every
# minute either.
RETRY_AFTER = timedelta(minutes=5)


@dataclass(frozen=True)
class LdapState:
    attempt_at: datetime | None = None
    ok_at: datetime | None = None
    error: str | None = None
    objects: int | None = None


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


async def ldap_state(session: AsyncSession) -> LdapState:
    raw = await setting_crud.get_value(session, KEY_LDAP_STATE)
    if not isinstance(raw, dict):
        return LdapState()
    error = raw.get("error")
    objects = raw.get("objects")
    return LdapState(
        attempt_at=_when(raw.get("attempt_at")),
        ok_at=_when(raw.get("ok_at")),
        error=error if error in ldap.CODES or error in _REFUSALS else None,
        objects=objects if isinstance(objects, int) else None,
    )


# A reading the server took but would not file (``ReadingRefused``).
_REFUSALS = ("directory.name_taken", "directory.other_domain", "directory.off")


async def _save(session: AsyncSession, state: LdapState) -> None:
    await setting_crud.set_value(
        session,
        KEY_LDAP_STATE,
        {
            "attempt_at": state.attempt_at.isoformat() if state.attempt_at else None,
            "ok_at": state.ok_at.isoformat() if state.ok_at else None,
            "error": state.error,
            "objects": state.objects,
        },
        actor=directory_crud.ACTOR,
    )


def due(state: LdapState, now: datetime) -> bool:
    if state.attempt_at is None:
        return True
    wait = timedelta(minutes=env.DIRECTORY_SYNC_MINUTES)
    if state.error is not None:
        wait = min(wait, RETRY_AFTER)
    return now - state.attempt_at >= wait


async def sync_ldap(
    session: AsyncSession, now: datetime, *, force: bool = False
) -> directory_crud.ReconcileResult | None:
    """Read the domain if a reading is due, and file it. Commits. None when
    nothing was due or the reading failed (the state says why)."""
    if not directory_crud.ldap_mode():
        return None
    state = await ldap_state(session)
    if not force and not due(state, now):
        return None
    # The attempt is noted first: a reading that hangs or crashes the worker
    # is not retried on the next tick.
    await _save(session, LdapState(now, state.ok_at, state.error, state.objects))
    await session.commit()
    try:
        reading = await asyncio.to_thread(ldap.read)
    except ldap.LdapFailure as exc:
        logger.warning("directory ldap: reading failed: %s", exc.code)
        await _save(session, LdapState(now, state.ok_at, exc.code, state.objects))
        await session.commit()
        return None
    try:
        result = await directory_crud.ingest_ldap(session, reading, now)
    except directory_crud.ReadingRefused as refused:
        await session.rollback()
        logger.warning("directory ldap: reading refused: %s", refused.code)
        await _save(session, LdapState(now, state.ok_at, refused.code, state.objects))
        await session.commit()
        return None
    await _save(session, LdapState(now, now, None, len(reading.objects)))
    await session.commit()
    return result
