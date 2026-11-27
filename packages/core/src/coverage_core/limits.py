"""Upload and parsing limits from docs/PRD.md section 8."""

from dataclasses import dataclass

MIB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class ContainerLimits:
    max_container_bytes: int = 25 * MIB
    max_members: int = 2000
    max_uncompressed_bytes: int = 200 * MIB
    max_compression_ratio: float = 100.0
    max_turtle_store_bytes: int = 1 * MIB
    allowed_compression_methods: frozenset[int] = frozenset({0, 8})  # Stored, Deflate


DEFAULT_LIMITS = ContainerLimits()

# Captured verifier output is truncated at this many bytes (PRD F7).
MAX_CAPTURED_OUTPUT = 64 * 1024

# Verifier subprocess timeout in seconds (PRD section 8).
VERIFIER_TIMEOUT_SECONDS = 60.0
