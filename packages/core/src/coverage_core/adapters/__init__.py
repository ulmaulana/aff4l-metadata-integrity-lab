"""Verifier adapters and the registry of verifiers the lab knows."""

from coverage_core.adapters.aff4_forensic import Aff4ForensicAdapter
from coverage_core.adapters.base import (
    AdapterHealth,
    AdapterOutcome,
    ManualAdapter,
    VerifierAdapter,
)
from coverage_core.adapters.factum import FactumAdapter
from coverage_core.adapters.gemino import GeminoAdapter
from coverage_core.adapters.library_harness import FactumLibraryAdapter, GeminoLibraryAdapter
from coverage_core.adapters.reference import ReferenceAdapter


def registry() -> dict[str, VerifierAdapter]:
    """Every adapter, keyed by verifier key, in display order."""
    adapters: list[VerifierAdapter] = [
        ReferenceAdapter(),
        FactumAdapter(),
        Aff4ForensicAdapter(),
        GeminoAdapter(),
        FactumLibraryAdapter(),
        GeminoLibraryAdapter(),
    ]
    return {adapter.key: adapter for adapter in adapters}


__all__ = [
    "AdapterHealth",
    "AdapterOutcome",
    "Aff4ForensicAdapter",
    "FactumAdapter",
    "FactumLibraryAdapter",
    "GeminoAdapter",
    "GeminoLibraryAdapter",
    "ManualAdapter",
    "ReferenceAdapter",
    "VerifierAdapter",
    "registry",
]
