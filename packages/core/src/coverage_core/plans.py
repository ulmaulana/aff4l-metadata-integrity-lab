"""Executing an import plan outside the service (ADR 0006).

The service lists the runs it cannot execute itself (aff4-forensic) as an
import plan. The CLI replays each recipe on the downloaded source, checks that
the result is byte-identical to the service's mutated container, executes the
verifier and returns manifests for the service's import endpoint.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Self

from coverage_core.adapters.base import VerifierAdapter
from coverage_core.capability import AdapterMode
from coverage_core.digests import container_digest
from coverage_core.errors import CoverageError
from coverage_core.mutations import Recipe, apply
from coverage_core.profile import Profile
from coverage_core.runs import RunManifest, execute_run


class PlanError(CoverageError):
    """An import plan item cannot be executed as described."""


@dataclass(frozen=True, slots=True)
class PlanItem:
    run_id: str
    verifier: str
    verifier_version: str
    profile: Profile
    recipe: Recipe
    source_digest: str
    mutated_digest: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        try:
            return cls(
                run_id=str(data["run_id"]),
                verifier=str(data["verifier"]),
                verifier_version=str(data["verifier_version"]),
                profile=Profile.from_dict(data["profile"]),
                recipe=Recipe.from_dict(data["recipe"]),
                source_digest=str(data["source_digest"]),
                mutated_digest=str(data["mutated_digest"]),
            )
        except (KeyError, ValueError, TypeError) as error:
            raise PlanError(f"not an import plan item: {error}") from error


def read_plan(data: Mapping[str, Any]) -> list[PlanItem]:
    items = data.get("items")
    if not isinstance(items, list):
        raise PlanError("an import plan needs an 'items' list")
    return [PlanItem.from_dict(item) for item in items]


def execute_plan_item(
    item: PlanItem, source: bytes, adapters: Mapping[str, VerifierAdapter]
) -> RunManifest:
    """Replay, check and execute one plan item."""
    if container_digest(source) != item.source_digest:
        raise PlanError(f"run {item.run_id}: the source container does not match its digest")
    if item.recipe.source_digest != item.source_digest:
        raise PlanError(f"run {item.run_id}: the recipe belongs to another source")
    adapter = adapters.get(item.verifier)
    if adapter is None or adapter.version != item.verifier_version:
        raise PlanError(
            f"run {item.run_id}: no adapter for {item.verifier} {item.verifier_version}"
        )
    if adapter.mode is not AdapterMode.AUTOMATED:
        raise PlanError(f"run {item.run_id}: {item.verifier} is a manual verifier")
    health = adapter.health()
    if not health.ok:
        raise PlanError(f"run {item.run_id}: {item.verifier} cannot run here: {health.detail}")
    mutated = apply(item.recipe, source)
    if mutated.digest != item.mutated_digest:
        raise PlanError(
            f"run {item.run_id}: the replayed container differs from the service's mutated "
            "container"
        )
    return execute_run(adapter, item.recipe, mutated.data, item.profile)
