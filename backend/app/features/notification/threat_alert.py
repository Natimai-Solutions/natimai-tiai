"""Immediate alert on a newly detected threat.

The one notification that cannot wait for the morning: a mail per poste and per
heartbeat that brought a detection nobody had seen before.

Three filters stand between a Defender line and someone's inbox, and each of
them is a mail that would otherwise be sent for nothing:

* only *new* detections (``crud.NewDetection``) — the agent re-reads the whole
  detection history on every poll, and a status moving to "quarantined" is not a
  new threat;
* only *recent* ones — a poste enrolling for the first time hands over years of
  Defender history in one call, and none of it happened today;
* only accounts on the ``IMMEDIATE`` cadence — everyone else hears about it in
  the digest, which is what they asked for.

The alert is queued in the outbox inside the heartbeat's own transaction: it
exists exactly when the detections it names do, and the worker sends it with
retries — a Mailgun outage delays the mail, never the heartbeat.
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.features.base import utcnow
from app.features.machine.models import Machine
from app.features.notification.language import mail_language, texts_for
from app.features.notification.layout import Tone
from app.features.notification.outbox import queue_email
from app.features.notification.recipients import users_for
from app.features.notification.threat_alert_texts import TEXTS
from app.features.setting.email_policy import email_policy
from app.features.threat.crud import NewDetection
from app.features.user import crud as user_crud
from app.features.user.models import EmailPreference, Language
from app.features.user.scope import machine_visible


@dataclass(frozen=True)
class MachineContext:
    """The poste as the alert names it, copied out of the ORM instance.

    A plain snapshot rather than the ``Machine`` row itself: the mail body is
    rendered from these fields alone, and taking them out of the ORM keeps
    the rendering a pure function — testable without a session, and immune to
    whatever the session does to the instance afterwards.
    """

    id: uuid.UUID
    machine_uuid: str
    hostname: str | None
    domain: str | None
    ip_address: str | None
    session_username: str | None

    @classmethod
    def of(cls, machine: Machine) -> "MachineContext":
        """Snapshot a machine before its session commits."""
        return cls(
            id=machine.id,
            machine_uuid=machine.machine_uuid,
            hostname=machine.hostname,
            domain=machine.domain,
            ip_address=machine.ip_address,
            session_username=machine.session_username,
        )


def recent_detections(detections: list[NewDetection]) -> list[NewDetection]:
    """The detections worth alerting on: new *and* not backfilled history.

    A detection with no timestamp at all is kept: Defender did not say when, the
    agent has just reported it, and treating "unknown" as "old" would silence
    the very case where the console knows least.
    """
    cutoff = utcnow() - timedelta(hours=settings.THREAT_ALERT_MAX_AGE_HOURS)
    return [d for d in detections if d.detected_at is None or d.detected_at >= cutoff]


def render_alert(
    machine: MachineContext,
    detections: list[NewDetection],
    language: Language | None = None,
) -> tuple[str, str]:
    """The alert as (subject, plain-text body), in ``language``, else
    ``DEFAULT_LANGUAGE``."""
    t = texts_for(TEXTS, language)
    name = machine.hostname or machine.machine_uuid
    count = len(detections)
    subject = (
        t.subject_one(settings.PROJECT_NAME, name)
        if count == 1
        else t.subject_many(settings.PROJECT_NAME, count, name)
    )

    lines = [t.intro(count, name), ""]
    # Capped like the digest's own lists: a poste whose whole undated history
    # arrives at once — nothing dates it, so nothing filters it out by age —
    # would otherwise produce a mail of several hundred bullet lines. The
    # remainder is stated rather than dropped, and the fiche has them all.
    cap = settings.NOTIFICATION_MAX_ITEMS
    for d in detections[:cap]:
        parts = [d.threat_name or t.unnamed]
        if d.severity:
            parts.append(t.severity(d.severity))
        if d.status:
            parts.append(t.status(d.status))
        if d.detected_at:
            parts.append(t.detected_at(d.detected_at))
        lines.append(f"  • {' — '.join(parts)}")
    if count > cap:
        lines.append(t.more(count - cap))

    lines += ["", t.action]
    if settings.console_base_url:
        base = settings.console_base_url
        lines.append(t.open_page(f"{base}/machines/{machine.id}"))
    lines.append("")
    # What helps to find the poste and whoever sits at it, on one line and
    # only what is known: an alert is not the fiche.
    facts = [
        f"{label}{value}"
        for label, value in (
            (t.domain, machine.domain),
            (t.ip_address, machine.ip_address),
            (t.session, machine.session_username),
        )
        if value
    ]
    if facts:
        lines += [" · ".join(facts), ""]
    lines.append(t.footer)
    return subject, "\n".join(lines)


async def queue_threat_alert(
    session: AsyncSession, machine: MachineContext, detections: list[NewDetection]
) -> int:
    """Queue the alert for the accounts on the immediate cadence.

    No commit here — the caller is the heartbeat, mid-transaction, and the
    whole point is that the alert commits with the detections it names: no mail
    about a rolled-back detection, no detection whose mail was lost between the
    commit and a Mailgun call. Returns how many mails were queued.
    """
    fresh = recent_detections(detections)
    if not fresh:
        return 0
    # Only the accounts whose scope reaches this poste (``user/scope.py``):
    # an alert names a machine, and naming it to somebody confined to another
    # site is exactly what the scope exists to prevent.
    recipients = [
        (user.email, mail_language(user.language))
        for user in await users_for(session, [EmailPreference.IMMEDIATE])
        if await machine_visible(
            session, machine.id, await user_crud.user_scope(session, user.id)
        )
    ]
    if not recipients:
        return 0
    # Only now, once there is someone to tell: one read of the mail settings
    # per heartbeat that brings a fresh detection, never per heartbeat.
    if not (await email_policy(session)).enabled:
        return 0

    # Written once per language among the recipients, each in their own.
    rendered: dict[Language, tuple[str, str]] = {}
    queued = 0
    for address, language in recipients:
        if language not in rendered:
            rendered[language] = render_alert(machine, fresh, language)
        subject, text = rendered[language]
        if queue_email(
            session, to=address, subject=subject, text=text, tone=Tone.URGENT
        ):
            queued += 1
    return queued
