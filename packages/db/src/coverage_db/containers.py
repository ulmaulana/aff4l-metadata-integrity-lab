"""Containers, mutations and manual-run attachments, always scoped to their owner.

Uploaded containers expire 14 days after upload; containers mutated from an
upload inherit its expiry. Built containers do not expire. Identical mutated
containers of one owner are stored once and shared by their mutations.
"""

import datetime as dt
from collections.abc import Iterable
from typing import Any

from sqlalchemy import ColumnElement, delete, func, or_
from sqlmodel import Session, col, select

from coverage_db.enums import ContainerOrigin, HashAlgorithm, MutationId, SignatureForm
from coverage_db.models import Container, Mutation, Run, RunAttachment
from coverage_db.paging import Page, clamp
from coverage_db.storage import FileKind, Files, owner_of

UPLOAD_RETENTION = dt.timedelta(days=14)
CONTAINER_CONTENT_TYPE = "application/zip"


def add_container(
    session: Session,
    files: Files,
    *,
    owner_id: int,
    data: bytes,
    digest: str,
    origin: ContainerOrigin,
    display_name: str,
    now: dt.datetime,
    build_summary: dict[str, Any] | None = None,
    signature_form: SignatureForm | None = None,
    expires_at: dt.datetime | None = None,
    stored_key: str | None = None,
) -> Container:
    """Store a container object and its row.

    `stored_key` names an object that is already in the store (a completed
    upload); otherwise the data is written under a new key. A mutated container
    identical to one the owner already has (same digest and same expiry) reuses
    that row and object instead of storing a second copy.
    """
    if origin is ContainerOrigin.MUTATED:
        existing = find_mutated_container(session, owner_id, digest, expires_at)
        if existing is not None:
            return existing
    if stored_key is not None:
        if owner_of(stored_key) != owner_id:
            raise PermissionError("the object belongs to another account")
        path = stored_key
    else:
        path = files.write(owner_id, data, FileKind.CONTAINER, CONTAINER_CONTENT_TYPE)
    container = Container(
        owner_id=owner_id,
        digest=digest,
        storage_path=path,
        size=len(data),
        origin=origin,
        display_name=display_name[:255],
        build_summary=build_summary,
        signature_form=signature_form,
        created_at=now,
        expires_at=expires_at,
    )
    session.add(container)
    session.flush()
    return container


def find_mutated_container(
    session: Session, owner_id: int, digest: str, expires_at: dt.datetime | None
) -> Container | None:
    expiry = (
        col(Container.expires_at).is_(None)
        if expires_at is None
        else col(Container.expires_at) == expires_at
    )
    return session.exec(
        select(Container)
        .where(
            Container.owner_id == owner_id,
            Container.digest == digest,
            Container.origin == ContainerOrigin.MUTATED,
            expiry,
        )
        .order_by(col(Container.id))
    ).first()


def get_container(
    session: Session, owner_id: int, container_id: int, *, for_update: bool = False
) -> Container | None:
    statement = select(Container).where(
        Container.owner_id == owner_id, Container.id == container_id
    )
    if for_update:
        statement = statement.with_for_update()
    return session.exec(statement).first()


def get_container_in(
    session: Session, container_id: int, allowed: Iterable[int]
) -> Container | None:
    """A container by id, only if it is one of the allowed ids (shared and demo access)."""
    allowed_ids = sorted(set(allowed))
    if container_id not in allowed_ids:
        return None
    return session.exec(
        select(Container).where(Container.id == container_id, col(Container.id).in_(allowed_ids))
    ).first()


