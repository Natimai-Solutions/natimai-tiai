"""The server reading the directory itself (plan-lecture-annuaire.md, mode
ldap): the configuration it refuses, the reading against ldap3's mock
server, the verdicts and the rooms, « Tester la connexion », and a failure
that says why without saying more."""

import struct
import uuid

import pytest
from ldap3 import MOCK_SYNC, OFFLINE_AD_2012_R2, Connection, Server
from sqlmodel import col, select

from tests.test_api_inventory import _admin_headers, _enroll, _heartbeat

BASE = "OU=Postes,DC=lycee,DC=local"
OU_DN = f"OU=Salle B12,{BASE}"
BIND_DN = "CN=svc-tiai,OU=Services,DC=lycee,DC=local"
SID_BYTES = bytes([1, 4, 0, 0, 0, 0, 0, 5, 21, 0, 0, 0]) + struct.pack(
    "<III", 1111, 2222, 3333
)
SID = "S-1-5-21-1111-2222-3333"


def _directory(password="secret", *, with_base=True):
    """An AD-like directory in ldap3's mock server, and a factory of bound
    connections to it, as ``ldap.connect`` returns them."""
    server = Server("mock", get_info=OFFLINE_AD_2012_R2)
    store = Connection(server, client_strategy=MOCK_SYNC)
    store.strategy.add_entry(BIND_DN, {"objectClass": "user", "userPassword": "secret"})
    store.strategy.add_entry(
        "DC=lycee,DC=local", {"objectClass": "domainDNS", "objectSid": SID_BYTES}
    )
    store.strategy.add_entry(
        "CN=LYCEE,CN=Partitions,CN=Configuration,DC=lycee,DC=local",
        {
            "objectClass": "crossRef",
            "nCName": "DC=lycee,DC=local",
            "nETBIOSName": "LYCEE",
            "dnsRoot": "lycee.local",
        },
    )
    store.strategy.add_entry(
        "CN=10.1.0.0/16,CN=Subnets,CN=Sites,CN=Configuration,DC=lycee,DC=local",
        {
            "objectClass": "subnet",
            "cn": "10.1.0.0/16",
            "siteObject": "CN=Tamanui,CN=Sites,CN=Configuration,DC=lycee,DC=local",
        },
    )
    if with_base:
        store.strategy.add_entry(BASE, {"objectClass": "organizationalUnit"})

    def add(host, *, ou_dn=OU_DN, location=None, disabled=False):
        store.strategy.add_entry(
            f"CN={host},{ou_dn}",
            {
                "objectClass": "computer",
                "sAMAccountName": f"{host}$",
                "dNSHostName": f"{host.lower()}.lycee.local",
                "objectGUID": uuid.uuid4().bytes_le,
                "userAccountControl": 4096 | (2 if disabled else 0),
                **({"location": location} if location else {}),
            },
        )

    def connect():
        conn = Connection(
            server, user=BIND_DN, password=password, client_strategy=MOCK_SYNC
        )
        # The mock shares the store's entries through the server object.
        conn.strategy.entries = store.strategy.entries
        if not conn.bind():
            from app.features.directory import ldap

            raise ldap.LdapFailure(ldap.CREDENTIALS)
        return conn

    return add, connect


@pytest.fixture
def ldap_mode(monkeypatch):
    for name, value in (
        ("DIRECTORY_VERIFY", "ldap"),
        ("DIRECTORY_CONFIRM_MOVES", 20),
        ("LDAP_URL", ["ldaps://dc1.lycee.local"]),
        ("LDAP_BIND_DN", BIND_DN),
        ("LDAP_BIND_PASSWORD", "secret"),
        ("LDAP_BASE_DN", BASE),
    ):
        monkeypatch.setattr(f"app.core.config.settings.{name}", value)


async def _poste(client, host, domain="LYCEE"):
    return await _enroll(client, str(uuid.uuid4()), hostname=host, domain=domain)


async def _machine(db_session, enrolled):
    from app.features.machine.models import Machine

    m = await db_session.get(Machine, uuid.UUID(enrolled["machine_id"]))
    await db_session.refresh(m)
    return m


async def _sync(db_session, monkeypatch):
    from app.core import worker

    monkeypatch.setattr(worker, "engine", db_session.bind)
    return await worker.sync_directory()


