"""The server reading the directory itself (plan-lecture-annuaire.md §3.1,
mode ``ldap``): one domain, a read-only service account, LDAPS or StartTLS
with the certificate checked.

Blocking (``ldap3`` is synchronous): called from the worker through
``asyncio.to_thread``, never from a request but for « Tester la connexion »,
which runs in a thread too. Every operation is bounded by
``LDAP_TIMEOUT_SECONDS`` and a reading by ``MAX_OBJECTS``.

Nothing here writes to the directory, and nothing here lets the password or
the server's own error text out: a failure is reduced to a code
(``LdapFailure``) before anyone logs or returns it.
"""

import logging
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from ldap3 import BASE, LEVEL, SIMPLE, SUBTREE, Connection, Server, Tls
from ldap3.core import exceptions as ldap_exc
from ldap3.protocol.formatters.formatters import format_sid
from ldap3.utils.conv import escape_filter_chars

from app.core.config import settings as env
from app.features.directory.crud import Reading, ReadObject

logger = logging.getLogger(__name__)

# Computer objects read at most: a parc of a few thousand postes is read in
# seconds; past this the reading is cut and says so in the log.
MAX_OBJECTS = 100_000
PAGE_SIZE = 500
# userAccountControl: ACCOUNTDISABLE.
_UAC_DISABLED = 0x2

_COMPUTER_ATTRIBUTES = [
    "sAMAccountName",
    "dNSHostName",
    "objectGUID",
    "location",
    "userAccountControl",
]

# Why a connection or a reading failed, as the console words it (plan §6).
UNREACHABLE = "unreachable"
CERTIFICATE = "certificate"
CREDENTIALS = "credentials"
BASE_NOT_FOUND = "base_not_found"
DOMAIN_UNREADABLE = "domain_unreadable"
ERROR = "error"
CODES = (
    UNREACHABLE,
    CERTIFICATE,
    CREDENTIALS,
    BASE_NOT_FOUND,
    DOMAIN_UNREADABLE,
    ERROR,
)


