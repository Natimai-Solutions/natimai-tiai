"""Software packages: the catalogue the console deploys from.

``package:read`` lists and shows them; ``package:write`` composes them —
creating, uploading files, attaching the administrator's signature, retiring.
Deploying one is a command (``package_install``), which takes
``risky_command:execute`` like every command that changes a poste for good.

Nothing here decides whether a poste will run a package. The poste does, from
anchors its GPO set (``dev/plan-deploiement-logiciel.md`` §1); what this module
stores about signatures and publishers is for the console to show, and to
refuse what could not possibly verify.
"""

import re
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, File, Response, UploadFile
from pydantic import BaseModel, ValidationInfo, field_validator
from sqlmodel import col, select

from app.api.deps import CurrentScope, CurrentUser, SessionDep, require_permission
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.validation import invalid
from app.features.audit import crud as audit
from app.features.base import utcnow
from app.features.inventory.models import MachineSoftware
from app.features.package import authenticode, crud, manifest, signature, storage
from app.features.package.models import (
    DEFAULT_SUCCESS_CODES,
    Package,
    PackageFile,
    PackageKind,
)
from app.features.user.permissions import Action, Resource
from app.features.user.scope import machine_ids_clause

_READ = Depends(require_permission(Resource.PACKAGE, Action.READ))
_WRITE = Depends(require_permission(Resource.PACKAGE, Action.WRITE))

router = APIRouter(prefix="/packages", tags=["packages"], dependencies=[_READ])

# What winget accepts as an identifier and a version, narrowed to what the
# community repository actually uses. The agent applies the same pattern: the
# identifier is the one argument of a winget deployment, and it must never be
# able to read as an option. Applied with fullmatch: "$" after re.match also
# accepts a trailing newline (audit S25).
WINGET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,127}")
WINGET_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+\-]{0,63}")
_MAX_ARGS = 64
_MAX_ARG_LEN = 1024


def _cause(code: str, **params: Any) -> dict[str, Any]:
    """What the console words an error's detail from, in its reader's language
    (plan ``dev/plan-console-bilingue.md``): ``details.cause``. The
    ``message`` beside it is a technical English fallback, for logs and
    scripts — never what anyone should compare (DEPLOYMENT.md, « Erreurs de
    l'API »)."""
    return {"code": code, "params": params}


def _invalid(
    message: str, french: str, cause: dict[str, Any], **details: Any
) -> AppError:
    """``message`` in English for logs and scripts; ``french``, the sentence
    an older console still shows, kept as ``details.reason`` until its
    announced removal (DEPLOYMENT.md, « Erreurs de l'API ») — unless the
    error already gives a ``reason`` of its own, which stays."""
    return AppError(
        code=ErrorCode.PACKAGE_INVALID,
        status_code=422,
        message=message,
        details={"reason": french, **details, "cause": cause},
    )


# C0 and C1 controls and DEL: nothing a name, a version or an argument needs,
# and what a terminal reads as cursor moves and line erasures — able to hide
# the real command line from the administrator reviewing it before signing
# (audit S25). With them what Unicode offers for the same trick (audit T38):
# the characters that reorder what is displayed — the bidirectional controls
# U+202A–U+202E and U+2066–U+2069, the marks U+200E, U+200F and U+061C — the
# line and paragraph separators U+2028/U+2029, and the ones that show
# nothing at all: soft hyphen U+00AD, zero-width U+200B–U+200D, the format
# characters U+2060–U+206F, the BOM U+FEFF, the tag characters
# U+E0000–U+E007F. Letters written right to left stay allowed: it is the
# invisible controls that lie, not the script. Sign-TiaiPackage.ps1 refuses
# the same set (Assert-NoControl); a test keeps the two equal.
_CONTROL = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff"
    r"\U000e0000-\U000e007f]"
)


def _no_control(value: str | None) -> str | None:
    if value is not None and _CONTROL.search(value):
        raise invalid("control_character", "caractère de contrôle refusé")
    return value


def _within(value: str | None, limit: int) -> str | None:
    """A length check said in French: Pydantic's own reads « String should
    have at most 100 characters », and reached the console as is."""
    if value is not None and len(value) > limit:
        raise invalid("too_long", f"{limit} caractères au plus", max=limit)
    return value


