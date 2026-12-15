"""Verified wake relays (plan-lecture-annuaire.md §4.2, L4): the server
places a relay on the target's site from what it observes itself — the
source address of the heartbeats — and the directory it reads. A relay it
cannot vouch for goes after the others, or not at all; where nothing can be
checked, everyone is as before."""

import ipaddress
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.features.command import texts
from app.features.machine.models import Machine
from app.features.wol.relay import (
    SiteEvidence,
    may_claim,
    relay_on_site,
    target_site,
    trusted_relay,
    verification,
)

SID = "S-1-5-21-1-2-3"
SITE = "Lycée de Tamanui"
NOW = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)


def machine(**kwargs) -> Machine:
    fields = {"location": SITE, "domain": "LYCEE", **kwargs}
    return Machine(id=uuid.uuid4(), machine_uuid=str(uuid.uuid4()), **fields)


def ldap_evidence() -> SiteEvidence:
    return SiteEvidence(
        mode="ldap",
        subnets={
            SID: [
                (ipaddress.ip_network("10.4.0.0/16"), "Tamanui"),
                (ipaddress.ip_network("10.4.9.0/24"), "Annexe"),
                (ipaddress.ip_network("10.5.0.0/16"), "Pahinoa"),
            ]
        },
    )


def on_lan(ip: str, **kwargs) -> Machine:
    fields = {
        "ip_address": ip,
        "ip_prefix_length": 24,
        "last_client_ip": ip,
        "directory_status": "verified",
        "directory_domain_sid": SID,
        **kwargs,
    }
    return machine(**fields)


def test_ldap_mode_places_by_the_address_it_sees_and_the_ad_sites():
    evidence = ldap_evidence()
    target = on_lan("10.4.7.200")
    assert target_site(target, evidence) == "Tamanui"
    # The most specific subnet names the site.
    assert target_site(on_lan("10.4.9.1"), evidence) == "Annexe"

    assert relay_on_site(on_lan("10.4.8.9"), target, evidence)
    # Another AD site, though it declares the target's location.
    assert not relay_on_site(on_lan("10.5.1.1"), target, evidence)
    # Declares one address, comes from another: not vouched for.
    liar = on_lan("10.4.8.9")
    liar.last_client_ip = "10.5.1.1"
    assert not relay_on_site(liar, target, evidence)
    # Not verified against the directory.
    assert not relay_on_site(
        on_lan("10.4.8.9", directory_status="mismatch"), target, evidence
    )
    # Another domain's object.
    assert not relay_on_site(
        on_lan("10.4.8.9", directory_domain_sid="S-1-5-21-9"), target, evidence
    )


def test_relay_mode_places_by_the_egress_a_reader_came_from():
    evidence = SiteEvidence(mode="relay", egress={"lycee": frozenset({"203.0.113.7"})})
    target = machine(last_client_ip="203.0.113.7")
    relay = machine(last_client_ip="203.0.113.7", directory_status="verified")
    assert target_site(target, evidence) == "203.0.113.7"
    assert relay_on_site(relay, target, evidence)
    assert not relay_on_site(
        machine(last_client_ip="198.51.100.1", directory_status="verified"),
        target,
        evidence,
    )
    assert not relay_on_site(
        machine(last_client_ip="203.0.113.7", directory_status="unknown"),
        target,
        evidence,
    )
    # A target last seen from an address no reader came from: nothing to check.
    away = machine(last_client_ip="198.51.100.1")
    assert verification(relay, away, evidence) is None


def test_nothing_checkable_leaves_every_relay_as_before(monkeypatch):
    monkeypatch.setattr(settings, "WOL_RELAY_SUBNET_GRACE_SECONDS", 90)
    target = on_lan("10.4.7.200")
    unverified = on_lan("10.4.7.9", directory_status="unknown")
    assert verification(unverified, target, None) is None
    assert may_claim(unverified, target, queued_at=NOW, now=NOW, evidence=None)
    # The target's address is in no subnet the directory names.
    outside = on_lan("192.168.1.20")
    assert verification(unverified, outside, ldap_evidence()) is None


