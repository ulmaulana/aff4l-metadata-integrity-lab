"""Containers: upload and inspector (F3), builder (F2), downloads (F10).

Containers are private to their owner. An upload goes straight from the
browser to storage through a signed URL (`POST /api/containers/uploads`); the
api then reads the object into memory with the PRD section 8 limits
(coverage_core.zipio.read_container) and records it or deletes it
(`POST /api/containers/uploads/{upload_id}/complete`). Uploads are deleted
after 14 days. Downloads are short-lived signed URLs. An uploaded signing key
is read in memory, handed to coverage_core once for this build and never
stored or logged.
"""

import datetime as dt
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response

from coverage_api import schemas
from coverage_api.errors import COMMON_RESPONSES, ApiError, format_mib, not_found
from coverage_api.routes.common import (
    BUILD_BODY_LIMIT,
    BUILD_FILES_LIMIT,
    CONTAINER_LIMIT,
    CONTAINER_SUFFIXES,
    JSON_BODY_LIMIT,
    PEM_LIMIT,
    base_name,
    container_download,
    discard_upload,
    display_name,
    issue_upload,
    read_upload,
)
from coverage_api.security import Context, CurrentPrincipal, DbSession
from coverage_api.views import container_out, inspection_out, verification_out
from coverage_core.builder import BuildOptions, EvidenceFile, SignatureOptions, sample_files
from coverage_core.errors import ContainerRejected
from coverage_core.inspector import inspect
from coverage_core.mutations import applicable, editable_fields
from coverage_core.pki import KeyType, SigningMaterial, load_signing_material
from coverage_core.profile import Profile
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_core.verifier import VerificationPolicy, verify
from coverage_core.zipio import read_container
from coverage_db.accounts import lock_user
from coverage_db.audit import record_event
from coverage_db.containers import (
    CONTAINER_CONTENT_TYPE,
    delete_container,
    get_container,
    list_containers,
)
from coverage_db.enums import AuditAction, ContainerOrigin, UploadPurpose
from coverage_db.models import Container
from coverage_db.operations import build_and_store, complete_upload
from coverage_db.quotas import QuotaExceeded
from coverage_db.storage import ObjectMissing, ObjectTooLarge, unit_of_work
from coverage_db.uploads import get_pending_upload

router = APIRouter(prefix="/api/containers", tags=["containers"], responses=COMMON_RESPONSES)


class SignatureChoice(StrEnum):
    NONE = "none"
    CMS = "cms"
    RAW = "raw"


def _owned(db: DbSession, principal: CurrentPrincipal, container_id: int) -> Container:
    container = get_container(db, principal.user.id, container_id)
    if container is None:
        raise not_found("Container")
    return container


