from coverage_core.diff import (
    ChangeStatus,
    LineOp,
    compare_members,
    hash_impact,
    line_diff,
    member_diff,
)
from coverage_core.inspector import MemberRole, inspect
from coverage_core.mutations import MutationId, MutationRequest, mutate
from coverage_core.profile import Profile
from coverage_core.spec import (
    DEFAULT_SECONDARY,
    HASH_FILE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.zipio import Container, Member, read_container, write_container

PROFILE = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)


def test_compare_members_statuses() -> None:
    before = Container.of([Member("same", b"1"), Member("changed", b"a"), Member("gone", b"x")])
    after = Container.of([Member("same", b"1"), Member("changed", b"b"), Member("new", b"n")])
    statuses = {c.name: c.status for c in compare_members(before, after)}
    assert statuses == {
        "same": ChangeStatus.UNCHANGED,
        "changed": ChangeStatus.MODIFIED,
        "gone": ChangeStatus.REMOVED,
        "new": ChangeStatus.ADDED,
    }
    removed = next(c for c in compare_members(before, after) if c.name == "gone")
    assert removed.mutated_size is None and removed.mutated_sha256 is None
    assert removed.to_dict()["status"] == "removed"


def test_line_diff_numbers_lines() -> None:
    lines = line_diff("a\nb\nc\n", "a\nB\nc\n")
    assert [(line.op, line.source_line, line.mutated_line, line.text) for line in lines] == [
        (LineOp.EQUAL, 1, 1, "a"),
        (LineOp.REMOVED, 2, None, "b"),
        (LineOp.ADDED, None, 2, "B"),
        (LineOp.EQUAL, 3, 3, "c"),
    ]
    assert lines[1].to_dict()["op"] == "removed"


def test_member_diff_of_a_mutation(raw_source: bytes) -> None:
    source = read_container(raw_source)
    mutated = mutate(MutationRequest(MutationId.M1, PROFILE), raw_source).container
    diff = member_diff(source, mutated, PRIMARY_METADATA)
    changed = [line for line in diff if line.op is not LineOp.EQUAL]
    assert len(changed) == 2
    assert "(mutated)" in changed[1].text
    removed = member_diff(source, source.remove(SIGNATURE_FILE), SIGNATURE_FILE)
    assert all(line.op is LineOp.REMOVED for line in removed)


def test_hash_impact_reports_differing_bits(raw_source: bytes) -> None:
    clean = hash_impact(read_container(raw_source))
    assert {(i.member, i.algorithm) for i in clean} == {
        (PRIMARY_METADATA, "sha256"),
        (PRIMARY_METADATA, "sha512"),
        (DEFAULT_SECONDARY, "sha256"),
        (DEFAULT_SECONDARY, "sha512"),
    }
    assert all(i.match for i in clean)
    mutated = mutate(MutationRequest(MutationId.M1, PROFILE), raw_source).container
    primary = [i for i in hash_impact(mutated) if i.member == PRIMARY_METADATA]
    assert all(not i.match for i in primary)
    assert all(i.comparison is not None and i.comparison.differing_count > 0 for i in primary)
    assert primary[0].to_dict()["recorded_in"] == HASH_FILE


def test_hash_impact_without_hash_file(raw_source: bytes) -> None:
    container = read_container(raw_source).remove(HASH_FILE)
    assert all(i.member == DEFAULT_SECONDARY for i in hash_impact(container))


def test_inspect_roles_and_digest(raw_source: bytes) -> None:
    inspection = inspect(raw_source, read_container(raw_source))
    roles = {m.name: m.role for m in inspection.members}
    assert roles[PRIMARY_METADATA] is MemberRole.PRIMARY_METADATA
    assert roles[DEFAULT_SECONDARY] is MemberRole.SECONDARY_METADATA
    assert roles[HASH_FILE] is MemberRole.HASH_FILE
    assert roles[SIGNATURE_FILE] is MemberRole.SIGNATURE
    assert roles["information.turtle.cer"] is MemberRole.CERTIFICATE_CHAIN
    assert roles["version.txt"] is MemberRole.VERSION
    assert roles["container.description"] is MemberRole.DESCRIPTION
    assert sum(1 for r in roles.values() if r is MemberRole.EVIDENCE) == 3
    assert len(inspection.digest_bits) == 256
    assert inspection.size == len(raw_source)
    turtle = [m.name for m in inspection.members if m.turtle]
    assert turtle == [PRIMARY_METADATA, DEFAULT_SECONDARY, HASH_FILE]
    assert inspection.to_dict()["volume_arn"] == inspection.volume_arn


def test_inspect_unknown_members() -> None:
    container = Container.of([Member("notes.bin", b"x"), Member("information.turtle.7", b"")])
    data = write_container(container)
    roles = {m.name: (m.role, m.turtle) for m in inspect(data, read_container(data)).members}
    assert roles["notes.bin"] == (MemberRole.OTHER, False)
    assert roles["information.turtle.7"] == (MemberRole.OTHER, True)
