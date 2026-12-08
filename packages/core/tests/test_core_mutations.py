from collections.abc import Callable

import pytest

from coverage_core.capability import Protection
from coverage_core.diff import ChangeStatus, compare_members
from coverage_core.errors import MutationError, MutationNotApplicable
from coverage_core.mutations import (
    CATALOG,
    MutationId,
    MutationRequest,
    Recipe,
    applicable,
    apply,
    editable_fields,
    expected_changes,
    mutate,
    prepare,
    replay_stored,
)
from coverage_core.profile import Profile
from coverage_core.spec import (
    DEFAULT_SECONDARY,
    HASH_FILE,
    PRIMARY_METADATA,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.zipio import read_container

PROFILES = [Profile(h, f) for h in HashAlgorithm for f in SignatureForm]


@pytest.mark.parametrize("mutation", list(MutationId))
@pytest.mark.parametrize("profile", PROFILES, ids=lambda p: p.key)
def test_mutation_changes_exactly_its_elements(
    mutation: MutationId, profile: Profile, raw_source: bytes, cms_source: bytes
) -> None:
    """PRD F5 acceptance, by byte-level member comparison; and F10 replay."""
    source = cms_source if profile.signature_form is SignatureForm.CMS else raw_source
    recipe = prepare(MutationRequest(mutation, profile), source)
    result = apply(recipe, source)
    changed = {
        change.name
        for change in compare_members(read_container(source), result.container)
        if change.status is not ChangeStatus.UNCHANGED
    }
    assert changed == expected_changes(recipe)
    assert set(result.changed_members) == changed
    replay = apply(Recipe.from_json(recipe.to_json()), source)
    assert replay.data == result.data
    assert replay.digest == result.digest


def test_baseline_returns_source_bytes(raw_source: bytes) -> None:
    result = mutate(MutationRequest(MutationId.M12, PROFILES[0]), raw_source)
    assert result.data == raw_source
    assert result.changed_members == ()


def test_recipe_round_trip_and_digest(raw_source: bytes) -> None:
    recipe = prepare(MutationRequest(MutationId.M1, PROFILES[0]), raw_source)
    again = Recipe.from_json(recipe.to_json())
    assert again == recipe
    assert again.digest == recipe.digest
    with pytest.raises(MutationError):
        Recipe.from_json("{not json")
    with pytest.raises(MutationError):
        Recipe.from_dict({**recipe.to_dict(), "version": 99})


def test_recipe_refuses_another_source(raw_source: bytes, cms_source: bytes) -> None:
    recipe = prepare(MutationRequest(MutationId.M1, PROFILES[0]), raw_source)
    with pytest.raises(MutationError, match="source digest"):
        apply(recipe, cms_source)


def test_replay_stored_reproduces_the_stored_container(raw_source: bytes) -> None:
    """M8 carries freshly generated material, so only its stored recipe reproduces it."""
    stored = mutate(MutationRequest(MutationId.M8, PROFILES[0]), raw_source)
    recipe = Recipe.from_json(stored.recipe.to_json())
    replayed = replay_stored(recipe, raw_source, PROFILES[0], stored.data)
    assert replayed.data == stored.data
    assert replayed.digest == stored.digest
    fresh = mutate(MutationRequest(MutationId.M8, PROFILES[0]), raw_source)
    assert fresh.data != stored.data


def test_replay_stored_refuses_a_differing_container(raw_source: bytes) -> None:
    stored = mutate(MutationRequest(MutationId.M11, PROFILES[0]), raw_source)
    tampered = bytearray(stored.data)
    tampered[-1] ^= 0x01
    with pytest.raises(MutationError, match="not byte-identical"):
        replay_stored(stored.recipe, raw_source, PROFILES[0], bytes(tampered))


def test_replay_stored_refuses_another_source(raw_source: bytes, cms_source: bytes) -> None:
    stored = mutate(MutationRequest(MutationId.M1, PROFILES[0]), raw_source)
    with pytest.raises(MutationError, match="source digest"):
        replay_stored(stored.recipe, cms_source, PROFILES[0], stored.data)


def test_replay_stored_checks_the_m5_profile(raw_source: bytes) -> None:
    sha512 = Profile(HashAlgorithm.SHA512, SignatureForm.RAW)
    sha256 = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)
    stored = mutate(MutationRequest(MutationId.M5, sha512), raw_source)
    assert replay_stored(stored.recipe, raw_source, sha512, stored.data).data == stored.data
    with pytest.raises(
        MutationError, match="edits the sha512 digest, but the run profile is sha256"
    ):
        replay_stored(stored.recipe, raw_source, sha256, stored.data)
    # Every other mutation is the same recipe under either hash profile.
    m1 = mutate(MutationRequest(MutationId.M1, sha256), raw_source)
    assert replay_stored(m1.recipe, raw_source, sha512, m1.data).data == m1.data


def test_default_value_edit_targets_a_plain_string(raw_source: bytes) -> None:
    recipe = prepare(MutationRequest(MutationId.M1, PROFILES[0]), raw_source)
    assert recipe.params["predicate"] == "http://aff4.org/Schema#stored"
    assert recipe.params["new_value"] == recipe.params["expected_value"] + " (mutated)"


