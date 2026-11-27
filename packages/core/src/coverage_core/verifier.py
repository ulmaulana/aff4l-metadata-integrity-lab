"""Reference verifier (PRD F4).

Implements what the draft asks of a reader, check by check:

- the primary metadata digests in information.turtle.hashes (SHA-256, SHA-512);
- the digest of every secondary store, as recorded in the primary store;
- the signature of information.turtle against the chain in information.turtle.cer,
  in detached CMS or raw form, including named signer pairs (section 10.2);
- the linear hash of every evidence member stored as a ZIP segment (section 6.1).

Each check is reported separately. A signature is optional under the draft, so
an unsigned container is reported as not signed rather than invalid unless the
policy requires a signature.
"""

import datetime as dt
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import rdflib
from cryptography import x509

from coverage_core import __version__
from coverage_core.digests import compute
from coverage_core.errors import TurtleSyntaxError
from coverage_core.openssl import openssl_version
from coverage_core.pki import (
    MAX_SIGNATURE_BYTES,
    detect_form,
    end_entity,
    load_certificates,
    raw_scheme,
    verify_chain,
    verify_cms,
    verify_raw,
)
from coverage_core.process import CommandRecord, fresh_workdir
from coverage_core.rdf import (
    RecordedDigest,
    imports,
    member_for_resource,
    parse_graph,
    primary_subject,
    recorded_digests,
    volume_arn,
    zip_segments,
)
from coverage_core.spec import (
    CERTIFICATE_FILE,
    HASH_FILE,
    NAMED_SIGNATURE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    SPEC_REVISION,
    STREAM_HASH_DATATYPES,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.zipio import Container

VERIFIER_NAME = "reference"
VERIFIER_DISPLAY_NAME = "Reference verifier"


class CheckKind(StrEnum):
    STRUCTURE = "structure"
    PRIMARY_HASH = "primary_hash"
    SECONDARY_HASH = "secondary_hash"
    SIGNATURE = "signature"
    CHAIN = "chain"
    STREAM_HASH = "stream_hash"


class Outcome(StrEnum):
    MATCH = "match"
    MISMATCH = "mismatch"
    VALID = "valid"
    INVALID = "invalid"
    ABSENT = "absent"

    @property
    def failed(self) -> bool:
        return self in {Outcome.MISMATCH, Outcome.INVALID}

    @property
    def label(self) -> str:
        return {
            "match": "Match",
            "mismatch": "Mismatch",
            "valid": "Valid",
            "invalid": "Invalid",
            "absent": "Not signed",
        }[self.value]


@dataclass(frozen=True, slots=True)
class Check:
    kind: CheckKind
    member: str
    outcome: Outcome
    detail: str
    algorithm: str | None = None
    recorded: str | None = None
    computed: str | None = None
    signature_form: SignatureForm | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "member": self.member,
            "outcome": self.outcome.value,
            "detail": self.detail,
            "algorithm": self.algorithm,
            "recorded": self.recorded,
            "computed": self.computed,
            "signature_form": self.signature_form.value if self.signature_form else None,
        }


@dataclass(frozen=True, slots=True)
class VerificationPolicy:
    """What the caller requires beyond the draft's own rules."""

    required_algorithms: frozenset[HashAlgorithm] = frozenset()
    require_signature: bool = False
    at: dt.datetime | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "required_algorithms": sorted(a.value for a in self.required_algorithms),
            "require_signature": self.require_signature,
            "at": self.at.isoformat() if self.at else None,
        }


@dataclass(frozen=True, slots=True)
class VerificationReport:
    valid: bool
    checks: tuple[Check, ...]
    volume_arn: str | None
    signature_forms: tuple[SignatureForm, ...]
    commands: tuple[CommandRecord, ...]
    notes: tuple[str, ...]
    policy: VerificationPolicy
    verified_at: dt.datetime
    openssl_version: str | None

    def failed_checks(self) -> list[Check]:
        return [check for check in self.checks if check.outcome.failed]

    def to_dict(self) -> dict[str, object]:
        return {
            "verifier": VERIFIER_NAME,
            "verifier_version": __version__,
            "spec_revision": SPEC_REVISION,
            "valid": self.valid,
            "volume_arn": self.volume_arn,
            "signature_forms": [form.value for form in self.signature_forms],
            "checks": [check.to_dict() for check in self.checks],
            "notes": list(self.notes),
            "policy": self.policy.to_dict(),
            "verified_at": self.verified_at.isoformat(),
            "openssl_version": self.openssl_version,
        }


