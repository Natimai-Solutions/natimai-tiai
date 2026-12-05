"""The e-mail outbox: queued in the caller's transaction, drained with retries.

DB-backed (require TIAI_TEST_DATABASE_URL) except the backoff arithmetic.
Mailgun is never reached: the drain tests monkeypatch ``send_email`` where the
outbox module imported it.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings


@pytest.fixture
def mailgun_configured(monkeypatch):
    """queue_email refuses to queue when Mailgun is off — most tests want it on."""
    monkeypatch.setattr(settings, "MAILGUN_DOMAIN", "mg.test.local")
    monkeypatch.setattr(settings, "MAILGUN_API_KEY", "key-test")


class _Mailgun:
    """Stand-in for the Mailgun client, scripted to fail for chosen addresses."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.failing: set[str] = set()

    async def __call__(
        self,
        subject: str,
        text: str,
        to: list[str] | None = None,
        *,
        policy=None,
        html: str | None = None,
    ):
        if to and to[0] in self.failing:
            raise RuntimeError("mailgun said no")
        self.sent.append({"subject": subject, "text": text, "to": to, "html": html})
        return True


async def _rows(db_session):
    from sqlmodel import col, select

    from app.features.notification.models import EmailOutbox

    result = await db_session.exec(
        select(EmailOutbox).order_by(col(EmailOutbox.to_address))
    )
    return result.all()


# --- queueing ---------------------------------------------------------------


async def test_a_queued_mail_lives_and_dies_with_the_callers_transaction(
    db_session, mailgun_configured
):
    from app.features.notification.outbox import queue_email

    assert queue_email(db_session, to="a@test.local", subject="s", text="t") is True
    await db_session.rollback()
    assert await _rows(db_session) == []

    assert queue_email(db_session, to="a@test.local", subject="s", text="t") is True
    await db_session.commit()

    (row,) = await _rows(db_session)
    assert (row.to_address, row.status, row.attempts) == ("a@test.local", "pending", 0)


async def test_nothing_is_queued_when_mailgun_is_not_configured(db_session):
    """Parity with the old direct send: no configuration, no mail — and no
    backlog of rows nothing will ever be able to send."""
    from app.features.notification.outbox import queue_email

    assert queue_email(db_session, to="a@test.local", subject="s", text="t") is False
    await db_session.commit()
    assert await _rows(db_session) == []


# --- draining ---------------------------------------------------------------


async def test_drain_sends_the_due_mail_and_marks_it_sent(
    db_session, mailgun_configured, monkeypatch
):
    from app.features.notification import outbox

    outbox.queue_email(db_session, to="a@test.local", subject="Sujet A", text="corps")
    outbox.queue_email(db_session, to="b@test.local", subject="Sujet B", text="corps")
    await db_session.commit()

    mailgun = _Mailgun()
    monkeypatch.setattr(outbox, "send_email", mailgun)

    assert await outbox.send_pending(db_session) == 2

    rows = await _rows(db_session)
    assert [(r.status, r.to_address) for r in rows] == [
        ("sent", "a@test.local"),
        ("sent", "b@test.local"),
    ]
    assert all(r.sent_at is not None for r in rows)
    assert [call["to"] for call in mailgun.sent] == [["a@test.local"], ["b@test.local"]]
    # Each mail leaves with the HTML twin that was queued with it.
    assert [call["html"] for call in mailgun.sent] == [r.html for r in rows]
    assert all("corps" in r.html and "<html>" in r.html for r in rows)


async def test_a_mail_not_yet_due_waits_its_turn(
    db_session, mailgun_configured, monkeypatch
):
    from app.features.notification import outbox
    from app.features.notification.models import EmailOutbox

    db_session.add(
        EmailOutbox(
            to_address="later@test.local",
            subject="s",
            body="t",
            next_attempt_at=datetime.now(UTC) + timedelta(minutes=30),
        )
    )
    await db_session.commit()

    mailgun = _Mailgun()
    monkeypatch.setattr(outbox, "send_email", mailgun)

    assert await outbox.send_pending(db_session) == 0
    assert mailgun.sent == []


async def test_a_failure_backs_off_instead_of_losing_the_mail(
    db_session, mailgun_configured, monkeypatch
):
    from app.features.notification import outbox

    outbox.queue_email(db_session, to="down@test.local", subject="s", text="t")
    outbox.queue_email(db_session, to="fine@test.local", subject="s", text="t")
    await db_session.commit()

    mailgun = _Mailgun()
    mailgun.failing = {"down@test.local"}
    monkeypatch.setattr(outbox, "send_email", mailgun)

    # One address failing does not cost the other its mail.
    assert await outbox.send_pending(db_session) == 1

    failed, sent = await _rows(db_session)
    assert (sent.to_address, sent.status) == ("fine@test.local", "sent")
    assert (failed.status, failed.attempts) == ("pending", 1)
    assert "mailgun said no" in (failed.last_error or "")
    assert failed.next_attempt_at > datetime.now(UTC)

    # Not due again yet: an immediate re-drain must not hammer Mailgun.
    assert await outbox.send_pending(db_session) == 0


def test_the_backoff_doubles_from_a_minute_and_caps_at_an_hour():
    from app.features.notification.outbox import _retry_delay

    assert _retry_delay(1) == timedelta(seconds=60)
    assert _retry_delay(2) == timedelta(seconds=120)
    assert _retry_delay(5) == timedelta(seconds=960)
    assert _retry_delay(12) == timedelta(hours=1)