def list_containers(
    session: Session,
    owner_id: int,
    *,
    origin: ContainerOrigin | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> Page[Container]:
    limit, offset = clamp(limit, offset)
    conditions: list[ColumnElement[bool]] = [col(Container.owner_id) == owner_id]
    if origin is not None:
        conditions.append(col(Container.origin) == origin)
    total = session.exec(select(func.count()).select_from(Container).where(*conditions)).one()
    items = session.exec(
        select(Container)
        .where(*conditions)
        .order_by(col(Container.created_at).desc(), col(Container.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return Page(list(items), int(total), limit, offset)


def attachment_paths_for_runs(session: Session, run_condition: ColumnElement[bool]) -> list[str]:
    """Files of the attachments whose runs match the condition (removed by cascade)."""
    return list(
        session.exec(
            select(RunAttachment.storage_path)
            .join(Run, col(Run.id) == col(RunAttachment.run_id))
            .where(run_condition)
        ).all()
    )


def delete_container(session: Session, files: Files, owner_id: int, container_id: int) -> bool:
    """Delete a container, the mutations made from or into it, their runs and files.

    Mutated containers derived from this container are deleted with it unless a
    mutation of another source also uses them.
    """
    container = get_container(session, owner_id, container_id, for_update=True)
    if container is None:
        return False
    derived = set(
        session.exec(
            select(Mutation.mutated_container_id).where(
                Mutation.owner_id == owner_id,
                Mutation.source_container_id == container_id,
                Mutation.mutated_container_id != container_id,
            )
        ).all()
    )
    shared = set(
        session.exec(
            select(Mutation.mutated_container_id).where(
                Mutation.owner_id == owner_id,
                col(Mutation.mutated_container_id).in_(sorted(derived)),
                Mutation.source_container_id != container_id,
            )
        ).all()
    )
    doomed = sorted((derived - shared) | {container_id})
    mutation_ids = select(Mutation.id).where(
        Mutation.owner_id == owner_id,
        or_(
            col(Mutation.source_container_id).in_(doomed),
            col(Mutation.mutated_container_id).in_(doomed),
        ),
    )
    paths = list(
        session.exec(
            select(Container.storage_path).where(
                Container.owner_id == owner_id, col(Container.id).in_(doomed)
            )
        ).all()
    )
    paths += attachment_paths_for_runs(session, col(Run.mutation_id).in_(mutation_ids))
    session.exec(
        delete(Container).where(col(Container.owner_id) == owner_id, col(Container.id).in_(doomed))
    )
    session.flush()
    files.remove_after_commit(paths)
    return True


def add_mutation(
    session: Session,
    *,
    owner_id: int,
    source: Container,
    mutated: Container,
    catalog_id: MutationId,
    hash_algorithm: HashAlgorithm,
    signature_form: SignatureForm,
    recipe: dict[str, Any],
    recipe_digest: str,
    changed_members: list[str],
    now: dt.datetime,
) -> Mutation:
    if source.owner_id != owner_id or mutated.owner_id != owner_id:
        raise PermissionError("a mutation must use containers of its owner")
    mutation = Mutation(
        owner_id=owner_id,
        source_container_id=source.id,
        mutated_container_id=mutated.id,
        catalog_id=catalog_id,
        hash_algorithm=hash_algorithm,
        signature_form=signature_form,
        recipe=recipe,
        recipe_digest=recipe_digest,
        changed_members=changed_members,
        created_at=now,
    )
    session.add(mutation)
    session.flush()
    return mutation


def get_mutation(session: Session, owner_id: int, mutation_id: int) -> Mutation | None:
    return session.exec(
        select(Mutation).where(Mutation.owner_id == owner_id, Mutation.id == mutation_id)
    ).first()


def list_mutations(
    session: Session,
    owner_id: int,
    *,
    source_container_id: int | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> Page[Mutation]:
    limit, offset = clamp(limit, offset)
    conditions: list[ColumnElement[bool]] = [col(Mutation.owner_id) == owner_id]
    if source_container_id is not None:
        conditions.append(col(Mutation.source_container_id) == source_container_id)
    total = session.exec(select(func.count()).select_from(Mutation).where(*conditions)).one()
    items = session.exec(
        select(Mutation)
        .where(*conditions)
        .order_by(col(Mutation.created_at).desc(), col(Mutation.id).desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return Page(list(items), int(total), limit, offset)


def mutation_containers(session: Session, mutation: Mutation) -> tuple[Container, Container]:
    """The source and mutated containers of a mutation (same owner by construction)."""
    rows = {
        container.id: container
        for container in session.exec(
            select(Container).where(
                Container.owner_id == mutation.owner_id,
                col(Container.id).in_(
                    [mutation.source_container_id, mutation.mutated_container_id]
                ),
            )
        ).all()
    }
    return rows[mutation.source_container_id], rows[mutation.mutated_container_id]


def add_attachment(
    session: Session,
    files: Files,
    *,
    owner_id: int,
    run_id: int,
    data: bytes,
    sha256: str,
    content_type: str,
    now: dt.datetime,
    stored_key: str | None = None,
) -> RunAttachment:
    """Record a manual run's screenshot or log; `stored_key` names an uploaded object."""
    if stored_key is not None:
        if owner_of(stored_key) != owner_id:
            raise PermissionError("the object belongs to another account")
        path = stored_key
    else:
        path = files.write(owner_id, data, FileKind.ATTACHMENT, content_type)
    attachment = RunAttachment(
        owner_id=owner_id,
        run_id=run_id,
        storage_path=path,
        sha256=sha256,
        size=len(data),
        content_type=content_type,
        created_at=now,
    )
    session.add(attachment)
    session.flush()
    return attachment


def get_attachment(session: Session, run_id: int) -> RunAttachment | None:
    """The attachment of a run the caller has already been authorized to read."""
    return session.exec(select(RunAttachment).where(RunAttachment.run_id == run_id)).first()