@dataclass(slots=True)
class _State:
    container: Container
    policy: VerificationPolicy
    workdir: Path
    sandbox_prefix: Sequence[str]
    at: dt.datetime
    checks: list[Check] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    commands: list[CommandRecord] = field(default_factory=list)
    forms: list[SignatureForm] = field(default_factory=list)
    primary_graph: rdflib.Graph | None = None
    merged_graph: rdflib.Graph = field(default_factory=rdflib.Graph)
    volume: str | None = None
    used_openssl: bool = False

    def add(self, check: Check) -> None:
        self.checks.append(check)


def verify(
    container: Container,
    policy: VerificationPolicy | None = None,
    *,
    workdir: Path | None = None,
    sandbox_prefix: Sequence[str] = (),
) -> VerificationReport:
    """Verify a container and report every check separately."""
    effective = policy or VerificationPolicy()
    at = effective.at or dt.datetime.now(dt.UTC)
    with _workdir(workdir) as directory:
        state = _State(container, effective, directory, sandbox_prefix, at)
        _check_primary_store(state)
        _check_primary_hash(state)
        _check_secondary_stores(state)
        _check_signatures(state)
        _check_stream_hashes(state)
    valid = not any(check.outcome.failed for check in state.checks)
    return VerificationReport(
        valid=valid,
        checks=tuple(state.checks),
        volume_arn=state.volume,
        signature_forms=tuple(dict.fromkeys(state.forms)),
        commands=tuple(state.commands),
        notes=tuple(state.notes),
        policy=effective,
        verified_at=at,
        openssl_version=openssl_version() if state.used_openssl else None,
    )


@contextmanager
def _workdir(workdir: Path | None) -> Iterator[Path]:
    if workdir is not None:
        yield workdir
        return
    with fresh_workdir() as directory:
        yield directory


def _with_algorithm(
    digests: Sequence[RecordedDigest],
) -> list[tuple[RecordedDigest, HashAlgorithm]]:
    return [(d, d.algorithm) for d in digests if d.algorithm is not None]


def _check_primary_store(state: _State) -> None:
    data = state.container.data(PRIMARY_METADATA)
    if data is None:
        state.add(
            Check(
                CheckKind.STRUCTURE,
                PRIMARY_METADATA,
                Outcome.INVALID,
                "the primary metadata store is missing",
            )
        )
        state.volume = volume_arn(state.container, None)
        return
    try:
        graph = parse_graph(data)
    except TurtleSyntaxError as error:
        state.add(
            Check(
                CheckKind.STRUCTURE,
                PRIMARY_METADATA,
                Outcome.INVALID,
                f"the primary metadata store cannot be parsed as Turtle: {error}",
            )
        )
        state.volume = volume_arn(state.container, None)
        return
    state.primary_graph = graph
    state.merged_graph += graph
    state.volume = volume_arn(state.container, graph)
    if state.volume is None:
        state.notes.append("no aff4:ZipVolume found; the volume ARN could not be determined")


def _check_primary_hash(state: _State) -> None:
    primary = state.container.data(PRIMARY_METADATA)
    hash_file = state.container.data(HASH_FILE)
    if hash_file is None:
        state.add(
            Check(
                CheckKind.PRIMARY_HASH,
                HASH_FILE,
                Outcome.MISMATCH,
                "the hash file is missing; the draft requires it (section 10.1)",
            )
        )
        return
    try:
        graph = parse_graph(hash_file)
    except TurtleSyntaxError as error:
        state.add(
            Check(
                CheckKind.PRIMARY_HASH,
                HASH_FILE,
                Outcome.MISMATCH,
                f"the hash file cannot be parsed as Turtle: {error}",
            )
        )
        return
    if state.volume is not None:
        digests = recorded_digests(graph, primary_subject(state.volume))
    else:
        subjects = {str(s) for s in graph.subjects() if str(s).endswith("/" + PRIMARY_METADATA)}
        digests = [d for subject in sorted(subjects) for d in recorded_digests(graph, subject)]
    supported = [d for d in digests if d.algorithm is not None]
    for digest in digests:
        if digest.algorithm is None:
            state.notes.append(f"hash file records a digest of unsupported type {digest.datatype}")
    if not supported:
        state.add(
            Check(
                CheckKind.PRIMARY_HASH,
                HASH_FILE,
                Outcome.MISMATCH,
                "the hash file records no SHA-256 or SHA-512 digest of information.turtle",
            )
        )
    for digest, algorithm in _with_algorithm(supported):
        computed = compute(algorithm, primary) if primary is not None else None
        matched = computed == digest.value
        state.add(
            Check(
                CheckKind.PRIMARY_HASH,
                HASH_FILE,
                Outcome.MATCH if matched else Outcome.MISMATCH,
                "recorded digest equals the recomputed digest"
                if matched
                else "recorded digest differs from the recomputed digest",
                algorithm=algorithm.value,
                recorded=digest.value,
                computed=computed,
            )
        )
    recorded_algorithms = {d.algorithm for d in supported}
    for algorithm in sorted(state.policy.required_algorithms - recorded_algorithms):
        state.add(
            Check(
                CheckKind.PRIMARY_HASH,
                HASH_FILE,
                Outcome.MISMATCH,
                f"the hash file records no {algorithm.label} digest, which the policy requires",
                algorithm=algorithm.value,
                computed=compute(algorithm, primary) if primary is not None else None,
            )
        )