def test_an_unverified_relay_goes_after_or_not_at_all(monkeypatch):
    monkeypatch.setattr(settings, "WOL_RELAY_SUBNET_GRACE_SECONDS", 90)
    monkeypatch.setattr(settings, "WOL_RELAY_UNVERIFIED_GRACE_SECONDS", 180)
    monkeypatch.setattr(settings, "WOL_RELAY_VERIFIED_ONLY", False)
    evidence = ldap_evidence()
    target = on_lan("10.4.7.200")
    verified = on_lan("10.4.7.9")
    unverified = on_lan("10.4.7.10", directory_status="unknown")

    assert may_claim(verified, target, queued_at=NOW, now=NOW, evidence=evidence)
    # Same subnet, but not vouched for: waits behind the verified ones.
    assert not may_claim(unverified, target, queued_at=NOW, now=NOW, evidence=evidence)
    later = NOW + timedelta(seconds=180)
    assert may_claim(unverified, target, queued_at=NOW, now=later, evidence=evidence)

    monkeypatch.setattr(settings, "WOL_RELAY_VERIFIED_ONLY", True)
    assert not may_claim(
        unverified, target, queued_at=NOW, now=later, evidence=evidence
    )
    assert may_claim(verified, target, queued_at=NOW, now=NOW, evidence=evidence)


def test_a_poste_gone_from_the_directory_relays_nothing(monkeypatch):
    monkeypatch.setattr(settings, "WOL_RELAY_MIN_AGE_MINUTES", 0)
    monkeypatch.setattr(settings, "DIRECTORY_VERIFY", "ldap")
    stale = on_lan(
        "10.4.7.9",
        directory_status="stale",
        agent_version="1.2.0",
        first_seen=NOW - timedelta(days=1),
    )
    assert not trusted_relay(stale, NOW)
    monkeypatch.setattr(settings, "DIRECTORY_VERIFY", "off")
    assert trusted_relay(stale, NOW)


def test_the_verdict_names_an_unverified_relay():
    assert texts.relayed("PC-9", "émis") == "Relayé par PC-9 — émis"
    assert (
        texts.relayed("PC-9", "émis", unverified=True)
        == "Relayé par PC-9 (poste non vérifié) — émis"
    )


# --- End to end, mode ldap (requires TIAI_TEST_DATABASE_URL) ---------------


@pytest.fixture
def verified_relays(monkeypatch):
    for name, value in (
        ("WOL_RELAY_ENABLED", True),
        ("WOL_RELAY_SUBNET_GRACE_SECONDS", 90),
        ("WOL_RELAY_UNVERIFIED_GRACE_SECONDS", 180),
        ("WOL_RELAY_VERIFIED_ONLY", False),
        ("WOL_RELAY_MIN_AGE_MINUTES", 0),
        ("DIRECTORY_VERIFY", "ldap"),
    ):
        monkeypatch.setattr(settings, name, value)

    def forbid(*_args, **_kwargs):
        raise AssertionError("the server emitted a packet in relay mode")

    monkeypatch.setattr("app.features.wol.sender._emit", forbid)


