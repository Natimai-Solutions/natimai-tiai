"""The weekly review: the week the parc had, and what waits for its reader.

It took the place of the weekly maintenance reminder, which only repeated
the « VOS TÂCHES » block of the digest. A review answers what a daily mail
cannot: where the parc stands against a week ago (the photos of the parc,
``trend``), what happened in between (``activity``), and — still — the
reader's own tasks.

Who receives it, on the parc's reminder morning:

* the owners with a maintenance overdue or due soon, as the reminder did;
* the accounts on the daily digest that read the postes — the people who
  asked to be told about the parc whatever happened. « Seulement s'il y a du
  nouveau » asked for the opposite, and gets no review for following the
  parc. One whose digest of the same morning
  already carries « VOS TÂCHES » reads the week alone in the review.

Never an account on « aucun e-mail », and never the figures of the parc to an
account that does not read the postes: its review is its tasks alone.
"""

import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.features.base import utcnow
from app.features.license import crud as license_crud
from app.features.license.crud import LicenseState
from app.features.notification import digest as digest_mail
from app.features.notification.activity import Activity, activity
from app.features.notification.digest_texts import TEXTS as DIGEST_TEXTS
from app.features.notification.language import mail_language, texts_for
from app.features.notification.layout import Tone
from app.features.notification.outbox import queue_email
from app.features.notification.tasks import (
    _personal_block,
    _wants_mail,
    fleet_maintenance,
    mail_date,
)
from app.features.notification.weekly_texts import FIGURES, TEXTS
from app.features.setting.crud import license_expiry_days
from app.features.setting.email_policy import email_policy
from app.features.trend import crud as trend_crud
from app.features.user import crud as user_crud
from app.features.user.models import EmailPreference, Language, User
from app.features.user.permissions import Action, Resource, has_permission
from app.features.user.scope import Scope

logger = logging.getLogger(__name__)

WEEK = timedelta(days=7)


@dataclass
class Week:
    """A week of the parc, as one scope reads it."""

    generated_at: datetime
    activity: Activity
    # The last photo of the parc, and the one a week before it — or the
    # oldest kept, on an installation younger than a week. Either may be
    # missing: no photo yet, or only one.
    current: dict[str, int] | None = None
    previous: dict[str, int] | None = None
    previous_day: date | None = None
    # Whether ``previous`` is a full week back, or only as far as the photos go.
    full_week: bool = True
    licenses: list[LicenseState] = field(default_factory=list)


async def build_week(session: AsyncSession, scope: Scope | None, now: datetime) -> Week:
    """Read the week that ends at ``now`` for the postes ``scope`` reaches."""
    keys = list(FIGURES)
    today = await trend_crud.local_day(session, now)
    week = Week(generated_at=now, activity=await activity(session, scope, now - WEEK))
    latest = await trend_crud.photo_before(
        session, scope, keys, today + timedelta(days=1)
    )
    if latest is None:
        return week
    latest_day, week.current = latest
    before = await trend_crud.photo_before(
        session, scope, keys, latest_day - timedelta(days=6)
    )
    if before is None:
        # Younger than a week: against the first photo there is, if any.
        oldest = await trend_crud.first_photo(session, scope, keys)
        if oldest is not None and oldest[0] < latest_day:
            before = oldest
            week.full_week = False
    if before is not None:
        week.previous_day, week.previous = before
    return week


def _variation(now: int, before: int) -> str:
    change = now - before
    if change == 0:
        return "="
    return f"{'+' if change > 0 else '−'}{abs(change)}"