def test_chosen_field_and_value(raw_source: bytes) -> None:
    container = read_container(raw_source)
    fields = editable_fields(container, DEFAULT_SECONDARY)
    target = next(f for f in fields if f.predicate.endswith("fileName"))
    result = mutate(
        MutationRequest(
            MutationId.M3, PROFILES[0], field_index=target.index, new_value="renamed.txt"
        ),
        raw_source,
    )
    data = result.container.data(DEFAULT_SECONDARY)
    assert data is not None
    assert b'aff4:fileName "renamed.txt"' in data


def test_invalid_value_edits(raw_source: bytes) -> None:
    fields = editable_fields(read_container(raw_source), DEFAULT_SECONDARY)
    size = next(f for f in fields if f.predicate.endswith("size"))
    with pytest.raises(MutationError):
        prepare(
            MutationRequest(MutationId.M3, PROFILES[0], field_index=999, new_value="x"), raw_source
        )
    with pytest.raises(MutationError):
        prepare(
            MutationRequest(
                MutationId.M3, PROFILES[0], field_index=size.index, new_value=size.value
            ),
            raw_source,
        )


def test_digest_edit_values(raw_source: bytes) -> None:
    recipe = prepare(
        MutationRequest(MutationId.M5, Profile(HashAlgorithm.SHA512, SignatureForm.RAW)),
        raw_source,
    )
    assert recipe.params["algorithm"] == "sha512"
    assert len(recipe.params["new_value"]) == 128
    for bad in ("zz", "0" * 63):
        with pytest.raises(MutationError):
            prepare(MutationRequest(MutationId.M5, PROFILES[0], new_value=bad), raw_source)


def test_downgrade_removes_only_sha512(raw_source: bytes) -> None:
    result = mutate(MutationRequest(MutationId.M10, PROFILES[0]), raw_source)
    hashes = result.container.data(HASH_FILE)
    assert hashes is not None
    assert b"SHA512" not in hashes
    assert b"SHA256" in hashes


def test_evidence_edit_bounds(raw_source: bytes) -> None:
    with pytest.raises(MutationError):
        prepare(MutationRequest(MutationId.M11, PROFILES[0], offset=10_000_000), raw_source)
    with pytest.raises(MutationError):
        prepare(MutationRequest(MutationId.M11, PROFILES[0], xor_mask=0), raw_source)
    with pytest.raises(MutationNotApplicable):
        prepare(MutationRequest(MutationId.M11, PROFILES[0], member="version.txt"), raw_source)


def test_not_applicable_on_unsigned_and_single_store(
    unsigned_source: bytes, single_store_source: bytes, make_container: Callable[..., bytes]
) -> None:
    for mutation in (MutationId.M7, MutationId.M8, MutationId.M9):
        with pytest.raises(MutationNotApplicable):
            prepare(MutationRequest(mutation, PROFILES[0]), unsigned_source)
    for mutation in (MutationId.M3, MutationId.M4):
        with pytest.raises(MutationNotApplicable):
            prepare(MutationRequest(mutation, PROFILES[0]), single_store_source)
    only_256 = make_container(form=None, algorithms=(HashAlgorithm.SHA256,))
    with pytest.raises(MutationNotApplicable):
        prepare(MutationRequest(MutationId.M10, PROFILES[0]), only_256)


def test_applicable_lists_reasons(unsigned_source: bytes, raw_source: bytes) -> None:
    assert all(reason is None for reason in applicable(raw_source, PROFILES[0]).values())
    reasons = applicable(unsigned_source, PROFILES[0])
    assert reasons[MutationId.M7] is not None
    assert reasons[MutationId.M1] is None


def test_m4_updates_recorded_secondary_digest(raw_source: bytes) -> None:
    result = mutate(MutationRequest(MutationId.M4, PROFILES[0]), raw_source)
    before = read_container(raw_source).data(PRIMARY_METADATA)
    after = result.container.data(PRIMARY_METADATA)
    assert before is not None and after is not None
    assert before != after
    assert len(before) == len(after)  # only digest characters changed


def test_catalog_covering_protections() -> None:
    profile = Profile(HashAlgorithm.SHA512, SignatureForm.RAW)
    assert CATALOG[MutationId.M1].covering(profile) == (
        Protection.PRIMARY_HASH_SHA512,
        Protection.SIGNATURE_RAW,
    )
    assert CATALOG[MutationId.M2].covering(profile) == (Protection.SIGNATURE_RAW,)
    assert CATALOG[MutationId.M3].covering(profile) == (Protection.SECONDARY_HASH_SHA512,)
    assert CATALOG[MutationId.M10].covering(profile) == (Protection.PRIMARY_HASH_SHA512,)
    assert CATALOG[MutationId.M11].covering(profile) == (Protection.STREAM_HASH,)
    assert CATALOG[MutationId.M12].covering(profile) == ()
    assert len(CATALOG) == 12
    assert CATALOG[MutationId.M12].to_dict(profile)["baseline"] is True
    assert MutationId.M10.number == 10
