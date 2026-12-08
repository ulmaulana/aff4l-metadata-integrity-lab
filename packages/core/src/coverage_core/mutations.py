"""Mutation lab (PRD F5): one controlled change to one element of a container.

A mutation is prepared into a recipe, then applied. Preparing validates the
parameters against the source container and generates any material the change
needs (a replacement signature or certificate chain); applying is a pure
function of the recipe and the source bytes, so the same recipe on the same
source always yields byte-identical output (PRD F10).
"""

import contextlib
import datetime as dt
import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

from cryptography.hazmat.primitives.asymmetric import ec

from coverage_core.capability import Protection
from coverage_core.digests import compute, container_digest, flip_last_bit, is_hex_digest
from coverage_core.errors import MutationError, MutationNotApplicable, TurtleSyntaxError
from coverage_core.limits import DEFAULT_LIMITS, ContainerLimits
from coverage_core.pki import (
    KeyType,
    certificates_pem,
    detect_form,
    end_entity,
    generate_test_chain,
    load_certificates,
    sign,
)
from coverage_core.profile import Profile
from coverage_core.rdf import (
    imports,
    member_for_resource,
    parse_graph,
    primary_subject,
    resource_for_member,
    volume_arn,
    zip_segments,
)
from coverage_core.spec import (
    AFF4_HASH,
    CERTIFICATE_FILE,
    HASH_FILE,
    NAMED_CERTIFICATE,
    NAMED_SIGNATURE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    XSD,
    HashAlgorithm,
)
from coverage_core.turtle import (
    LiteralField,
    LiteralKind,
    decode,
    encode_literal,
    parse,
    remove_object,
    replace_literal,
)
from coverage_core.zipio import Container, read_container, write_container

RECIPE_VERSION = 1
DEFAULT_SUFFIX = " (mutated)"


class MutationId(StrEnum):
    M1 = "M1"
    M2 = "M2"
    M3 = "M3"
    M4 = "M4"
    M5 = "M5"
    M6 = "M6"
    M7 = "M7"
    M8 = "M8"
    M9 = "M9"
    M10 = "M10"
    M11 = "M11"
    M12 = "M12"

    @property
    def number(self) -> int:
        return int(self.value[1:])


@dataclass(frozen=True, slots=True)
class MutationSpec:
    id: MutationId
    title: str
    elements: tuple[str, ...]
    edits_value: bool
    covering: Callable[[Profile], tuple[Protection, ...]] = field(repr=False)

    def to_dict(self, profile: Profile | None = None) -> dict[str, object]:
        data: dict[str, object] = {
            "id": self.id.value,
            "title": self.title,
            "elements": list(self.elements),
            "edits_value": self.edits_value,
            "baseline": self.id is MutationId.M12,
        }
        if profile is not None:
            data["covering"] = [p.value for p in self.covering(profile)]
        return data


def _primary_and_signature(profile: Profile) -> tuple[Protection, ...]:
    return (
        Protection.primary_hash(profile.hash_algorithm),
        Protection.signature(profile.signature_form),
    )


def _signature(profile: Profile) -> tuple[Protection, ...]:
    return (Protection.signature(profile.signature_form),)


def _primary(profile: Profile) -> tuple[Protection, ...]:
    return (Protection.primary_hash(profile.hash_algorithm),)