def _check_secondary_stores(state: _State) -> None:
    if state.primary_graph is None:
        return
    for resource in imports(state.primary_graph):
        member = member_for_resource(state.volume, resource)
        if member is None:
            state.add(
                Check(
                    CheckKind.STRUCTURE,
                    PRIMARY_METADATA,
                    Outcome.INVALID,
                    f"aff4l:imports names {resource}, which is not inside this volume",
                )
            )
            continue
        data = state.container.data(member)
        digests = recorded_digests(state.primary_graph, resource)
        supported = [d for d in digests if d.algorithm is not None]
        if data is None:
            state.add(
                Check(
                    CheckKind.SECONDARY_HASH,
                    member,
                    Outcome.MISMATCH,
                    "the imported secondary store is missing from the container",
                )
            )
            continue
        try:
            state.merged_graph += parse_graph(data)
        except TurtleSyntaxError as error:
            state.add(
                Check(
                    CheckKind.STRUCTURE,
                    member,
                    Outcome.INVALID,
                    f"the secondary store cannot be parsed as Turtle: {error}",
                )
            )
        if not supported:
            state.add(
                Check(
                    CheckKind.SECONDARY_HASH,
                    member,
                    Outcome.MISMATCH,
                    "the primary store records no SHA-256 or SHA-512 digest of this store",
                )
            )
        for digest, algorithm in _with_algorithm(supported):
            computed = compute(algorithm, data)
            matched = computed == digest.value
            state.add(
                Check(
                    CheckKind.SECONDARY_HASH,
                    member,
                    Outcome.MATCH if matched else Outcome.MISMATCH,
                    "recorded digest equals the recomputed digest"
                    if matched
                    else "recorded digest differs from the recomputed digest",
                    algorithm=algorithm.value,
                    recorded=digest.value,
                    computed=computed,
                )
            )
        recorded_algorithms = {d.algorithm for d in supported}
        for algorithm in sorted(state.policy.required_algorithms - recorded_algorithms):
            state.add(
                Check(
                    CheckKind.SECONDARY_HASH,
                    member,
                    Outcome.MISMATCH,
                    f"the primary store records no {algorithm.label} digest of this store, "
                    "which the policy requires",
                    algorithm=algorithm.value,
                    computed=compute(algorithm, data),
                )
            )


def _signature_pairs(container: Container) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if SIGNATURE_FILE in container:
        pairs.append((SIGNATURE_FILE, CERTIFICATE_FILE))
    for name in container.names:
        match = NAMED_SIGNATURE.match(name)
        if match and name != SIGNATURE_FILE:
            pairs.append((name, f"information.turtle.{match.group('part')}.cer"))
    return pairs


def _check_signatures(state: _State) -> None:
    pairs = _signature_pairs(state.container)
    if not pairs:
        orphan = CERTIFICATE_FILE in state.container
        detail = "the container is not signed"
        if orphan:
            detail += "; information.turtle.cer is present without a signature"
            state.notes.append("certificate chain present without a signature")
        if state.policy.require_signature:
            state.add(
                Check(
                    CheckKind.SIGNATURE,
                    SIGNATURE_FILE,
                    Outcome.INVALID,
                    detail + ", and the policy requires a signature",
                )
            )
        else:
            state.add(Check(CheckKind.SIGNATURE, SIGNATURE_FILE, Outcome.ABSENT, detail))
        return
    primary = state.container.data(PRIMARY_METADATA)
    for signature_name, chain_name in pairs:
        _check_signature_pair(state, signature_name, chain_name, primary)