# Bounds of the text fields, the columns' (``Package``): the console's inputs
# carry the same ``maxlength``.
_LIMITS = {
    "name": 200,
    "version": 100,
    "notes": 5000,
    "install_run": 255,
    "uninstall_run": 255,
    "detect_name": 200,
}


def _check_args(args: list[str]) -> list[str]:
    if len(args) > _MAX_ARGS:
        raise invalid(
            "too_many_arguments", f"au plus {_MAX_ARGS} arguments", max=_MAX_ARGS
        )
    for a in args:
        if len(a) > _MAX_ARG_LEN or _CONTROL.search(a):
            raise invalid(
                "argument_refused",
                "argument trop long ou contenant un caractère de contrôle",
                max=_MAX_ARG_LEN,
            )
    return args


def _check_codes(codes: list[int]) -> list[int]:
    if not codes or len(codes) > 32:
        raise invalid(
            "success_codes_count", "entre 1 et 32 codes de succès", min=1, max=32
        )
    for c in codes:
        if not -(2**31) <= c < 2**32:
            raise invalid("exit_code_out_of_range", "code de sortie hors limites")
    return codes


class PackageBody(BaseModel):
    """Create or update. On update only the supplied fields change."""

    # Bounded by ``_LIMITS``, checked in French below.
    name: str | None = None
    version: str | None = None
    notes: str | None = None
    winget_id: str | None = None
    winget_version: str | None = None
    install_run: str | None = None
    install_args: list[str] | None = None
    uninstall_run: str | None = None
    uninstall_args: list[str] | None = None
    success_codes: list[int] | None = None
    detect_name: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _trimmed(cls, v: Any) -> Any:
        # Before the length check: a name of spaces — or of U+00A0, which
        # strip() takes too — is no name, not one to store as "".
        return v.strip() if isinstance(v, str) else v

    @field_validator("name")
    @classmethod
    def _not_blank(cls, v: str | None) -> str | None:
        # Given, it says something: null or blank is no name to rename to.
        if not v:
            raise invalid("name_required", "nom requis")
        return v

    @field_validator(*_LIMITS)
    @classmethod
    def _bounded(cls, v: str | None, info: ValidationInfo) -> str | None:
        return _within(v, _LIMITS[str(info.field_name)])

    @field_validator("name", "version", "install_run", "uninstall_run", "detect_name")
    @classmethod
    def _plain(cls, v: str | None) -> str | None:
        return _no_control(v)

    # Given, the three lists are lists: ``null`` — the type's way of saying
    # "not supplied" — is refused when supplied. The manifest of a package
    # that has no such step, or of a winget package, does not read the field:
    # the JSON ``null`` was stored, and the whole catalogue answered 500 from
    # then on (``_out``).
    @field_validator("install_args", "uninstall_args")
    @classmethod
    def _args(cls, v: list[str] | None) -> list[str]:
        if v is None:
            raise invalid(
                "arguments_required",
                "liste d'arguments requise (vide pour aucun argument)",
            )
        return _check_args(v)

    @field_validator("success_codes")
    @classmethod
    def _codes(cls, v: list[int] | None) -> list[int]:
        if v is None:
            raise invalid(
                "success_codes_count", "entre 1 et 32 codes de succès", min=1, max=32
            )
        return _check_codes(v)


class PackageCreate(PackageBody):
    kind: PackageKind
    name: str


class PackageFileOut(BaseModel):
    name: str
    sha256: str
    size: int
    publisher_name: str | None


class ProblemOut(BaseModel):
    code: str
    # What fills the sentence the code names, for the console to word in its
    # reader's language; ``message`` is that sentence in French.
    params: dict[str, Any]
    message: str
    # Whether it stands in the way of an uninstallation too: the console and
    # the command route read the same flag (``manifest.Problem``).
    blocks_uninstall: bool


class PackageOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    version: str | None
    notes: str | None
    winget_id: str | None
    winget_version: str | None
    install_run: str | None
    install_args: list[str]
    uninstall_run: str | None
    uninstall_args: list[str]
    success_codes: list[int]
    detect_name: str | None
    files: list[PackageFileOut]
    # Method B: present once the administrator's signature is attached.
    signed: bool
    signer_subject: str | None
    signer_thumbprint: str | None
    signed_at: datetime | None
    signed_by: str | None
    # Method A: signer of the file ``install_run`` names, if any.
    publisher_name: str | None
    # Method A again: the files weigh more, together, than the postes
    # download for an unsigned package (``PACKAGE_METHOD_A_MAX_GB``). Decided
    # here so that the console does not carry the figure; the bound itself is
    # there for the sentence that explains it.
    method_a_too_large: bool
    method_a_max_bytes: int
    # The largest file an upload accepts (``PACKAGE_MAX_BYTES``): the console
    # checks sizes against it before sending anything.
    file_max_bytes: int
    # What stands between this package and a deployment; empty when ready.
    problems: list[ProblemOut]
    # Why no poste would run an installation of it, in French, one sentence
    # each: what the command route refuses a deployment with (409
    # ``package.not_ready``) — the problems above, or else why neither method
    # B nor method A would carry it, method A's size cap included. Empty when
    # some poste could install it; a retirement is said by ``retired_at``.
    install_blockers: list[str]
    # The same, as codes and parameters for the console to word (plan
    # ``dev/plan-console-bilingue.md``); ``install_blockers`` stays for an
    # older console and other clients.
    install_blocker_problems: list[ProblemOut]
    # Postes (within the caller's scope) whose inventory shows the program;
    # null when ``detect_name`` is empty.
    installed_count: int | None
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    retired_at: datetime | None


def _problem_out(p: manifest.Problem) -> ProblemOut:
    return ProblemOut(
        code=p.code,
        params=p.params,
        message=p.message,
        blocks_uninstall=p.blocks_uninstall,
    )


async def _out(
    session: SessionDep,
    package: Package,
    scope: Any,
    files: list[PackageFile] | None = None,
) -> PackageOut:
    files = files if files is not None else await crud.files_of(session, package.id)
    problems = (
        manifest.problems(package, files) if package.kind == PackageKind.FILES else []
    )
    blockers = manifest.step_blockers(package, files, "install")
    run_file = next((f for f in files if f.name == package.install_run), None)
    return PackageOut(
        id=package.id,
        kind=package.kind,
        name=package.name,
        version=package.version,
        notes=package.notes,
        winget_id=package.winget_id,
        winget_version=package.winget_version,
        install_run=package.install_run,
        # ``or []``: a row written before ``null`` was refused may hold a
        # JSON null, and one such row must not take the whole list down.
        install_args=list(package.install_args or []),
        uninstall_run=package.uninstall_run,
        uninstall_args=list(package.uninstall_args or []),
        success_codes=list(package.success_codes or []),
        detect_name=package.detect_name,
        files=[
            PackageFileOut(
                name=f.name,
                sha256=f.sha256,
                size=f.size,
                publisher_name=f.publisher_name,
            )
            for f in files
        ],
        signed=package.signature is not None,
        signer_subject=package.signer_subject,
        signer_thumbprint=package.signer_thumbprint,
        signed_at=package.signed_at,
        signed_by=package.signed_by,
        publisher_name=run_file.publisher_name if run_file else None,
        method_a_too_large=manifest.method_a_too_large(files),
        method_a_max_bytes=manifest.method_a_max_bytes(),
        file_max_bytes=settings.PACKAGE_MAX_BYTES,
        problems=[_problem_out(p) for p in problems],
        install_blockers=[p.message for p in blockers],
        install_blocker_problems=[_problem_out(p) for p in blockers],
        installed_count=await crud.installed_count(
            session, package, machine_ids_clause(scope, col(MachineSoftware.machine_id))
        ),
        created_by=package.created_by,
        created_at=package.created_at,
        updated_at=package.updated_at,
        retired_at=package.retired_at,
    )


async def require_package(
    session: SessionDep, package_id: uuid.UUID, *, lock: bool = False
) -> Package:
    """The package, or 404. ``lock=True`` is for the routes that change it:
    its row is locked until the transaction ends (``crud.locked``)."""
    package = (
        await crud.locked(session, package_id)
        if lock
        else await session.get(Package, package_id)
    )
    if package is None:
        raise AppError(
            code=ErrorCode.PACKAGE_NOT_FOUND,
            status_code=404,
            message="Package not found",
        )
    return package