async def test_a_mail_is_abandoned_after_the_last_attempt(
    db_session, mailgun_configured, monkeypatch
):
    from app.features.notification import outbox
    from app.features.notification.models import EmailOutbox

    db_session.add(
        EmailOutbox(
            to_address="dead@test.local",
            subject="s",
            body="t",
            attempts=settings.EMAIL_MAX_ATTEMPTS - 1,
        )
    )
    await db_session.commit()

    mailgun = _Mailgun()
    mailgun.failing = {"dead@test.local"}
    monkeypatch.setattr(outbox, "send_email", mailgun)

    assert await outbox.send_pending(db_session) == 0

    (row,) = await _rows(db_session)
    assert row.status == "abandoned"
    assert row.attempts == settings.EMAIL_MAX_ATTEMPTS
    assert "mailgun said no" in (row.last_error or "")

    # Abandoned means abandoned: no further drain ever touches it.
    mailgun.failing = set()
    assert await outbox.send_pending(db_session) == 0
    assert mailgun.sent == []


# --- purge ------------------------------------------------------------------


async def test_purge_drops_only_old_settled_rows(db_session):
    from app.features.notification import outbox
    from app.features.notification.models import EmailOutbox, EmailStatus

    old = datetime.now(UTC) - timedelta(days=settings.EMAIL_OUTBOX_RETENTION_DAYS + 1)
    for to, status, created_at in [
        ("old-sent@test.local", EmailStatus.SENT, old),
        ("old-abandoned@test.local", EmailStatus.ABANDONED, old),
        # A pending row is a mail still owed, whatever its age.
        ("old-pending@test.local", EmailStatus.PENDING, old),
        ("recent-sent@test.local", EmailStatus.SENT, datetime.now(UTC)),
    ]:
        db_session.add(
            EmailOutbox(
                to_address=to,
                subject="s",
                body="t",
                status=status,
                created_at=created_at,
            )
        )
    await db_session.commit()

    assert await outbox.purge_settled(db_session) == 2

    remaining = {row.to_address for row in await _rows(db_session)}
    assert remaining == {"old-pending@test.local", "recent-sent@test.local"}


# --- Acceptance, 2026-11: a hard kill, a silent server -----------------------------


async def _queue(db_session, n: int) -> None:
    from app.features.notification.outbox import queue_email

    for i in range(n):
        queue_email(db_session, to=f"r{i}@test.local", subject="s", text="t")
    await db_session.commit()


async def test_a_kill_mid_drain_keeps_what_was_delivered(
    db_session, mailgun_configured, monkeypatch
):
    """Each delivered mail is recorded as soon as it is sent: a worker killed
    on the third mail re-sends the third, not the two before it."""
    import asyncio

    from app.features.notification import outbox
    from app.features.notification.models import EmailStatus

    await _queue(db_session, 5)
    sent: list[str] = []

    async def deliver_then_die(subject, text, to, *, policy=None, html=None):
        if len(sent) == 2:
            raise asyncio.CancelledError  # the process going down
        sent.append(to[0])
        return True

    monkeypatch.setattr(outbox, "send_email", deliver_then_die)
    with pytest.raises(asyncio.CancelledError):
        await outbox.send_pending(db_session)
    await db_session.rollback()

    statuses = {r.to_address: r.status for r in await _rows(db_session)}
    assert [a for a, s in statuses.items() if s == EmailStatus.SENT] == sent
    assert sum(s == EmailStatus.PENDING for s in statuses.values()) == 3


async def test_a_drain_stops_starting_mails_past_its_budget(
    db_session, mailgun_configured, monkeypatch
):
    """A server that takes its time on every mail: the drain stops starting
    new ones once its budget is spent; the rest stays due, untouched."""
    import asyncio

    from app.features.notification import outbox
    from app.features.notification.models import EmailStatus

    await _queue(db_session, 6)

    async def slow(subject, text, to, *, policy=None, html=None):
        await asyncio.sleep(0.2)
        return True

    monkeypatch.setattr(outbox, "send_email", slow)
    sent = await outbox.send_pending(db_session, budget_seconds=0.3)
    assert 1 <= sent <= 3
    rows = await _rows(db_session)
    pending = [r for r in rows if r.status == EmailStatus.PENDING]
    assert len(pending) == 6 - sent
    assert all(r.attempts == 0 for r in pending)


async def test_a_drain_starts_no_mail_once_the_stop_is_asked(
    db_session, mailgun_configured, monkeypatch
):
    """The worker is asked to stop while the second mail is being sent: that
    one is finished and recorded, the others are left as they were — due,
    never tried — for the next start."""
    import asyncio

    from app.features.notification import outbox
    from app.features.notification.models import EmailStatus

    await _queue(db_session, 5)
    stop = asyncio.Event()
    delivered: list[str] = []

    async def deliver(subject, text, to, *, policy=None, html=None):
        delivered.append(to[0])
        if len(delivered) == 2:
            stop.set()
        return True

    monkeypatch.setattr(outbox, "send_email", deliver)
    assert await outbox.send_pending(db_session, stop=stop) == 2

    rows = await _rows(db_session)
    assert [r.to_address for r in rows if r.status == EmailStatus.SENT] == delivered
    pending = [r for r in rows if r.status == EmailStatus.PENDING]
    assert len(pending) == 3
    assert all(r.attempts == 0 and r.last_error is None for r in pending)

    # A stop asked before the drain began: nothing is started at all.
    assert await outbox.send_pending(db_session, stop=stop) == 0
    assert len(delivered) == 2
