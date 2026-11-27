"""Capability tables: which protections each verifier version implements.

"Not supported" is decided by these documented tables, never by guessing from
a verifier's output (PRD section 5). Tables live as TOML files in
`coverage_core/capabilities/`, one per verifier version.
"""

import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from typing import Self

from coverage_core.results import Support
from coverage_core.spec import HashAlgorithm, SignatureForm


class Protection(StrEnum):
    PRIMARY_HASH_SHA256 = "primary_hash.sha256"
    PRIMARY_HASH_SHA512 = "primary_hash.sha512"
    SECONDARY_HASH_SHA256 = "secondary_hash.sha256"
    SECONDARY_HASH_SHA512 = "secondary_hash.sha512"
    SIGNATURE_CMS = "signature.cms"
    SIGNATURE_RAW = "signature.raw"
    STREAM_HASH = "stream_hash"

    @classmethod
    def primary_hash(cls, algorithm: HashAlgorithm) -> Self:
        return cls(f"primary_hash.{algorithm.value}")

    @classmethod
    def secondary_hash(cls, algorithm: HashAlgorithm) -> Self:
        return cls(f"secondary_hash.{algorithm.value}")

    @classmethod
    def signature(cls, form: SignatureForm) -> Self:
        return cls(f"signature.{form.value}")


class AdapterMode(StrEnum):
    AUTOMATED = "automated"
    MANUAL = "manual"


class CapabilityTableError(ValueError):
    """A capability table file is malformed."""


@dataclass(frozen=True, slots=True)
class CapabilityTable:
    verifier: str
    display_name: str
    version: str
    mode: AdapterMode
    confirmed: bool
    source: str
    protections: Mapping[Protection, Support]

    def support_for(self, covering: Iterable[Protection]) -> Support:
        """Support for an element covered by any of the given protections."""
        values = [self.protections[p] for p in covering]
        if any(v is Support.SUPPORTED for v in values):
            return Support.SUPPORTED
        if values and all(v is Support.NOT_SUPPORTED for v in values):
            return Support.NOT_SUPPORTED
        return Support.UNKNOWN

    def to_dict(self) -> dict[str, object]:
        return {
            "verifier": self.verifier,
            "display_name": self.display_name,
            "version": self.version,
            "mode": self.mode.value,
            "confirmed": self.confirmed,
            "source": self.source,
            "protections": {p.value: s.value for p, s in self.protections.items()},
        }

    @classmethod
    def from_toml(cls, text: str, *, origin: str = "<string>") -> Self:
        try:
            data = tomllib.loads(text)
            protections_raw = data["protections"]
            protections = {Protection(k): Support(v) for k, v in protections_raw.items()}
            missing = set(Protection) - set(protections)
            if missing:
                raise CapabilityTableError(
                    f"{origin}: missing protections {sorted(p.value for p in missing)}"
                )
            return cls(
                verifier=str(data["verifier"]),
                display_name=str(data["display_name"]),
                version=str(data["version"]),
                mode=AdapterMode(data["mode"]),
                confirmed=_strict_bool(data["confirmed"], "confirmed"),
                source=str(data["source"]),
                protections=protections,
            )
        except (KeyError, ValueError, TypeError, tomllib.TOMLDecodeError) as error:
            if isinstance(error, CapabilityTableError):
                raise
            raise CapabilityTableError(f"{origin}: {error}") from error


def _strict_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise CapabilityTableError(f"{name} must be true or false, not {value!r}")
    return value


def bundled_tables() -> dict[tuple[str, str], CapabilityTable]:
    """Every table shipped in the package, keyed by (verifier, version)."""
    directory = resources.files("coverage_core.capabilities")
    tables: dict[tuple[str, str], CapabilityTable] = {}
    for entry in sorted(directory.iterdir(), key=lambda e: e.name):
        if not entry.name.endswith(".toml"):
            continue
        table = CapabilityTable.from_toml(entry.read_text(encoding="utf-8"), origin=entry.name)
        key = (table.verifier, table.version)
        if key in tables:
            raise CapabilityTableError(f"{entry.name}: duplicate table for {key}")
        tables[key] = table
    return tables


def table_for(verifier: str, version: str) -> CapabilityTable:
    tables = bundled_tables()
    try:
        return tables[(verifier, version)]
    except KeyError:
        raise CapabilityTableError(f"no capability table for {verifier} {version}") from None