def _apply(package: Package, fields: dict[str, Any]) -> None:
    """Write the supplied fields, normalised, and check the result is a
    coherent package of its kind."""
    for key in ("version", "notes", "detect_name", "winget_version", "uninstall_run"):
        if key in fields and isinstance(fields[key], str):
            fields[key] = fields[key].strip() or None
    if "name" in fields:
        fields["name"] = fields["name"].strip()
    for key, value in fields.items():
        setattr(package, key, value)

    if package.kind == PackageKind.WINGET:
        if not package.winget_id or not WINGET_ID.fullmatch(package.winget_id):
            raise _invalid(
                "Invalid winget identifier (e.g. Mozilla.Firefox)",
                "Identifiant winget invalide (ex. Mozilla.Firefox)",
                _cause("winget_id_invalid"),
            )
        if package.winget_version and not WINGET_VERSION.fullmatch(
            package.winget_version
        ):
            raise _invalid(
                "Invalid winget version",
                "Version winget invalide",
                _cause("winget_version_invalid"),
            )
        if package.install_run or package.uninstall_run:
            raise _invalid(
                "A winget package runs no file",
                "Un paquet winget ne lance pas de fichier",
                _cause("winget_runs_file"),
            )
        if not package.detect_name:
            package.detect_name = package.name
    else:
        if package.winget_id or package.winget_version:
            raise _invalid(
                "A files package has no winget identifier",
                "Un paquet de fichiers n'a pas d'identifiant winget",
                _cause("files_with_winget_id"),
            )
        for key in ("install_run", "uninstall_run"):
            value = getattr(package, key)
            if value is None:
                continue
            if value == manifest.MSIEXEC:
                # An MSI is not an executable: msiexec runs it, with the
                # package's .msi among the arguments ("/i {dir}\\app.msi").
                continue
            refusal = manifest.file_name_refusal(value)
            if refusal is not None:
                raise _invalid(
                    f"File to run {value!r} refused ({refusal.code})",
                    f"Fichier à lancer « {value} » refusé : {refusal.message}",
                    _cause(
                        "run_file_refused",
                        file=value,
                        refusal=_cause(refusal.code, **refusal.params),
                    ),
                    field=key,
                    name=value,
                    reason=refusal.message,
                )
        if package.uninstall_run == manifest.MSIEXEC and not package.uninstall_args:
            raise _invalid(
                "Uninstalling with msiexec: give the arguments (e.g. /x {product code} /qn)",
                "Désinstallation par msiexec : indiquer les arguments (ex. /x {code produit} /qn)",
                _cause("msiexec_uninstall_args_required"),
            )
        if package.install_run == manifest.MSIEXEC and not package.install_args:
            raise _invalid(
                "Installing with msiexec: give the arguments (e.g. /i {dir}\\app.msi /qn)",
                "Installation par msiexec : indiquer les arguments (ex. /i {dir}\\app.msi /qn)",
                _cause("msiexec_install_args_required"),
            )
        removal = manifest.msiexec_removal(package.install_run, package.install_args)
        if removal is not None:
            # Every poste refuses it (agent deploy.MsiExecRemoves), and the
            # console would read « Installation terminée » for a product
            # taken off. The argument is named: the rule reads each word of
            # an argument, and "{dir}\mon appli -x64.msi" holds one that
            # starts like the switch.
            raise _invalid(
                "The installation runs an uninstallation (msiexec /x, /uninstall "
                "or REMOVE=): put this command in the package's uninstallation",
                manifest.INSTALL_REMOVES,
                _cause("install_removes", argument=removal),
                field="install_args",
                argument=removal,
            )


@router.get("", response_model=list[PackageOut])
async def list_packages(
    session: SessionDep, scope: CurrentScope, retired: bool = False
) -> list[PackageOut]:
    """The catalogue, by name; retired packages only when asked."""
    stmt = select(Package).order_by(col(Package.name), col(Package.version))
    stmt = stmt.where(
        col(Package.retired_at).is_not(None)
        if retired
        else col(Package.retired_at).is_(None)
    )
    packages = list((await session.exec(stmt)).all())
    files = await crud.files_of_many(session, [p.id for p in packages])
    return [await _out(session, p, scope, files[p.id]) for p in packages]