async def test_the_verified_relay_takes_the_wake_and_the_other_waits(
    client, db_session, verified_relays
):
    from sqlalchemy import update

    from app.features.base import utcnow
    from app.features.command.models import Command
    from app.features.directory.models import DirectoryDomain
    from tests.test_api_wol_relay import _admin_headers, _enroll, _heartbeat, _wake

    # The test client comes from 127.0.0.1: the site's subnet, for the AD.
    db_session.add(
        DirectoryDomain(
            sid=SID,
            name="lycee.local",
            netbios_name="LYCEE",
            subnets=[{"subnet": "127.0.0.0/8", "site": "Tamanui"}],
            last_read_at=utcnow(),
        )
    )
    await db_session.commit()

    postes = {}
    for name, mac in (
        ("target", "AA:BB:CC:DD:EE:01"),
        ("checked", None),
        ("unchecked", None),
    ):
        postes[name] = await _enroll(client, f"m-{name}", location=SITE, domain="LYCEE")
        await _heartbeat(
            client,
            postes[name]["token"],
            location=SITE,
            ip_address="127.0.0.1",
            ip_prefix_length=8,
            **({"mac_address": mac} if mac else {}),
        )
    for name, status in (
        ("target", "verified"),
        ("checked", "verified"),
        ("unchecked", "unknown"),
    ):
        await db_session.exec(
            update(Machine)
            .where(Machine.id == uuid.UUID(postes[name]["machine_id"]))
            .values(directory_status=status, directory_domain_sid=SID)
        )
    await db_session.exec(
        update(Machine)
        .where(Machine.id == uuid.UUID(postes["target"]["machine_id"]))
        .values(last_seen=utcnow() - timedelta(hours=3))
    )
    await db_session.commit()
    target = await db_session.get(Machine, uuid.UUID(postes["target"]["machine_id"]))
    await db_session.refresh(target)
    assert target.last_client_ip == "127.0.0.1"

    headers = await _admin_headers(client, db_session)
    assert (await _wake(client, headers, postes["target"]["machine_id"]))["relayed"]

    # Same subnet, same location — but not vouched for by the directory.
    assert (await _heartbeat(client, postes["unchecked"]["token"]))["commands"] == []
    handed = (await _heartbeat(client, postes["checked"]["token"]))["commands"]
    assert [c["type"] for c in handed] == ["wake_on_lan"]
    command = await db_session.get(Command, uuid.UUID(handed[0]["id"]))
    await db_session.refresh(command)
    assert command.relay_verified is True


async def test_an_unverified_relay_signs_its_verdict(
    client, db_session, verified_relays
):
    from sqlalchemy import update

    from app.features.base import utcnow
    from app.features.command.models import Command
    from app.features.directory.models import DirectoryDomain
    from tests.test_api_wol_relay import _admin_headers, _enroll, _heartbeat, _wake

    db_session.add(
        DirectoryDomain(
            sid=SID,
            name="lycee.local",
            netbios_name="LYCEE",
            subnets=[{"subnet": "127.0.0.0/8", "site": "Tamanui"}],
            last_read_at=utcnow(),
        )
    )
    await db_session.commit()
    target = await _enroll(client, "m-target", location=SITE, domain="LYCEE")
    await _heartbeat(
        client,
        target["token"],
        location=SITE,
        ip_address="127.0.0.1",
        ip_prefix_length=8,
        mac_address="AA:BB:CC:DD:EE:02",
    )
    relay = await _enroll(client, "m-relay", location=SITE, domain="LYCEE")
    await _heartbeat(
        client,
        relay["token"],
        location=SITE,
        ip_address="127.0.0.1",
        ip_prefix_length=8,
    )
    await db_session.exec(
        update(Machine)
        .where(Machine.id == uuid.UUID(target["machine_id"]))
        .values(
            directory_domain_sid=SID,
            directory_status="verified",
            last_seen=utcnow() - timedelta(hours=3),
        )
    )
    await db_session.commit()

    headers = await _admin_headers(client, db_session)
    await _wake(client, headers, target["machine_id"])
    assert (await _heartbeat(client, relay["token"]))["commands"] == []
    # Nobody verified took it: past the grace, the unverified one does.
    await db_session.exec(
        update(Command)
        .where(Command.machine_id == uuid.UUID(target["machine_id"]))
        .values(created_at=utcnow() - timedelta(seconds=200))
    )
    await db_session.commit()
    handed = (await _heartbeat(client, relay["token"]))["commands"]
    assert len(handed) == 1
    resp = await client.post(
        f"/api/v1/agent/commands/{handed[0]['id']}/result",
        headers={"Authorization": f"Bearer {relay['token']}"},
        json={
            "status": "succeeded",
            "output": "Paquet magique émis",
            "message_code": "wol.relay.sent",
        },
    )
    assert resp.status_code == 200, resp.text
    command = await db_session.get(Command, uuid.UUID(handed[0]["id"]))
    await db_session.refresh(command)
    assert command.relay_verified is False
    assert "(poste non vérifié)" in command.result_output
    assert command.result_params["relay_unverified"] is True
