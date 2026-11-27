from typing import Any

import pytest

from coverage_core.adapters import ReferenceAdapter, registry
from coverage_core.adapters.base import AdapterHealth
from coverage_core.digests import container_digest
from coverage_core.mutations import MutationId, MutationRequest, apply, prepare
from coverage_core.plans import PlanError, PlanItem, execute_plan_item, read_plan
from coverage_core.profile import Profile
from coverage_core.results import Result
from coverage_core.spec import HashAlgorithm, SignatureForm

PROFILE = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)


def _item(raw_source: bytes, **overrides: Any) -> dict[str, Any]:
    recipe = prepare(MutationRequest(MutationId.M1, PROFILE), raw_source)
    item: dict[str, Any] = {
        "run_id": 7,
        "verifier": "reference",
        "verifier_version": "1.0.0",
        "profile": PROFILE.to_dict(),
        "recipe": recipe.to_dict(),
        "source_digest": container_digest(raw_source),
        "mutated_digest": apply(recipe, raw_source).digest,
    }
    item.update(overrides)
    return item


def test_plan_item_executes_and_matches_the_service(raw_source: bytes) -> None:
    [item] = read_plan({"items": [_item(raw_source)]})
    manifest = execute_plan_item(item, raw_source, registry())
    assert manifest.result is Result.DETECTED
    assert manifest.container_digest == item.mutated_digest
    assert manifest.recipe_digest == item.recipe.digest


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"source_digest": "0" * 64}, "does not match its digest"),
        ({"mutated_digest": "0" * 64}, "differs from the service"),
        ({"verifier_version": "9.9.9"}, "no adapter"),
        ({"verifier": "gemino", "verifier_version": "2.11.0"}, "manual verifier"),
    ],
)
def test_plan_item_refusals(raw_source: bytes, overrides: dict[str, Any], message: str) -> None:
    item = PlanItem.from_dict(_item(raw_source, **overrides))
    with pytest.raises(PlanError, match=message):
        execute_plan_item(item, raw_source, registry())


def test_recipe_of_another_source_is_refused(raw_source: bytes, cms_source: bytes) -> None:
    data = _item(raw_source, source_digest=container_digest(cms_source))
    with pytest.raises(PlanError, match="another source"):
        execute_plan_item(PlanItem.from_dict(data), cms_source, registry())


class _Unavailable(ReferenceAdapter):
    def health(self) -> AdapterHealth:
        return AdapterHealth(False, "harness not installed")


def test_unhealthy_adapter_is_refused(raw_source: bytes) -> None:
    item = PlanItem.from_dict(_item(raw_source))
    with pytest.raises(PlanError, match="cannot run here"):
        execute_plan_item(item, raw_source, {"reference": _Unavailable()})


def test_malformed_plans() -> None:
    with pytest.raises(PlanError):
        read_plan({"items": "not a list"})
    with pytest.raises(PlanError):
        read_plan({"items": [{"run_id": 1}]})