CATALOG: Mapping[MutationId, MutationSpec] = {
    spec.id: spec
    for spec in (
        MutationSpec(
            MutationId.M1,
            "Edit a value in primary metadata",
            ("information.turtle",),
            True,
            _primary_and_signature,
        ),
        MutationSpec(
            MutationId.M2,
            "Edit primary metadata and recompute the hash file",
            ("information.turtle", "information.turtle.hashes"),
            True,
            _signature,
        ),
        MutationSpec(
            MutationId.M3,
            "Edit a value in secondary metadata",
            ("information.turtle.2",),
            True,
            lambda p: (Protection.secondary_hash(p.hash_algorithm),),
        ),
        MutationSpec(
            MutationId.M4,
            "Edit secondary metadata and update its recorded digest",
            ("information.turtle.2", "information.turtle"),
            True,
            _primary_and_signature,
        ),
        MutationSpec(
            MutationId.M5,
            "Edit a digest in the hash file",
            ("information.turtle.hashes",),
            True,
            _primary,
        ),
        MutationSpec(
            MutationId.M6,
            "Remove the hash file",
            ("information.turtle.hashes",),
            False,
            _primary,
        ),
        MutationSpec(
            MutationId.M7,
            "Remove the signature file",
            ("information.turtle.sig",),
            False,
            _signature,
        ),
        MutationSpec(
            MutationId.M8,
            "Replace the signature with one from another key",
            ("information.turtle.sig",),
            False,
            _signature,
        ),
        MutationSpec(
            MutationId.M9,
            "Replace the certificate chain",
            ("information.turtle.cer",),
            False,
            _signature,
        ),
        MutationSpec(
            MutationId.M10,
            "Downgrade: remove SHA-512, keep SHA-256",
            ("information.turtle.hashes",),
            False,
            lambda p: (Protection.PRIMARY_HASH_SHA512,),
        ),
        MutationSpec(
            MutationId.M11,
            "Edit an evidence file (control)",
            ("evidence member",),
            True,
            lambda p: (Protection.STREAM_HASH,),
        ),
        MutationSpec(
            MutationId.M12,
            "No change (baseline)",
            (),
            False,
            lambda p: (),
        ),
    )
}


def _canonical(data: object) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class Recipe:
    """Everything needed to replay a mutation on its source."""

    mutation: MutationId
    source_digest: str
    params: Mapping[str, Any]
    version: int = RECIPE_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "mutation": self.mutation.value,
            "source_digest": self.source_digest,
            "params": dict(self.params),
        }

    def to_json(self) -> str:
        return _canonical(self.to_dict())

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        version = int(data.get("version", RECIPE_VERSION))
        if version != RECIPE_VERSION:
            raise MutationError(f"unsupported recipe version {version}")
        params = data.get("params", {})
        if not isinstance(params, Mapping):
            raise MutationError("recipe params must be an object")
        return cls(
            mutation=MutationId(str(data["mutation"])),
            source_digest=str(data["source_digest"]),
            params=dict(params),
            version=version,
        )

    @classmethod
    def from_json(cls, text: str) -> Self:
        try:
            return cls.from_dict(json.loads(text))
        except (json.JSONDecodeError, KeyError, ValueError) as error:
            if isinstance(error, MutationError):
                raise
            raise MutationError(f"invalid recipe: {error}") from error


@dataclass(frozen=True, slots=True)
class MutationResult:
    recipe: Recipe
    data: bytes
    container: Container
    digest: str
    changed_members: tuple[str, ...]


# --- reading the source -------------------------------------------------------------------


@dataclass(slots=True)
class _Source:
    container: Container
    volume: str | None
    secondary_members: list[str]
    evidence_members: list[str]


def _analyze(container: Container) -> _Source:
    primary_data = container.data(PRIMARY_METADATA)
    graph = None
    if primary_data is not None:
        try:
            graph = parse_graph(primary_data)
        except TurtleSyntaxError:
            graph = None
    volume = volume_arn(container, graph)
    secondary: list[str] = []
    merged = graph
    if graph is not None:
        for resource in imports(graph):
            member = member_for_resource(volume, resource)
            if member is not None and member in container:
                secondary.append(member)
                data = container.data(member)
                if data is not None and merged is not None:
                    with contextlib.suppress(TurtleSyntaxError):
                        merged = merged + parse_graph(data)
    evidence = (
        [arn for arn in zip_segments(merged) if arn in container] if merged is not None else []
    )
    order = {name: i for i, name in enumerate(container.names)}
    evidence.sort(key=lambda name: order[name])
    return _Source(container, volume, secondary, evidence)


def editable_fields(container: Container, member: str) -> list[LiteralField]:
    """Literals of a Turtle member that a value-editing mutation can target."""
    data = container.data(member)
    if data is None:
        raise MutationNotApplicable(f"{member} is not in the container")
    return parse(decode(data)).fields()