class LdapFailure(Exception):
    """A failure reduced to its code: safe to log and to return."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def urls() -> list[str]:
    value = env.LDAP_URL
    return [
        u.strip() for u in ([value] if isinstance(value, str) else value) if u.strip()
    ]


def _server(url: str) -> tuple[Server, bool]:
    """The server for one URL, and whether StartTLS must follow the open."""
    secure = url.lower().startswith("ldaps://")
    tls = Tls(
        validate=ssl.CERT_REQUIRED,
        version=ssl.PROTOCOL_TLS_CLIENT,
        ca_certs_file=env.LDAP_CA_FILE or None,
    )
    server = Server(
        url,
        use_ssl=secure,
        tls=tls,
        connect_timeout=env.LDAP_TIMEOUT_SECONDS,
        get_info="NO_INFO",
    )
    return server, not secure and not env.LDAP_ALLOW_PLAINTEXT


def _classify(exc: BaseException) -> str:
    text = str(exc).lower()
    if (
        "certificate" in text
        or "ssl" in text
        or isinstance(exc, ldap_exc.LDAPStartTLSError)
    ):
        return CERTIFICATE
    if isinstance(
        exc,
        ldap_exc.LDAPSocketOpenError
        | ldap_exc.LDAPSocketReceiveError
        | ldap_exc.LDAPSocketSendError
        | ldap_exc.LDAPSessionTerminatedByServerError,
    ):
        return UNREACHABLE
    return ERROR


def _connect_one(url: str) -> Connection:
    server, start_tls = _server(url)
    conn = Connection(
        server,
        user=env.LDAP_BIND_DN,
        password=env.LDAP_BIND_PASSWORD,
        authentication=SIMPLE,
        receive_timeout=env.LDAP_TIMEOUT_SECONDS,
        read_only=True,
        raise_exceptions=False,
    )
    try:
        conn.open()
        if start_tls and not conn.start_tls():
            raise LdapFailure(CERTIFICATE)
        if not conn.bind():
            raise LdapFailure(CREDENTIALS if conn.result.get("result") == 49 else ERROR)
    except LdapFailure:
        conn.unbind()
        raise
    except (ldap_exc.LDAPException, OSError) as exc:
        conn.unbind()
        raise LdapFailure(_classify(exc)) from None
    return conn


def _connect() -> Connection:
    """A bound connection to the first DC that answers. A wrong password or
    a refused certificate is the same on every DC of the domain: not tried
    again on the next one."""
    failure = LdapFailure(UNREACHABLE)
    for url in urls():
        try:
            return _connect_one(url)
        except LdapFailure as exc:
            logger.warning("directory ldap: %s: %s", url, exc.code)
            failure = exc
            if exc.code in (CREDENTIALS, CERTIFICATE):
                break
    raise failure


# Replaced by the tests with a connection to ldap3's mock server.
connect: Callable[[], Connection] = _connect


def _first(raw: dict[str, list[bytes]], name: str) -> bytes | None:
    values = raw.get(name) or []
    return values[0] if values else None


def _text(raw: dict[str, list[bytes]], name: str) -> str | None:
    value = _first(raw, name)
    if value is None:
        return None
    text = value.decode("utf-8", errors="replace").strip()
    return text or None


Scope = Literal["BASE", "LEVEL", "SUBTREE"]


def _search(
    conn: Connection, base: str, flt: str, scope: Scope, attributes: list[str]
) -> list[dict[str, Any]]:
    ok = conn.search(base, flt, search_scope=scope, attributes=attributes)
    if not ok:
        if conn.result.get("result") == 32:  # noSuchObject
            return []
        raise LdapFailure(ERROR)
    return [{"dn": e.entry_dn, "raw": e.entry_raw_attributes} for e in conn.entries]


def _naming_contexts(conn: Connection) -> tuple[str, str]:
    """The domain's naming context and the forest's configuration one: from
    the root DSE, or — a DC that does not answer it anonymously-bound —
    from the DC= components of the base."""
    try:
        rows = _search(
            conn,
            "",
            "(objectClass=*)",
            BASE,
            ["defaultNamingContext", "configurationNamingContext"],
        )
    except (LdapFailure, ldap_exc.LDAPException):
        rows = []
    if rows:
        raw = rows[0]["raw"]
        domain_nc = _text(raw, "defaultNamingContext")
        config_nc = _text(raw, "configurationNamingContext")
        if domain_nc and config_nc:
            return domain_nc, config_nc
    parts = [p.strip() for p in env.LDAP_BASE_DN.split(",")]
    dcs = [p for p in parts if p.upper().startswith("DC=")]
    if not dcs:
        raise LdapFailure(DOMAIN_UNREADABLE)
    domain_nc = ",".join(dcs)
    return domain_nc, f"CN=Configuration,{domain_nc}"


def _domain(conn: Connection) -> tuple[str, str, str, str]:
    """(SID, DNS name, NetBIOS name, configuration NC) of the domain."""
    domain_nc, config_nc = _naming_contexts(conn)
    rows = _search(conn, domain_nc, "(objectClass=*)", BASE, ["objectSid"])
    raw_sid = _first(rows[0]["raw"], "objectSid") if rows else None
    if not raw_sid:
        raise LdapFailure(DOMAIN_UNREADABLE)
    sid = str(format_sid(raw_sid))  # type: ignore[no-untyped-call]
    parts = _search(
        conn,
        f"CN=Partitions,{config_nc}",
        f"(&(objectClass=crossRef)(nCName={escape_filter_chars(domain_nc)}))",
        SUBTREE,
        ["nETBIOSName", "dnsRoot"],
    )
    netbios = _text(parts[0]["raw"], "nETBIOSName") if parts else None
    dns = _text(parts[0]["raw"], "dnsRoot") if parts else None
    if not netbios:
        raise LdapFailure(DOMAIN_UNREADABLE)
    if not dns:
        dns = ".".join(p.split("=", 1)[1] for p in domain_nc.split(","))
    return sid, dns, netbios, config_nc


def _subnets(conn: Connection, config_nc: str) -> list[dict[str, Any]]:
    """Subnet → AD site, for the verified wake relays (§4.2). A forest
    without sites, or an account not allowed to read them, gives none."""
    try:
        rows = _search(
            conn,
            f"CN=Subnets,CN=Sites,{config_nc}",
            "(objectClass=subnet)",
            LEVEL,
            ["cn", "siteObject"],
        )
    except LdapFailure:
        return []
    out = []
    for row in rows:
        subnet = _text(row["raw"], "cn")
        site_dn = _text(row["raw"], "siteObject")
        if not subnet or not site_dn:
            continue
        site = site_dn.split(",", 1)[0].partition("=")[2]
        out.append({"subnet": subnet[:64], "site": site[:255]})
    return out[:5_000]


def _computers(conn: Connection) -> list[ReadObject]:
    objects: list[ReadObject] = []
    entries = conn.extend.standard.paged_search(
        env.LDAP_BASE_DN,
        "(objectClass=computer)",
        search_scope=SUBTREE,
        attributes=_COMPUTER_ATTRIBUTES,
        paged_size=PAGE_SIZE,
        generator=True,
    )
    for entry in entries:
        if entry.get("type") != "searchResEntry":
            continue
        raw = entry.get("raw_attributes") or {}
        sam = _text(raw, "sAMAccountName")
        guid = _first(raw, "objectGUID")
        if not sam or not guid or len(guid) != 16:
            continue
        uac = _text(raw, "userAccountControl")
        try:
            disabled = bool(int(uac or "0") & _UAC_DISABLED)
        except ValueError:
            disabled = False
        objects.append(
            ReadObject(
                object_guid=str(uuid.UUID(bytes_le=guid)),
                sam_account_name=sam.upper(),
                dns_host_name=(_text(raw, "dNSHostName") or "")[:255] or None,
                distinguished_name=(entry.get("dn") or "")[:500] or None,
                location=(_text(raw, "location") or "")[:255] or None,
                disabled=disabled,
            )
        )
        if len(objects) >= MAX_OBJECTS:
            logger.warning("directory ldap: reading cut at %d objects", MAX_OBJECTS)
            break
    if conn.result.get("result") == 32:
        raise LdapFailure(BASE_NOT_FOUND)
    if conn.result.get("result") not in (0, None):
        raise LdapFailure(ERROR)
    return objects


def read() -> Reading:
    """Read the domain: its identity, its subnets, its computer objects.
    Blocking. Raises ``LdapFailure``."""
    conn = connect()
    try:
        _require_base(conn)
        sid, dns, netbios, config_nc = _domain(conn)
        return Reading(
            domain_name=dns,
            netbios_name=netbios,
            domain_sid=sid,
            objects=_computers(conn),
            subnets=_subnets(conn, config_nc),
        )
    except LdapFailure:
        raise
    except (ldap_exc.LDAPException, OSError) as exc:
        raise LdapFailure(_classify(exc)) from None
    finally:
        conn.unbind()


def _require_base(conn: Connection) -> None:
    if not _search(conn, env.LDAP_BASE_DN, "(objectClass=*)", BASE, ["objectClass"]):
        raise LdapFailure(BASE_NOT_FOUND)


@dataclass(frozen=True)
class CheckOutcome:
    ok: bool
    code: str | None = None
    domain: str | None = None
    netbios_name: str | None = None


def check_connection() -> CheckOutcome:
    """« Tester la connexion »: reach a DC, bind, find the base, name the
    domain. Blocking. Never raises."""
    try:
        conn = connect()
    except LdapFailure as exc:
        return CheckOutcome(ok=False, code=exc.code)
    try:
        _require_base(conn)
        _sid, dns, netbios, _config = _domain(conn)
        return CheckOutcome(ok=True, domain=dns, netbios_name=netbios)
    except LdapFailure as exc:
        return CheckOutcome(ok=False, code=exc.code)
    except (ldap_exc.LDAPException, OSError) as exc:
        return CheckOutcome(ok=False, code=_classify(exc))
    finally:
        conn.unbind()