def test_ldap_mode_refuses_an_incomplete_or_cleartext_configuration():
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="LDAP_BIND_PASSWORD"):
        Settings(
            DIRECTORY_VERIFY="ldap",
            LDAP_URL="ldaps://dc1",
            LDAP_BIND_DN=BIND_DN,
            LDAP_BASE_DN=BASE,
        )
    with pytest.raises(ValidationError, match="not an ldaps"):
        Settings(
            DIRECTORY_VERIFY="ldap",
            LDAP_URL="https://dc1",
            LDAP_BIND_DN=BIND_DN,
            LDAP_BIND_PASSWORD="x",
            LDAP_BASE_DN=BASE,
        )
    with pytest.raises(ValidationError, match="LDAP_CA_FILE"):
        Settings(
            DIRECTORY_VERIFY="ldap",
            LDAP_URL="ldaps://dc1",
            LDAP_BIND_DN=BIND_DN,
            LDAP_BIND_PASSWORD="x",
            LDAP_BASE_DN=BASE,
            LDAP_CA_FILE="/nowhere/ca.pem",
        )
    ok = Settings(
        DIRECTORY_VERIFY="ldap",
        LDAP_URL="ldaps://dc1,ldap://dc2",
        LDAP_BIND_DN=BIND_DN,
        LDAP_BIND_PASSWORD="x",
        LDAP_BASE_DN=BASE,
    )
    assert ok.LDAP_URL == ["ldaps://dc1", "ldap://dc2"]


def test_ldap_url_requires_start_tls_unless_plaintext_is_allowed(monkeypatch):
    from app.features.directory import ldap

    monkeypatch.setattr("app.core.config.settings.LDAP_ALLOW_PLAINTEXT", False)
    server, start_tls = ldap._server("ldap://dc1.lycee.local")
    assert start_tls and not server.ssl
    server, start_tls = ldap._server("ldaps://dc1.lycee.local")
    assert not start_tls and server.ssl
    monkeypatch.setattr("app.core.config.settings.LDAP_ALLOW_PLAINTEXT", True)
    _server, start_tls = ldap._server("ldap://dc1.lycee.local")
    assert not start_tls


def test_the_reading_names_the_domain_its_subnets_and_its_computers(monkeypatch):
    from app.features.directory import ldap

    add, connect = _directory()
    add("PC-1", location="Salle 12")
    add("PC-2", disabled=True)
    monkeypatch.setattr(ldap, "connect", connect)
    monkeypatch.setattr("app.core.config.settings.LDAP_BASE_DN", BASE)

    reading = ldap.read()
    assert (reading.domain_sid, reading.netbios_name, reading.domain_name) == (
        SID,
        "LYCEE",
        "lycee.local",
    )
    assert reading.subnets == [{"subnet": "10.1.0.0/16", "site": "Tamanui"}]
    by_sam = {o.sam_account_name: o for o in reading.objects}
    assert set(by_sam) == {"PC-1$", "PC-2$"}
    assert by_sam["PC-1$"].distinguished_name == f"CN=PC-1,{OU_DN}"
    assert by_sam["PC-1$"].location == "Salle 12"
    assert not by_sam["PC-1$"].disabled and by_sam["PC-2$"].disabled
    uuid.UUID(by_sam["PC-1$"].object_guid)


def test_check_connection_says_why_and_nothing_more(monkeypatch):
    from app.features.directory import ldap

    monkeypatch.setattr("app.core.config.settings.LDAP_BASE_DN", BASE)
    _add, connect = _directory(password="wrong")
    monkeypatch.setattr(ldap, "connect", connect)
    assert ldap.check_connection() == ldap.CheckOutcome(ok=False, code="credentials")

    _add, connect = _directory(with_base=False)
    monkeypatch.setattr(ldap, "connect", connect)
    assert ldap.check_connection().code == "base_not_found"

    _add, connect = _directory()
    monkeypatch.setattr(ldap, "connect", connect)
    assert ldap.check_connection() == ldap.CheckOutcome(
        ok=True, domain="lycee.local", netbios_name="LYCEE"
    )


def test_a_dc_nobody_answers_on_is_unreachable(monkeypatch):
    from app.features.directory import ldap

    for name, value in (
        ("LDAP_URL", ["ldaps://127.0.0.1:1"]),
        ("LDAP_BIND_DN", BIND_DN),
        ("LDAP_BIND_PASSWORD", "secret"),
        ("LDAP_TIMEOUT_SECONDS", 2),
    ):
        monkeypatch.setattr(f"app.core.config.settings.{name}", value)
    outcome = ldap.check_connection()
    assert outcome == ldap.CheckOutcome(ok=False, code="unreachable")