def render_review(
    week: Week | None,
    personal: list[str],
    language: Language | None = None,
) -> tuple[str, str]:
    """The review as (subject, plain-text body). ``week`` is None for an
    account that does not read the postes: its tasks alone."""
    t = texts_for(TEXTS, language)
    d = texts_for(DIGEST_TEXTS, language)
    now = week.generated_at if week is not None else utcnow()
    subject = t.subject(settings.PROJECT_NAME, mail_date(now))
    body = [t.lead(f"{now - WEEK:%d/%m}", f"{now:%d/%m}"), ""]

    if week is not None:
        if week.current is not None:
            body.append(
                t.title_week
                if week.full_week or week.previous_day is None
                else t.title_since(f"{week.previous_day:%d/%m}")
            )
            for key in FIGURES:
                value = str(week.current.get(key, 0))
                if week.previous is not None:
                    value += (
                        f" ({_variation(week.current.get(key, 0), week.previous[key])})"
                    )
                body.append(t.row(t.figures[key], value))
            body.append("")

        moves = week.activity
        body.append(t.title_activity)
        happened = [
            wording(count)
            for count, wording in (
                (moves.detections, t.detections),
                (moves.alerts_opened, t.alerts_opened),
                (moves.alerts_resolved, t.alerts_resolved),
                (moves.new_machines, t.new_machines),
                (moves.checks_closed, t.checks_closed),
            )
            if count
        ]
        body += happened or [t.quiet_week]
        body.append("")

        if week.licenses:
            body.append(d.title_licenses)
            body += digest_mail.license_lines(d, week.licenses)
            body.append("")

    body += personal
    if settings.console_base_url:
        body += [d.open_console(settings.console_base_url), ""]
    body.append(t.footer)
    return subject, "\n".join(body)


async def send_weekly_review(session: AsyncSession) -> int:
    """Queue the week's review; returns how many were queued."""
    if not (await email_policy(session)).enabled:
        logger.info("Weekly review: no e-mail provider is configured")
        return 0
    users = await session.exec(
        select(User).where(col(User.is_active).is_(True)).order_by(col(User.email))
    )
    now = utcnow()
    # The review goes out at the digest's hour: an owner whose digest of this
    # morning already carries « VOS TÂCHES » would read the same block twice.
    # They have it there; the review brings them the week alone.
    #
    # Asked under a savepoint, and answered « nobody » when it fails: the
    # digest's plan reads the whole parc (every section of every scope), and
    # a failure there must not cost the owners their week's reminder — nor
    # the caller its transaction, which carries the worker's record of the
    # week. The price is an owner told twice, should the digest then go out.
    in_digest: set[uuid.UUID] = set()
    try:
        async with session.begin_nested():
            in_digest = {
                plan.user.id
                for plan in await digest_mail.plan_daily_digest(session)
                if plan.personal
            }
    except Exception:
        logger.warning(
            "Weekly review: today's digest could not be planned, "
            "every owner is told their tasks",
            exc_info=True,
        )
    # Once for the run: the parc's maintenance, and who reaches what.
    fleet = await fleet_maintenance(session, now)
    # One reading of the week per distinct scope, as the digest does.
    weeks: dict[Scope | None, Week | None] = {}
    licenses: list[LicenseState] | None = None
    queued = 0
    for user in users.all():
        if not _wants_mail(user):
            continue
        block, maintenance_due = await _personal_block(session, user, now, fleet=fleet)
        authority = await user_crud.user_authority(session, user.id)
        reads = has_permission(
            authority.permissions, Resource.MACHINE.value, Action.READ.value
        )
        follows = reads and user.email_preference == EmailPreference.DIGEST_DAILY.value
        if not (maintenance_due or follows):
            continue

        week: Week | None = None
        if reads:
            scope = authority.scope
            if scope not in weeks:
                # Under a savepoint, and left out when it fails: the week's
                # figures read the whole parc, and a failure there must not
                # cost an owner the reminder of what is due — nor the caller
                # its transaction, which carries the worker's record of the
                # week.
                try:
                    async with session.begin_nested():
                        weeks[scope] = await build_week(session, scope, now)
                except Exception:
                    logger.warning(
                        "Weekly review: the week of the parc could not be read, "
                        "the review goes out with the tasks alone",
                        exc_info=True,
                    )
                    weeks[scope] = None
            week = weeks[scope]
            if (
                week is not None
                and scope is None
                and has_permission(
                    authority.permissions, Resource.LICENSE.value, Action.READ.value
                )
            ):
                if licenses is None:
                    licenses = await license_crud.attention(
                        session, now.date(), await license_expiry_days(session)
                    )
                week = replace(week, licenses=licenses)
        if user.id in in_digest:
            block = []
        if week is None and not block:
            continue

        subject, text = render_review(week, block, mail_language(user.language))
        if queue_email(
            session, to=user.email, subject=subject, text=text, tone=Tone.WEEKLY
        ):
            queued += 1
    await session.commit()
    logger.info("Weekly review: %d queued", queued)
    return queued