def _check_signature_pair(
    state: _State, signature_name: str, chain_name: str, primary: bytes | None
) -> None:
    signature = state.container.data(signature_name)
    if signature is None:
        return
    form = detect_form(signature)
    certificates: list[x509.Certificate] = []
    chain_data = state.container.data(chain_name)
    chain_problem: str | None = None
    if chain_data is None:
        chain_problem = f"{chain_name} is missing; the draft requires the full chain"
    else:
        try:
            certificates = load_certificates(chain_data)
        except ValueError as error:
            chain_problem = f"{chain_name} holds no readable PEM certificate: {error}"
    if form is None:
        detail = (
            f"the signature member is larger than {MAX_SIGNATURE_BYTES} bytes and is not parsed"
            if len(signature) > MAX_SIGNATURE_BYTES
            else "the signature is neither a PEM CMS structure nor a PEM raw signature"
        )
        state.add(Check(CheckKind.SIGNATURE, signature_name, Outcome.INVALID, detail))
        return
    state.forms.append(form)
    if primary is None:
        state.add(
            Check(
                CheckKind.SIGNATURE,
                signature_name,
                Outcome.INVALID,
                "there is no information.turtle to verify the signature against",
                signature_form=form,
            )
        )
        return

    signer: x509.Certificate | None
    if form is SignatureForm.CMS:
        state.used_openssl = True
        result = verify_cms(
            state.workdir, primary, signature, certificates, sandbox_prefix=state.sandbox_prefix
        )
        state.commands.append(result.command)
        signer = result.signers[0] if result.signers else end_entity(certificates)
        state.add(
            Check(
                CheckKind.SIGNATURE,
                signature_name,
                Outcome.VALID if result.valid else Outcome.INVALID,
                "the detached CMS signature verifies over information.turtle"
                if result.valid
                else "the detached CMS signature does not verify over information.turtle",
                signature_form=form,
            )
        )
    else:
        signer = end_entity(certificates)
        if signer is None:
            state.add(
                Check(
                    CheckKind.SIGNATURE,
                    signature_name,
                    Outcome.INVALID,
                    "no certificate is available to verify the raw signature",
                    signature_form=form,
                )
            )
        else:
            valid = verify_raw(primary, signature, signer)
            scheme = raw_scheme(signer)
            state.add(
                Check(
                    CheckKind.SIGNATURE,
                    signature_name,
                    Outcome.VALID if valid else Outcome.INVALID,
                    f"the raw signature ({scheme}) verifies with the end-entity certificate"
                    if valid
                    else f"the raw signature ({scheme}) does not verify with the end-entity "
                    "certificate",
                    signature_form=form,
                )
            )

    if chain_problem is not None:
        state.add(
            Check(CheckKind.CHAIN, chain_name, Outcome.INVALID, chain_problem, signature_form=form)
        )
        return
    if signer is None:
        state.add(
            Check(
                CheckKind.CHAIN,
                chain_name,
                Outcome.INVALID,
                "no signer certificate to validate",
                signature_form=form,
            )
        )
        return
    chain = verify_chain(signer, certificates, state.at)
    state.add(
        Check(
            CheckKind.CHAIN,
            chain_name,
            Outcome.VALID if chain.valid else Outcome.INVALID,
            chain.detail,
            computed=chain.root_fingerprint,
            signature_form=form,
        )
    )


def _check_stream_hashes(state: _State) -> None:
    for arn in zip_segments(state.merged_graph):
        data = state.container.data(arn)
        digests = [
            d
            for d in recorded_digests(state.merged_graph, arn)
            if d.datatype in STREAM_HASH_DATATYPES
        ]
        if data is None:
            state.add(
                Check(
                    CheckKind.STREAM_HASH,
                    arn,
                    Outcome.MISMATCH,
                    "the ZIP segment for this stream is missing",
                )
            )
            continue
        if not digests:
            state.add(
                Check(
                    CheckKind.STREAM_HASH,
                    arn,
                    Outcome.MISMATCH,
                    "no linear hash is recorded for this stream (draft section 6.1)",
                )
            )
            continue
        for digest in digests:
            algorithm = STREAM_HASH_DATATYPES[digest.datatype]
            computed = compute(algorithm, data)
            matched = computed == digest.value
            state.add(
                Check(
                    CheckKind.STREAM_HASH,
                    arn,
                    Outcome.MATCH if matched else Outcome.MISMATCH,
                    "recorded stream hash equals the recomputed hash"
                    if matched
                    else "recorded stream hash differs from the recomputed hash",
                    algorithm=algorithm,
                    recorded=digest.value,
                    computed=computed,
                )
            )