async def test_the_server_reads_files_and_verifies(
    client, db_session, monkeypatch, ldap_mode
):
    from app.features.directory import ldap

    monkeypatch.setattr("app.core.config.settings.ROOM_SOURCE", "ad_ou")
    add, connect = _directory()
    for host in ("PC-1", "PC-2"):
        add(host)
    add("PC-3", disabled=True)
    add("PC-NOT-ENROLLED")
    monkeypatch.setattr(ldap, "connect", connect)

    admin = await _admin_headers(client, db_session)
    pc1, pc2, pc3 = [await _poste(client, h) for h in ("PC-1", "PC-2", "PC-3")]
    await _poste(client, "PC-OTHER", domain="AUTRE")
    await _heartbeat(
        client,
        pc2["token"],
        inventory={
            "hash": "b",
            "directory": {"distinguished_name": "CN=PC-2,OU=Profs,DC=lycee,DC=local"},
        },
    )

    assert await _sync(db_session, monkeypatch) == 1
    m1, m2, m3 = [await _machine(db_session, p) for p in (pc1, pc2, pc3)]
    assert m1.directory_status == "verified" and m1.directory_domain_sid == SID
    # Filed by what the directory says, not by what PC-2 declares.
    assert m2.directory_status == "mismatch"
    assert m3.directory_status == "stale"

    from app.features.room.models import Room

    room = await db_session.get(Room, m1.room_id)
    assert room is not None and room.name == "Salle B12"
    assert room.ad_key == f"{SID}|{OU_DN}"
    assert m2.room_id == m1.room_id

    from app.features.directory.models import DirectoryRecord

    records = (await db_session.exec(select(DirectoryRecord))).all()
    assert {r.source for r in records} == {"ldap"}
    assert sorted(r.sam_account_name for r in records) == ["PC-1$", "PC-2$", "PC-3$"]

    state = (await client.get("/api/v1/directory", headers=admin)).json()
    assert state["mode"] == "ldap"
    assert state["ldap"]["error"] is None
    assert state["ldap"]["objects_read"] == 4
    assert state["ldap"]["base_dn"] == BASE
    assert "secret" not in str(state)
    assert state["domains"][0]["netbios_name"] == "LYCEE"
    assert state["domains"][0]["readers"] == []

    # Not due again before DIRECTORY_SYNC_MINUTES.
    assert await _sync(db_session, monkeypatch) == 0


async def test_a_failed_reading_is_kept_as_a_code_and_retried(
    client, db_session, monkeypatch, ldap_mode, caplog
):
    from datetime import timedelta

    from app.features.base import utcnow
    from app.features.directory import ldap, sync

    def refused():
        raise ldap.LdapFailure(ldap.CREDENTIALS)

    monkeypatch.setattr(ldap, "connect", refused)
    admin = await _admin_headers(client, db_session)
    assert await _sync(db_session, monkeypatch) == 0
    state = (await client.get("/api/v1/directory", headers=admin)).json()
    assert state["ldap"]["error"] == "credentials"
    assert state["ldap"]["last_success_at"] is None
    assert "secret" not in caplog.text

    stored = await sync.ldap_state(db_session)
    assert not sync.due(stored, stored.attempt_at + timedelta(minutes=4))
    assert sync.due(stored, stored.attempt_at + timedelta(minutes=5))
    assert stored.attempt_at <= utcnow()


async def test_designation_and_test_belong_to_their_mode(
    client, db_session, monkeypatch, ldap_mode
):
    from app.features.directory import ldap

    admin = await _admin_headers(client, db_session)
    poste = await _poste(client, "SRV-ADM")
    resp = await client.post(
        f"/api/v1/directory/readers/{poste['machine_id']}", headers=admin
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "directory.not_relay"

    _add, connect = _directory()
    monkeypatch.setattr(ldap, "connect", connect)
    resp = await client.post("/api/v1/directory/test", headers=admin)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "ok": True,
        "code": None,
        "domain": "lycee.local",
        "netbios_name": "LYCEE",
    }

    monkeypatch.setattr("app.core.config.settings.DIRECTORY_VERIFY", "relay")
    resp = await client.post("/api/v1/directory/test", headers=admin)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "directory.not_ldap"

    from app.features.audit.models import AuditEntry

    assert not (
        await db_session.exec(
            select(AuditEntry).where(col(AuditEntry.action).like("directory.reader%"))
        )
    ).all()