@router.post("", response_model=PackageOut, status_code=201, dependencies=[_WRITE])
async def create_package(
    payload: PackageCreate,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
) -> PackageOut:
    package = Package(kind=payload.kind, name=payload.name, created_by=current.email)
    fields = payload.model_dump(exclude_unset=True, exclude={"kind"})
    fields.setdefault("success_codes", list(DEFAULT_SUCCESS_CODES))
    _apply(package, fields)
    session.add(package)
    await session.flush()
    await crud.refresh_manifest(session, package)
    audit.record(
        session,
        actor=current.email,
        action="package.create",
        resource_type="package",
        resource_id=str(package.id),
        details={"name": package.name, "kind": package.kind},
    )
    await session.commit()
    await session.refresh(package)
    return await _out(session, package, scope)


@router.get("/{package_id}", response_model=PackageOut)
async def get_package(
    package_id: uuid.UUID, session: SessionDep, scope: CurrentScope
) -> PackageOut:
    return await _out(session, await require_package(session, package_id), scope)


@router.patch("/{package_id}", response_model=PackageOut, dependencies=[_WRITE])
async def update_package(
    package_id: uuid.UUID,
    payload: PackageBody,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
) -> PackageOut:
    package = await require_package(session, package_id, lock=True)
    fields = payload.model_dump(exclude_unset=True)
    _apply(package, fields)
    package.updated_at = utcnow()
    session.add(package)
    voided = await crud.refresh_manifest(session, package)
    audit.record(
        session,
        actor=current.email,
        action="package.update",
        resource_type="package",
        resource_id=str(package.id),
        details={
            "name": package.name,
            "fields": sorted(fields),
            "signature_voided": voided,
        },
    )
    await session.commit()
    await session.refresh(package)
    return await _out(session, package, scope)


def _require_files_kind(package: Package) -> None:
    if package.kind != PackageKind.FILES:
        raise _invalid(
            "This is a winget package: it has no files",
            "Ce paquet est un paquet winget : il n'a pas de fichiers",
            _cause("winget_has_no_files"),
        )


@router.post("/{package_id}/files", response_model=PackageOut, dependencies=[_WRITE])
async def upload_files(
    package_id: uuid.UUID,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
    files: Annotated[list[UploadFile], File()],
) -> PackageOut:
    """Add files to the package, replacing any of the same name — case aside,
    as Windows reads names. Streamed to the store and hashed on the way; the
    manifest — and so the signature — follows."""
    package = await require_package(session, package_id, lock=True)
    _require_files_kind(package)
    # Each file stored is held against any sweep, in this process or another,
    # by this transaction until it commits or rolls back (audit T09).
    try:
        added = await _store_uploads(session, package, files)
    except BaseException:
        # Files stored before the one that failed belong to nothing now:
        # the transaction that would have named them is gone (audit S09).
        await session.rollback()
        await crud.sweep_store(session)
        raise
    await crud.refresh_manifest(session, package)
    audit.record(
        session,
        actor=current.email,
        action="package.upload",
        resource_type="package",
        resource_id=str(package.id),
        details={"name": package.name, "files": added},
    )
    await session.commit()
    # A file replaced under the same name goes once no open deployment
    # downloads it any more.
    await crud.sweep_store(session)
    await session.refresh(package)
    return await _out(session, package, scope)


