"""What each cadence's mail adds to a count of the present: the day before
for the daily digest, the week for the weekly review — read off the photos of
the parc (``trend``) and the dated rows. Require TIAI_TEST_DATABASE_URL."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.config import settings
from app.features.user.models import Language

STRONG = "correct-horse-battery"


@pytest.fixture
def mail(monkeypatch):
    monkeypatch.setattr(settings, "MAILGUN_DOMAIN", "mg.test.local")
    monkeypatch.setattr(settings, "MAILGUN_API_KEY", "key-test")
    monkeypatch.setattr(settings, "CONSOLE_BASE_URL", "https://tiai.test")


async def _photo(db_session, day: date, counters: dict[str, int]) -> None:
    from app.features.trend.models import TrendDay, TrendSnapshot

    db_session.add(
        TrendDay(day=day, taken_at=datetime.now(UTC), zone="UTC", policies={})
    )
    await db_session.flush()
    db_session.add(TrendSnapshot(day=day, counters=counters))
    await db_session.commit()


async def _machine(db_session, hostname: str, *, days_ago: int = 30, **fields):
    from app.features.machine.models import Machine

    seen = datetime.now(UTC) - timedelta(days=days_ago)
    machine = Machine(
        machine_uuid=str(uuid.uuid4()),
        hostname=hostname,
        token_hash=uuid.uuid4().hex,
        first_seen=seen,
        last_seen=datetime.now(UTC),
        **fields,
    )
    machine_id = machine.id
    db_session.add(machine)
    await db_session.commit()
    return machine_id


async def _alert(db_session, machine_id, rule, *, opened_days_ago, resolved=False):
    from app.features.alert.models import MachineAlert

    now = datetime.now(UTC)
    db_session.add(
        MachineAlert(
            machine_id=machine_id,
            rule=rule,
            opened_at=now - timedelta(days=opened_days_ago),
            resolved_at=now - timedelta(hours=1) if resolved else None,
        )
    )
    await db_session.commit()


async def _user(db_session, email, groups, preference):
    from app.features.user import crud

    user = await crud.create_user(
        db_session, email=email, password=STRONG, groups=groups
    )
    user_id = user.id
    user.email_preference = preference
    db_session.add(user)
    await db_session.commit()
    return user_id


async def _queued(db_session) -> dict[str, object]:
    from sqlmodel import select

    from app.features.notification.models import EmailOutbox

    rows = await db_session.exec(select(EmailOutbox))
    return {row.to_address: row for row in rows.all()}


# --- The daily digest: the day before -----------------------------------------


async def test_the_digest_compares_with_the_last_photo_before_today(db_session):
    from app.features.notification import digest

    today = datetime.now(UTC).date()
    # Today's own photo is not « the day before »; the one of yesterday is.
    await _photo(db_session, today, {"total": 9, "machines_reboot_required": 9})
    await _photo(
        db_session,
        today - timedelta(days=1),
        {"total": 1, "machines_reboot_required": 3, "with_active_threats": 2},
    )
    await _machine(db_session, "PC-NEW", days_ago=0, wu_reboot_required=True)
    old = await _machine(db_session, "PC-OLD")
    await _alert(db_session, old, "disk_low", opened_days_ago=0)
    await _alert(db_session, old, "reboot_pending", opened_days_ago=5, resolved=True)
    await _alert(db_session, old, "disk_unhealthy", opened_days_ago=3)

    built = await digest.build_digest(db_session)

    assert built.previous_day == today - timedelta(days=1)
    assert built.change("total") == 1
    assert built.change("reboot_required") == -2
    assert built.change("with_active_threats") == -2
    # A figure the photo does not keep is compared with nothing.
    assert built.change("outdated_antivirus") is None
    moves = built.activity
    assert (moves.alerts_opened, moves.alerts_resolved, moves.new_machines) == (1, 1, 1)
    assert built.unhealthy_disks == 1

    body = digest.render_digest(built, language=Language.FR)[1].split("\n")
    # The failing disk is a priority of the day, though no « event ».
    assert "  1. 1 poste(s) avec un disque en mauvaise santé" in body
    since = body[body.index("DEPUIS HIER") + 1 : body.index("ÉTAT COURANT") - 1]
    assert since == [
        "  Postes avec une menace active : 2 → 0",
        "  Alertes ouvertes : 1",
        "  Alertes résolues : 1",
        "  Nouveaux postes enregistrés : 1",
    ]
    assert "  Redémarrage requis : 1 poste(s) (−2 depuis hier)" in body


async def test_a_digest_without_a_photo_compares_nothing(db_session):
    from app.features.notification import digest

    await _machine(db_session, "PC-1", wu_reboot_required=True)
    built = await digest.build_digest(db_session)

    assert built.previous is None and built.change("total") is None
    body = digest.render_digest(built, language=Language.FR)[1].split("\n")
    assert body[body.index("DEPUIS HIER") + 1] == "  Rien de nouveau."
    assert "  Redémarrage requis : 1 poste(s)" in body


async def test_an_older_photo_is_named_by_its_day(db_session):
    """A worker stopped over a weekend: « depuis le 28/11 », not « hier »."""
    from app.features.notification import digest

    day = datetime.now(UTC).date() - timedelta(days=3)
    await _photo(db_session, day, {"total": 0, "machines_reboot_required": 0})
    await _machine(db_session, "PC-1", wu_reboot_required=True)

    built = await digest.build_digest(db_session)
    body = digest.render_digest(built, language=Language.FR)[1].split("\n")

    assert f"DEPUIS LE {day:%d/%m}" in body
    assert f"  Redémarrage requis : 1 poste(s) (+1 depuis le {day:%d/%m})" in body


# --- The weekly review ------------------------------------------------------------


async def test_the_review_compares_the_last_photo_with_the_one_a_week_before(
    db_session, mail
):
    from app.features.notification import weekly
    from app.features.user.permissions import BuiltinGroup

    today = datetime.now(UTC).date()
    await _photo(db_session, today, {"total": 12, "machines_with_alerts": 2})
    await _photo(db_session, today - timedelta(days=3), {"total": 50})
    await _photo(
        db_session,
        today - timedelta(days=8),
        {"total": 10, "machines_with_alerts": 5, "open_checks": 1},
    )
    await _machine(db_session, "PC-NEW", days_ago=2)
    owner = await _user(
        db_session, "daily@test.local", [BuiltinGroup.ADMIN], "digest_daily"
    )
    await _machine(db_session, "PC-LATE", days_ago=400, maintenance_owner_id=owner)
    # Reading the parc is not owning its maintenance: whatever their cadence,
    # the accounts with nothing due get no review.
    await _user(db_session, "reader@test.local", [BuiltinGroup.ADMIN], "digest_daily")
    await _user(db_session, "events@test.local", [BuiltinGroup.ADMIN], "digest_events")
    await _user(db_session, "now@test.local", [BuiltinGroup.ADMIN], "immediate")

    assert await weekly.send_weekly_review(db_session) == 1
    queued = await _queued(db_session)
    assert set(queued) == {"daily@test.local"}
    body = queued["daily@test.local"].body.split("\n")
    start = body.index("LE PARC EN UNE SEMAINE")
    assert body[start + 1 : start + 7] == [
        "  Postes enregistrés : 12 (+2)",
        "  Postes avec une menace active : 0 (=)",
        "  Postes avec une alerte ouverte : 2 (−3)",
        "  Postes non conformes : 0 (=)",
        "  Postes en retard de maintenance : 0 (=)",
        "  Postes avec une vérification ouverte : 0 (−1)",
    ]
    happened = body.index("CE QUI S'EST PASSÉ")
    assert body[happened + 1] == "  Nouveaux postes enregistrés : 1"
    assert "Ouvrir la console : https://tiai.test" in body
    assert "<h2" in queued["daily@test.local"].html


async def test_a_young_installation_is_compared_with_its_first_photo(db_session):
    from app.features.notification import weekly

    now = datetime.now(UTC)
    first = now.date() - timedelta(days=2)
    await _photo(db_session, now.date(), {"total": 4})
    await _photo(db_session, first, {"total": 1})

    week = await weekly.build_week(db_session, None, now)
    body = weekly.render_review(week, [], Language.FR)[1].split("\n")

    assert (week.previous_day, week.full_week) == (first, False)
    assert f"LE PARC DEPUIS LE {first:%d/%m}" in body
    assert "  Postes enregistrés : 4 (+3)" in body


async def test_a_quiet_week_without_a_photo_says_so(db_session):
    from app.features.notification import weekly

    week = await weekly.build_week(db_session, None, datetime.now(UTC))
    body = weekly.render_review(week, [], Language.EN)[1].split("\n")

    assert week.current is None
    assert not any(line.startswith("THE FLEET") for line in body)
    assert body[body.index("WHAT HAPPENED") + 1] == "  Nothing happened this week."


async def test_a_week_that_cannot_be_read_leaves_the_tasks(
    client, db_session, mail, monkeypatch
):
    """The figures of the parc failing must not cost an owner what is due."""
    from sqlalchemy import text

    from app.features.notification import weekly
    from app.features.user.permissions import BuiltinGroup

    owner = await _user(
        db_session, "owner@test.local", [BuiltinGroup.TECHNICIAN], "immediate"
    )
    await _machine(db_session, "PC-LATE", days_ago=400, maintenance_owner_id=owner)

    async def broken(session, scope, now):
        await session.exec(text("SELECT 1 / 0"))

    monkeypatch.setattr(weekly, "build_week", broken)
    assert await weekly.send_weekly_review(db_session) == 1
    body = (await _queued(db_session))["owner@test.local"].body
    assert "PC-LATE (sans salle) — en retard" in body
    assert "CE QUI S'EST PASSÉ" not in body