def _is_plain_string(literal: LiteralField) -> bool:
    return (
        literal.kind is LiteralKind.STRING
        and literal.datatype in (None, XSD + "string")
        and literal.predicate != AFF4_HASH
    )


def _resolve_field(container: Container, member: str, field_index: int | None) -> LiteralField:
    fields = editable_fields(container, member)
    if field_index is None:
        for literal in fields:
            if _is_plain_string(literal):
                return literal
        raise MutationNotApplicable(f"{member} has no plain string literal to edit")
    if not 0 <= field_index < len(fields):
        raise MutationError(f"{member} has no field {field_index}")
    return fields[field_index]


def _value_edit_params(
    container: Container, member: str, field_index: int | None, new_value: str | None
) -> dict[str, Any]:
    literal = _resolve_field(container, member, field_index)
    value = new_value if new_value is not None else literal.value + DEFAULT_SUFFIX
    if value == literal.value:
        raise MutationError("the new value equals the current value")
    _encode_check(literal, value)
    return {
        "member": member,
        "field_index": literal.index,
        "subject": literal.subject,
        "predicate": literal.predicate,
        "expected_value": literal.value,
        "new_value": value,
    }


def _encode_check(literal: LiteralField, value: str) -> None:
    try:
        encode_literal(literal, value).encode("utf-8")
    except UnicodeEncodeError as error:
        raise MutationError("the new value is not valid Unicode text") from error
    except ValueError as error:
        raise MutationError(str(error)) from error


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise MutationNotApplicable(message)


def _need[T](value: T | None, message: str) -> T:
    if value is None:
        raise MutationNotApplicable(message)
    return value


def _hash_fields(text: str, subject: str | None, *, suffix: str) -> list[LiteralField]:
    fields = parse(text).fields()
    datatypes = {a.datatype for a in HashAlgorithm}
    return [
        f
        for f in fields
        if f.predicate == AFF4_HASH
        and f.datatype in datatypes
        and (f.subject == subject if subject is not None else (f.subject or "").endswith(suffix))
    ]


def _algorithm_of(literal: LiteralField) -> HashAlgorithm:
    return next(a for a in HashAlgorithm if a.datatype == literal.datatype)


def _default_signature_member(container: Container) -> str:
    if SIGNATURE_FILE in container:
        return SIGNATURE_FILE
    for name in container.names:
        if NAMED_SIGNATURE.match(name):
            return name
    raise MutationNotApplicable("the container is not signed")


def _chain_member_for(signature_member: str) -> str:
    if signature_member == SIGNATURE_FILE:
        return CERTIFICATE_FILE
    match = NAMED_SIGNATURE.match(signature_member)
    if match is None:
        raise MutationError(f"{signature_member} is not a signature member name")
    return f"information.turtle.{match.group('part')}.cer"


def _key_type_of(container: Container, chain_member: str) -> KeyType:
    data = container.data(chain_member)
    if data is not None:
        try:
            leaf = end_entity(load_certificates(data))
        except ValueError:
            leaf = None
        if leaf is not None and isinstance(leaf.public_key(), ec.EllipticCurvePublicKey):
            return KeyType.ECDSA_P256
    return KeyType.RSA_2048


# --- preparing ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MutationRequest:
    """User choices for a mutation. Unset values take documented defaults."""

    mutation: MutationId
    profile: Profile
    member: str | None = None
    field_index: int | None = None
    new_value: str | None = None
    algorithm: HashAlgorithm | None = None
    offset: int | None = None
    xor_mask: int | None = None


def prepare(
    request: MutationRequest,
    source_bytes: bytes,
    *,
    limits: ContainerLimits = DEFAULT_LIMITS,
    now: dt.datetime | None = None,
) -> Recipe:
    """Validate a mutation request against the source and turn it into a recipe."""
    container = read_container(source_bytes, limits)
    source = _analyze(container)
    params = _PREPARERS[request.mutation](request, source, now or dt.datetime.now(dt.UTC))
    return Recipe(request.mutation, container_digest(source_bytes), params)