async def _store_uploads(
    session: SessionDep,
    package: Package,
    files: list[UploadFile],
) -> list[dict[str, Any]]:
    """Stream each upload to the store and name it in the package, replacing
    a file of the same name. Flushed, not committed. Each stored file is held
    by the session's transaction against the sweep (``crud.hold_file``).

    "The same name" is read as Windows and the agent read it, case aside
    (audit T23): ``A.INI`` replaces ``a.ini`` — two rows would be one file on
    the poste, and a manifest the agent refuses whole. Two spellings of one
    name in a single request are refused: nothing says which one is meant."""
    added: list[dict[str, Any]] = []
    spelled: dict[str, str] = {}
    for upload in files:
        name = (upload.filename or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        # The name and the clause it fails, said to the administrator: « nom
        # refusé » alone left « nul.txt » and « _config.ini » unexplained.
        refusal = manifest.file_name_refusal(name)
        if refusal is None and not manifest.valid_file_name(name):
            # The two rules disagree: never.
            refusal = manifest.NameRefusal("refused", "nom refusé par les postes")
        if refusal is not None:
            raise AppError(
                code=ErrorCode.PACKAGE_FILE_NAME_INVALID,
                status_code=422,
                message=f"File name {name!r} refused ({refusal.code})",
                details={
                    "name": name,
                    "reason": refusal.message,
                    "cause": _cause(refusal.code, **refusal.params),
                },
            )
        other = spelled.setdefault(name.lower(), name)
        if other != name:
            reason = (
                f"même nom que « {other} » à la casse près (un seul fichier sous "
                "Windows) : envoyez-en un seul"
            )
            raise AppError(
                code=ErrorCode.PACKAGE_FILE_NAME_INVALID,
                status_code=422,
                message=(
                    f"File name {name!r} refused: same name as {other!r} but "
                    "for the case (one file on Windows)"
                ),
                details={
                    "name": name,
                    "same_as": other,
                    "reason": reason,
                    "cause": _cause("same_name_but_case", other=other),
                },
            )
        try:
            stored = await storage.save(
                upload,
                settings.PACKAGE_MAX_BYTES,
                lambda sha: crud.hold_file(session, sha),
            )
        except storage.TooLarge:
            raise AppError(
                code=ErrorCode.PACKAGE_FILE_TOO_LARGE,
                status_code=413,
                message="File too large",
                details={"max_bytes": settings.PACKAGE_MAX_BYTES},
            ) from None
        with stored.path.open("rb") as f:
            publisher = authenticode.signer_name(f)
        replaced = await crud.files_named(session, package.id, name)
        for existing in replaced:
            # The step that ran the old spelling runs the new one: it is the
            # same file, and the package must not lose its installer to a
            # change of case.
            for key in ("install_run", "uninstall_run"):
                if getattr(package, key) == existing.name:
                    setattr(package, key, name)
            await session.delete(existing)
        if replaced:
            await session.flush()
        session.add(
            PackageFile(
                package_id=package.id,
                name=name,
                sha256=stored.sha256,
                size=stored.size,
                publisher_name=publisher,
            )
        )
        added.append({"name": name, "sha256": stored.sha256, "size": stored.size})
    await session.flush()
    return added


@router.delete(
    "/{package_id}/files/{name}", response_model=PackageOut, dependencies=[_WRITE]
)
async def delete_file(
    package_id: uuid.UUID,
    name: str,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
) -> PackageOut:
    package = await require_package(session, package_id, lock=True)
    _require_files_kind(package)
    row = await session.get(PackageFile, (package.id, name))
    if row is None:
        raise AppError(
            code=ErrorCode.PACKAGE_FILE_NOT_FOUND,
            status_code=404,
            message="File not found in this package",
        )
    await session.delete(row)
    await session.flush()
    await crud.refresh_manifest(session, package)
    audit.record(
        session,
        actor=current.email,
        action="package.file_delete",
        resource_type="package",
        resource_id=str(package.id),
        details={"name": package.name, "file": name},
    )
    await session.commit()
    # Gone from the disk too, unless an open deployment still downloads it.
    await crud.sweep_store(session)
    await session.refresh(package)
    return await _out(session, package, scope)


@router.get("/{package_id}/manifest", dependencies=[_WRITE])
async def download_manifest(package_id: uuid.UUID, session: SessionDep) -> Response:
    """The bytes to sign, exactly as the postes will receive them."""
    package = await require_package(session, package_id)
    _require_files_kind(package)
    if package.manifest is None:
        await crud.refresh_manifest(session, package)
        await session.commit()
    return Response(
        content=package.manifest or b"",
        media_type="application/json",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{manifest_file_stem(package)}.tiai-manifest.json"'
            )
        },
    )


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.")


def manifest_file_stem(package: Package) -> str:
    """The manifest's file name before ``.tiai-manifest.json``: name and
    version, in the characters any file system takes. A name written in
    another script keeps none of them: the package id stands in for it, never
    an empty stem — a file called ``.tiai-manifest.json`` is a hidden one.
    The console names its download the same way (PackageDetailPage)."""
    name = _safe(package.name) or str(package.id)
    version = _safe(package.version or "")
    return f"{name}-{version}" if version else name