@router.get("", operation_id="listContainers", response_model=schemas.ContainerPage)
def list_containers_route(
    principal: CurrentPrincipal,
    db: DbSession,
    origin: ContainerOrigin | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.ContainerPage:
    page = list_containers(db, principal.user.id, origin=origin, limit=limit, offset=offset)
    return schemas.ContainerPage(
        items=[container_out(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/uploads",
    operation_id="startContainerUpload",
    response_model=schemas.UploadTicketOut,
    status_code=201,
    max_body_size=JSON_BODY_LIMIT,
)
def start_container_upload(
    body: schemas.UploadStart, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.UploadTicketOut:
    """A signed URL to upload one container straight to storage (PRD F3).

    The file name is kept for display only; the object key is opaque.
    """
    file_name = base_name(body.file_name)
    if not file_name.lower().endswith(CONTAINER_SUFFIXES):
        raise ApiError(
            422,
            "unsupported_file_type",
            "Upload failed: the file name must end in .aff4, .aff4l or .zip.",
        )
    if body.size > CONTAINER_LIMIT:
        raise ApiError(
            413,
            "upload_too_large",
            f"Upload failed: the container is larger than {format_mib(CONTAINER_LIMIT)}.",
        )
    now = context.now()
    lock_user(db, principal.user.id)
    return issue_upload(
        db,
        context,
        owner_id=principal.user.id,
        purpose=UploadPurpose.CONTAINER,
        max_bytes=CONTAINER_LIMIT,
        content_type=CONTAINER_CONTENT_TYPE,
        display_name=display_name(file_name, "uploaded container"),
        now=now,
    )


@router.post(
    "/uploads/{upload_id}/complete",
    operation_id="completeContainerUpload",
    response_model=schemas.ContainerOut,
    status_code=201,
    max_body_size=JSON_BODY_LIMIT,
)
def complete_container_upload(
    upload_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.ContainerOut:
    """Copy the uploaded object to a fresh key, validate the copy and record it, or delete it.

    The upload's signed URL may still be valid; its row and storage reservation
    are kept until it expires, but nothing it uploads can replace the recorded
    container.
    """
    owner_id = principal.user.id
    now = context.now()
    lock_user(db, owner_id)
    pending = get_pending_upload(
        db, owner_id, upload_id, UploadPurpose.CONTAINER, now, for_update=True
    )
    if pending is None:
        raise not_found("Upload")
    try:
        with unit_of_work(db, context.store) as files:
            container = complete_upload(db, files, upload=pending, now=now, quota=context.quotas)
            record_event(
                db,
                AuditAction.UPLOAD,
                actor_id=owner_id,
                now=now,
                target_type="container",
                target_id=container.id,
                details={"size": container.size},
            )
    except ObjectMissing:
        raise ApiError(
            409,
            "upload_missing",
            "Completing the upload failed: the file has not arrived in storage yet.",
        ) from None
    except (ContainerRejected, QuotaExceeded, ObjectTooLarge) as error:
        discard_upload(db, context, owner_id, upload_id, UploadPurpose.CONTAINER, now)
        if isinstance(error, ObjectTooLarge):
            raise ApiError(
                413,
                "upload_too_large",
                f"Upload failed: the container is larger than {format_mib(CONTAINER_LIMIT)}.",
            ) from None
        raise
    return container_out(container)


def _evidence_files(uploads: list[UploadFile], now: dt.datetime) -> tuple[EvidenceFile, ...]:
    total = 0
    evidence: list[EvidenceFile] = []
    for index, upload in enumerate(uploads):
        data = read_upload(upload, BUILD_FILES_LIMIT, "evidence file")
        total += len(data)
        if total > BUILD_FILES_LIMIT:
            raise ApiError(
                413,
                "upload_too_large",
                f"Upload failed: the evidence files add up to more than "
                f"{format_mib(BUILD_FILES_LIMIT)}.",
            )
        name = base_name(upload.filename)[:255] or f"file-{index + 1}"
        evidence.append(
            EvidenceFile(name=name, data=data, original_path=f"/uploads/{name}", last_written=now)
        )
    return tuple(evidence)


def _signing_material(
    chain_pem: UploadFile | None, key_pem: UploadFile | None, key_password: str | None
) -> SigningMaterial | None:
    if chain_pem is None and key_pem is None:
        return None
    if chain_pem is None or key_pem is None:
        raise ApiError(
            422,
            "signing_material_incomplete",
            "Loading the signing material failed: upload both the PEM chain and the PEM key.",
        )
    chain = read_upload(chain_pem, PEM_LIMIT, "certificate chain")
    key = read_upload(key_pem, PEM_LIMIT, "private key")
    password = key_password.encode("utf-8") if key_password else None
    return load_signing_material(chain, key, password)


@router.post(
    "/build",
    operation_id="buildContainer",
    response_model=schemas.ContainerOut,
    status_code=201,
    max_body_size=BUILD_BODY_LIMIT,
)
def build_container_route(
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
    files: Annotated[
        list[UploadFile] | None,
        File(
            description="Evidence files, 3 MB in all; the bundled samples are used when none "
            "are given"
        ),
    ] = None,
    secondary: Annotated[bool, Form()] = True,
    hash_algorithms: Annotated[list[HashAlgorithm] | None, Form()] = None,
    signature: Annotated[SignatureChoice, Form()] = SignatureChoice.CMS,
    key_type: Annotated[KeyType, Form()] = KeyType.RSA_2048,
    chain_pem: Annotated[UploadFile | None, File(description="PEM chain, leaf first")] = None,
    key_pem: Annotated[UploadFile | None, File(description="PEM private key, used once")] = None,
    key_password: Annotated[str | None, Form(max_length=1024)] = None,
    name: Annotated[str | None, Form(max_length=120)] = None,
) -> schemas.ContainerOut:
    """Build a reference container (F2) from the samples or uploaded files."""
    now = context.now()
    evidence = _evidence_files(files, now) if files else sample_files()
    material = _signing_material(chain_pem, key_pem, key_password)
    if signature is SignatureChoice.NONE and material is not None:
        raise ApiError(
            422,
            "signing_material_unused",
            "Building failed: signing material was uploaded but no signature form was chosen.",
        )
    signature_options = (
        None
        if signature is SignatureChoice.NONE
        else SignatureOptions(SignatureForm(signature.value), material=material, key_type=key_type)
    )
    algorithms = tuple(dict.fromkeys(hash_algorithms or list(HashAlgorithm)))
    options = BuildOptions(
        files=evidence,
        secondary=secondary,
        hash_algorithms=algorithms,
        signature=signature_options,
        created=now,
    )
    lock_user(db, principal.user.id)
    with unit_of_work(db, context.store) as stored:
        container = build_and_store(
            db,
            stored,
            owner_id=principal.user.id,
            options=options,
            display_name=display_name(name, "reference container"),
            now=now,
            quota=context.quotas,
        )
        record_event(
            db,
            AuditAction.BUILD,
            actor_id=principal.user.id,
            now=now,
            target_type="container",
            target_id=container.id,
            details={
                "size": container.size,
                "signature": signature.value,
                "uploaded_signing_material": material is not None,
                "evidence_files": len(evidence),
            },
        )
    del material, options, signature_options  # drop the only references to the key
    return container_out(container)


@router.get("/{container_id}", operation_id="getContainer", response_model=schemas.ContainerOut)
def get_container_route(
    container_id: int, principal: CurrentPrincipal, db: DbSession
) -> schemas.ContainerOut:
    return container_out(_owned(db, principal, container_id))


@router.get(
    "/{container_id}/inspection",
    operation_id="inspectContainer",
    response_model=schemas.InspectorOut,
)
def inspect_container(
    container_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.InspectorOut:
    """Members, every reference-verifier check and the Turtle sources (F3, F4)."""
    container = _owned(db, principal, container_id)
    data = context.store.get(container.storage_path, max_bytes=CONTAINER_LIMIT)
    parsed = read_container(data)
    inspection = inspect(data, parsed)
    report = verify(parsed, VerificationPolicy())
    sources = []
    for member in inspection.members:
        if not member.turtle:
            continue
        text = (parsed.data(member.name) or b"").decode("utf-8", errors="replace")
        sources.append(
            schemas.TurtleSourceOut(
                member=member.name,
                role=member.role,
                text=text,
                line_count=len(text.splitlines()),
            )
        )
    return schemas.InspectorOut(
        notice=schemas.REAL_EVIDENCE_NOTICE,
        container=container_out(container),
        inspection=inspection_out(inspection),
        verification=verification_out(report),
        sources=sources,
    )


@router.get(
    "/{container_id}/fields", operation_id="listEditableFields", response_model=schemas.FieldsOut
)
def list_editable_fields(
    container_id: int,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
    member: Annotated[str, Query(min_length=1, max_length=512)],
) -> schemas.FieldsOut:
    """The literals of a Turtle member that a value-editing mutation can target (F5)."""
    container = _owned(db, principal, container_id)
    parsed = read_container(context.store.get(container.storage_path, max_bytes=CONTAINER_LIMIT))
    fields = editable_fields(parsed, member)
    return schemas.FieldsOut(
        member=member,
        fields=[
            schemas.FieldOut(
                index=item.index,
                line=item.line,
                column=item.column,
                subject=item.subject,
                predicate=item.predicate,
                value=item.value,
                datatype=item.datatype,
                language=item.language,
                kind=item.kind.value,
            )
            for item in fields
        ],
    )


@router.get(
    "/{container_id}/applicability",
    operation_id="getMutationApplicability",
    response_model=schemas.ApplicabilityOut,
)
def get_mutation_applicability(
    container_id: int,
    principal: CurrentPrincipal,
    db: DbSession,
    context: Context,
    hash_algorithm: HashAlgorithm = HashAlgorithm.SHA256,
    signature_form: SignatureForm = SignatureForm.CMS,
) -> schemas.ApplicabilityOut:
    """For each mutation, whether it applies to this container, else why not."""
    container = _owned(db, principal, container_id)
    reasons = applicable(
        context.store.get(container.storage_path, max_bytes=CONTAINER_LIMIT),
        Profile(hash_algorithm, signature_form),
    )
    return schemas.ApplicabilityOut(
        profile=schemas.ProfileOut(hash_algorithm=hash_algorithm, signature_form=signature_form),
        items=[
            schemas.ApplicabilityItemOut(
                mutation=mutation, applicable=reason is None, reason=reason
            )
            for mutation, reason in reasons.items()
        ],
    )


@router.get(
    "/{container_id}/download",
    operation_id="downloadContainer",
    response_model=schemas.DownloadOut,
)
def download_container(
    container_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> schemas.DownloadOut:
    """A short-lived URL to download the container."""
    return container_download(context.store, _owned(db, principal, container_id))


@router.delete(
    "/{container_id}", operation_id="deleteContainer", status_code=204, response_class=Response
)
def delete_container_route(
    container_id: int, principal: CurrentPrincipal, db: DbSession, context: Context
) -> Response:
    """Delete a container with the mutations made from it, their runs and files."""
    now = context.now()
    with unit_of_work(db, context.store) as files:
        if not delete_container(db, files, principal.user.id, container_id):
            raise not_found("Container")
        record_event(
            db,
            AuditAction.CONTAINER_DELETE,
            actor_id=principal.user.id,
            now=now,
            target_type="container",
            target_id=container_id,
        )
    return Response(status_code=204)