def _prepare_m1(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    _require(PRIMARY_METADATA in source.container, "the container has no information.turtle")
    return _value_edit_params(
        source.container, PRIMARY_METADATA, request.field_index, request.new_value
    )


def _prepare_m2(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    # Only the signature covers M2, so it is meaningful on signed containers only.
    _default_signature_member(source.container)
    params = _prepare_m1(request, source, now)
    hashes = _need(source.container.data(HASH_FILE), "the container has no hash file to recompute")
    subject = primary_subject(source.volume) if source.volume else None
    _require(
        bool(_hash_fields(decode(hashes), subject, suffix="/" + PRIMARY_METADATA)),
        "the hash file records no SHA-256 or SHA-512 digest to recompute",
    )
    return params


def _secondary_member(request: MutationRequest, source: _Source) -> str:
    _require(bool(source.secondary_members), "the container has no secondary metadata store")
    member = request.member or source.secondary_members[0]
    _require(member in source.secondary_members, f"{member} is not an imported secondary store")
    return member


def _prepare_m3(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    member = _secondary_member(request, source)
    return _value_edit_params(source.container, member, request.field_index, request.new_value)


def _prepare_m4(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    member = _secondary_member(request, source)
    volume = _need(source.volume, "the volume ARN is unknown")
    primary = _need(
        source.container.data(PRIMARY_METADATA), "the container has no information.turtle"
    )
    recorded = _hash_fields(
        decode(primary), resource_for_member(volume, member), suffix="/" + member
    )
    _require(bool(recorded), f"the primary store records no digest of {member}")
    return _value_edit_params(source.container, member, request.field_index, request.new_value)


def _prepare_m5(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    hashes = _need(source.container.data(HASH_FILE), "the container has no hash file")
    algorithm = request.algorithm or request.profile.hash_algorithm
    if algorithm is not request.profile.hash_algorithm:
        # The run is classified under the profile algorithm, so it must be the one edited.
        raise MutationError(
            f"M5 under the {request.profile.hash_algorithm.label} profile edits the "
            f"{request.profile.hash_algorithm.label} digest, not {algorithm.label}"
        )
    subject = primary_subject(source.volume) if source.volume else None
    candidates = [
        f
        for f in _hash_fields(decode(hashes), subject, suffix="/" + PRIMARY_METADATA)
        if _algorithm_of(f) is algorithm
    ]
    _require(bool(candidates), f"the hash file records no {algorithm.label} digest")
    literal = candidates[0]
    new_value = request.new_value if request.new_value is not None else flip_last_bit(literal.value)
    if not is_hex_digest(new_value, algorithm):
        raise MutationError(
            f"the new value must be {algorithm.hex_length} lowercase hex characters"
        )
    if new_value == literal.value:
        raise MutationError("the new value equals the recorded digest")
    return {
        "member": HASH_FILE,
        "field_index": literal.index,
        "algorithm": algorithm.value,
        "expected_value": literal.value,
        "new_value": new_value,
    }


def _prepare_m6(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    _require(HASH_FILE in source.container, "the container has no hash file")
    return {"member": HASH_FILE}


def _is_signature_member(name: str) -> bool:
    return name == SIGNATURE_FILE or NAMED_SIGNATURE.match(name) is not None


def _is_chain_member(name: str) -> bool:
    return name == CERTIFICATE_FILE or NAMED_CERTIFICATE.match(name) is not None


def _signature_member(request: MutationRequest, source: _Source) -> str:
    member = request.member or _default_signature_member(source.container)
    if not _is_signature_member(member):
        raise MutationError(f"{member} is not a signature member")
    _require(member in source.container, f"{member} is not in the container")
    return member


def _prepare_m7(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    return {"member": _signature_member(request, source)}


def _prepare_m8(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    member = _signature_member(request, source)
    signature = _need(source.container.data(member), f"{member} is not in the container")
    primary = _need(
        source.container.data(PRIMARY_METADATA), "the container has no information.turtle"
    )
    form = detect_form(signature) or request.profile.signature_form
    key_type = _key_type_of(source.container, _chain_member_for(member))
    other = generate_test_chain(
        key_type, "AFF4-L Coverage Lab other key", now - dt.timedelta(days=1)
    )
    return {
        "member": member,
        "signature_form": form.value,
        "key_type": key_type.value,
        "signature_pem": sign(form, primary, other).decode("ascii"),
        "other_chain_pem": other.chain_pem().decode("ascii"),
    }


def _prepare_m9(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    signature_member = _default_signature_member(source.container)
    member = request.member or _chain_member_for(signature_member)
    if not _is_chain_member(member):
        raise MutationError(f"{member} is not a certificate chain member")
    _require(member in source.container, f"{member} is not in the container")
    key_type = _key_type_of(source.container, member)
    replacement = generate_test_chain(
        key_type, "AFF4-L Coverage Lab replacement chain", now - dt.timedelta(days=1)
    )
    return {
        "member": member,
        "key_type": key_type.value,
        "chain_pem": certificates_pem(replacement.chain).decode("ascii"),
    }


def _prepare_m10(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    hashes = _need(source.container.data(HASH_FILE), "the container has no hash file")
    subject = primary_subject(source.volume) if source.volume else None
    fields = _hash_fields(decode(hashes), subject, suffix="/" + PRIMARY_METADATA)
    algorithms = {_algorithm_of(f) for f in fields}
    _require(HashAlgorithm.SHA512 in algorithms, "the hash file records no SHA-512 digest")
    _require(HashAlgorithm.SHA256 in algorithms, "the hash file records no SHA-256 digest to keep")
    return {"member": HASH_FILE, "remove_algorithm": HashAlgorithm.SHA512.value}


def _prepare_m11(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    _require(bool(source.evidence_members), "the container has no evidence member")
    member = request.member or source.evidence_members[0]
    _require(member in source.evidence_members, f"{member} is not an evidence member")
    data = _need(source.container.data(member), f"{member} is not in the container")
    _require(len(data) > 0, f"{member} is empty")
    offset = request.offset if request.offset is not None else 0
    mask = request.xor_mask if request.xor_mask is not None else 0x01
    if not 0 <= offset < len(data):
        raise MutationError(f"offset must be between 0 and {len(data) - 1}")
    if not 1 <= mask <= 0xFF:
        raise MutationError("xor_mask must be between 1 and 255")
    return {"member": member, "offset": offset, "xor_mask": mask, "expected_byte": data[offset]}


def _prepare_m12(request: MutationRequest, source: _Source, now: dt.datetime) -> dict[str, Any]:
    return {}


_PREPARERS: Mapping[
    MutationId, Callable[[MutationRequest, _Source, dt.datetime], dict[str, Any]]
] = {
    MutationId.M1: _prepare_m1,
    MutationId.M2: _prepare_m2,
    MutationId.M3: _prepare_m3,
    MutationId.M4: _prepare_m4,
    MutationId.M5: _prepare_m5,
    MutationId.M6: _prepare_m6,
    MutationId.M7: _prepare_m7,
    MutationId.M8: _prepare_m8,
    MutationId.M9: _prepare_m9,
    MutationId.M10: _prepare_m10,
    MutationId.M11: _prepare_m11,
    MutationId.M12: _prepare_m12,
}


# --- applying -------------------------------------------------------------------------------


def apply(
    recipe: Recipe, source_bytes: bytes, *, limits: ContainerLimits = DEFAULT_LIMITS
) -> MutationResult:
    """Apply a recipe to its source. Deterministic: no clock, no randomness."""
    if container_digest(source_bytes) != recipe.source_digest:
        raise MutationError("the source container does not match the recipe's source digest")
    container = read_container(source_bytes, limits)
    if recipe.mutation is MutationId.M12:
        # The baseline goes through the same writer as every other mutation, so a
        # verifier sees the same archive layout in its baseline and mutated runs.
        # For builder containers this is byte-identical to the source.
        data = write_container(container)
        return MutationResult(recipe, data, container, container_digest(data), ())
    mutated = _APPLIERS[recipe.mutation](recipe.params, container)
    data = write_container(mutated)
    changed = tuple(_changed(container, mutated))
    return MutationResult(recipe, data, mutated, container_digest(data), changed)


def replay_stored(
    recipe: Recipe,
    source_bytes: bytes,
    profile: Profile,
    expected: bytes,
    *,
    limits: ContainerLimits = DEFAULT_LIMITS,
) -> MutationResult:
    """Replay a stored recipe for a run under `profile` and check it against its container.

    A recipe does not record the run profile; the caller supplies it. A recipe
    that cannot belong to that profile is refused (M5 edits the digest of the
    profile's own algorithm, see `_prepare_m5`), and so is a replay that is not
    byte-identical to `expected`, the mutated container stored with the recipe
    (ADR 0001). `apply` refuses a source whose digest differs from the recipe's.
    """
    if recipe.mutation is MutationId.M5:
        edited = recipe.params.get("algorithm")
        if edited != profile.hash_algorithm.value:
            raise MutationError(
                f"the M5 recipe edits the {edited} digest, but the run profile is "
                f"{profile.hash_algorithm.value}"
            )
    result = apply(recipe, source_bytes, limits=limits)
    if result.data != expected:
        raise MutationError(
            "the replayed container is not byte-identical to the stored mutated container"
        )
    return result


def _changed(before: Container, after: Container) -> list[str]:
    names = list(dict.fromkeys([*before.names, *after.names]))
    return [name for name in names if before.data(name) != after.data(name)]


def _text(container: Container, member: str) -> str:
    data = container.data(member)
    if data is None:
        raise MutationError(f"{member} is not in the container")
    return decode(data)


def _edit_value(container: Container, params: Mapping[str, Any]) -> tuple[Container, bytes, bytes]:
    member = str(params["member"])
    before = container.data(member)
    if before is None:
        raise MutationError(f"{member} is not in the container")
    fields = parse(decode(before)).fields()
    index = int(params["field_index"])
    if not 0 <= index < len(fields) or fields[index].value != params["expected_value"]:
        raise MutationError(f"field {index} of {member} does not hold the expected value")
    text = replace_literal(decode(before), fields[index], str(params["new_value"]))
    after = text.encode("utf-8")
    return container.replace_data(member, after), before, after


def _replace_digests(
    container: Container, member: str, subject: str | None, suffix: str, data: bytes
) -> Container:
    text = _text(container, member)
    # Replace from the end so earlier token offsets stay valid.
    for literal in sorted(_hash_fields(text, subject, suffix=suffix), key=lambda f: -f.token_start):
        text = replace_literal(text, literal, compute(_algorithm_of(literal), data))
    return container.replace_data(member, text.encode("utf-8"))


def _apply_m1(params: Mapping[str, Any], container: Container) -> Container:
    return _edit_value(container, params)[0]


def _apply_m2(params: Mapping[str, Any], container: Container) -> Container:
    edited, _, primary = _edit_value(container, params)
    volume = _volume_from(edited)
    subject = primary_subject(volume) if volume else None
    return _replace_digests(edited, HASH_FILE, subject, "/" + PRIMARY_METADATA, primary)


def _volume_from(container: Container) -> str | None:
    data = container.data(PRIMARY_METADATA)
    graph = None
    if data is not None:
        try:
            graph = parse_graph(data)
        except TurtleSyntaxError:
            graph = None
    return volume_arn(container, graph)


def _apply_m3(params: Mapping[str, Any], container: Container) -> Container:
    return _edit_value(container, params)[0]


def _apply_m4(params: Mapping[str, Any], container: Container) -> Container:
    volume = _volume_from(container)
    if volume is None:
        raise MutationError("the volume ARN is unknown")
    edited, _, secondary = _edit_value(container, params)
    member = str(params["member"])
    return _replace_digests(
        edited, PRIMARY_METADATA, resource_for_member(volume, member), "/" + member, secondary
    )


def _apply_m5(params: Mapping[str, Any], container: Container) -> Container:
    return _edit_value(container, params)[0]


def _apply_remove(params: Mapping[str, Any], container: Container) -> Container:
    member = str(params["member"])
    if member not in container:
        raise MutationError(f"{member} is not in the container")
    return container.remove(member)


def _apply_m8(params: Mapping[str, Any], container: Container) -> Container:
    member = str(params["member"])
    if member not in container:
        raise MutationError(f"{member} is not in the container")
    return container.replace_data(member, str(params["signature_pem"]).encode("ascii"))


def _apply_m9(params: Mapping[str, Any], container: Container) -> Container:
    member = str(params["member"])
    if member not in container:
        raise MutationError(f"{member} is not in the container")
    return container.replace_data(member, str(params["chain_pem"]).encode("ascii"))


def _apply_m10(params: Mapping[str, Any], container: Container) -> Container:
    algorithm = HashAlgorithm(str(params["remove_algorithm"]))
    volume = _volume_from(container)
    subject = primary_subject(volume) if volume else None
    text = _text(container, HASH_FILE)
    while True:
        targets = [
            f
            for f in _hash_fields(text, subject, suffix="/" + PRIMARY_METADATA)
            if _algorithm_of(f) is algorithm
        ]
        if not targets:
            break
        text = remove_object(parse(text), targets[0])
    return container.replace_data(HASH_FILE, text.encode("utf-8"))


def _apply_m11(params: Mapping[str, Any], container: Container) -> Container:
    member = str(params["member"])
    data = container.data(member)
    offset = int(params["offset"])
    if data is None or not 0 <= offset < len(data) or data[offset] != int(params["expected_byte"]):
        raise MutationError(f"{member} does not hold the expected byte at offset {offset}")
    edited = bytearray(data)
    edited[offset] ^= int(params["xor_mask"])
    return container.replace_data(member, bytes(edited))


_APPLIERS: Mapping[MutationId, Callable[[Mapping[str, Any], Container], Container]] = {
    MutationId.M1: _apply_m1,
    MutationId.M2: _apply_m2,
    MutationId.M3: _apply_m3,
    MutationId.M4: _apply_m4,
    MutationId.M5: _apply_m5,
    MutationId.M6: _apply_remove,
    MutationId.M7: _apply_remove,
    MutationId.M8: _apply_m8,
    MutationId.M9: _apply_m9,
    MutationId.M10: _apply_m10,
    MutationId.M11: _apply_m11,
}


def expected_changes(recipe: Recipe) -> set[str]:
    """Members a recipe is allowed to change (PRD F5 acceptance)."""
    params = recipe.params
    match recipe.mutation:
        case MutationId.M1:
            return {PRIMARY_METADATA}
        case MutationId.M2:
            return {PRIMARY_METADATA, HASH_FILE}
        case MutationId.M3:
            return {str(params["member"])}
        case MutationId.M4:
            return {str(params["member"]), PRIMARY_METADATA}
        case MutationId.M12:
            return set()
        case _:
            return {str(params["member"])}


def mutate(request: MutationRequest, source_bytes: bytes) -> MutationResult:
    """Prepare and apply in one step."""
    return apply(prepare(request, source_bytes), source_bytes)


def applicable(source_bytes: bytes, profile: Profile) -> dict[MutationId, str | None]:
    """For each mutation, None when it applies to the source, else the reason it does not."""
    reasons: dict[MutationId, str | None] = {}
    for mutation in MutationId:
        try:
            if mutation in {MutationId.M8, MutationId.M9}:
                container = read_container(source_bytes)
                signature_member = _default_signature_member(container)
                chain = _chain_member_for(signature_member)
                if mutation is MutationId.M9 and chain not in container:
                    raise MutationNotApplicable(f"{chain} is not in the container")
                reasons[mutation] = None
                continue
            prepare(MutationRequest(mutation, profile), source_bytes)
            reasons[mutation] = None
        except (MutationNotApplicable, TurtleSyntaxError) as error:
            reasons[mutation] = str(error)
    return reasons