@router.put("/{package_id}/signature", response_model=PackageOut, dependencies=[_WRITE])
async def attach_signature(
    package_id: uuid.UUID,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
    document: Annotated[Any, Body()] = None,
) -> PackageOut:
    """Attach the signature ``Sign-TiaiPackage.ps1`` produced. Refused unless
    it verifies over the manifest as it stands — a signature made before the
    last change would be refused by every poste anyway, better to say so now.

    Any JSON is taken in, not only an object: what is not the document is
    refused by ``signature.verify`` in a sentence the console shows, where
    the framework's « Input should be a valid dictionary » meant nothing to
    the administrator."""
    import json

    package = await require_package(session, package_id, lock=True)
    _require_files_kind(package)
    problems = manifest.problems(package, await crud.files_of(session, package.id))
    if problems:
        raise AppError(
            code=ErrorCode.PACKAGE_NOT_READY,
            status_code=409,
            message="The package is not complete",
            details={
                "problems": [p.message for p in problems],
                "causes": [_cause(p.code, **p.params) for p in problems],
            },
        )
    try:
        verified = signature.verify(
            package.manifest or b"", json.dumps(document).encode("utf-8")
        )
    except signature.SignatureError as exc:
        raise AppError(
            code=ErrorCode.PACKAGE_SIGNATURE_INVALID,
            status_code=422,
            message=f"Signature file refused ({exc.code})",
            details={"cause": _cause(exc.code, **exc.params), "reason": str(exc)},
        ) from None
    package.signature = verified.signature
    package.signature_algorithm = verified.algorithm
    package.signer_certificate = verified.certificate
    package.signer_thumbprint = verified.thumbprint
    package.signer_subject = verified.subject
    package.signed_at = utcnow()
    package.signed_by = current.email
    session.add(package)
    audit.record(
        session,
        actor=current.email,
        action="package.sign",
        resource_type="package",
        resource_id=str(package.id),
        details={
            "name": package.name,
            "signer": verified.subject,
            "thumbprint": verified.thumbprint,
        },
    )
    await session.commit()
    await session.refresh(package)
    return await _out(session, package, scope)


@router.delete(
    "/{package_id}/signature", response_model=PackageOut, dependencies=[_WRITE]
)
async def remove_signature(
    package_id: uuid.UUID,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
) -> PackageOut:
    package = await require_package(session, package_id, lock=True)
    package.signature = None
    package.signature_algorithm = None
    package.signer_certificate = None
    package.signer_thumbprint = None
    package.signer_subject = None
    package.signed_at = None
    package.signed_by = None
    session.add(package)
    audit.record(
        session,
        actor=current.email,
        action="package.unsign",
        resource_type="package",
        resource_id=str(package.id),
        details={"name": package.name},
    )
    await session.commit()
    await session.refresh(package)
    return await _out(session, package, scope)


@router.post("/{package_id}/retire", response_model=PackageOut, dependencies=[_WRITE])
async def retire_package(
    package_id: uuid.UUID,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
) -> PackageOut:
    """No longer offered for deployment, and installed nowhere any more: the
    installations still waiting for their poste are cancelled here and now
    (audit T08) — left pending, one would go out if the package came back to
    the catalogue before that poste's next heartbeat. An installation already
    handed to a poste runs to its end: its files stay, the package is retired,
    never deleted. Uninstallations are untouched: taking the program off the
    parc is what one does with a retired package."""
    package = await require_package(session, package_id, lock=True)
    now = utcnow()
    package.retired_at = package.retired_at or now
    session.add(package)
    cancelled = await crud.cancel_pending_installs(session, package.id, now)
    audit.record(
        session,
        actor=current.email,
        action="package.retire",
        resource_type="package",
        resource_id=str(package.id),
        details={"name": package.name, "cancelled_installs": cancelled},
    )
    await session.commit()
    if cancelled:
        # A cancelled installation may have been the last one holding a file
        # replaced in the package since it was queued (audit S09).
        await crud.sweep_store(session)
    await session.refresh(package)
    return await _out(session, package, scope)


@router.post("/{package_id}/restore", response_model=PackageOut, dependencies=[_WRITE])
async def restore_package(
    package_id: uuid.UUID,
    session: SessionDep,
    current: CurrentUser,
    scope: CurrentScope,
) -> PackageOut:
    package = await require_package(session, package_id, lock=True)
    package.retired_at = None
    session.add(package)
    audit.record(
        session,
        actor=current.email,
        action="package.restore",
        resource_type="package",
        resource_id=str(package.id),
        details={"name": package.name},
    )
    await session.commit()
    await session.refresh(package)
    return await _out(session, package, scope)
