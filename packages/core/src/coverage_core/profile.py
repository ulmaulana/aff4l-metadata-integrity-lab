"""The view a run is made under: which digest algorithm and which signature form."""

from dataclasses import dataclass
from typing import Self

from coverage_core.spec import HashAlgorithm, SignatureForm


@dataclass(frozen=True, slots=True)
class Profile:
    hash_algorithm: HashAlgorithm
    signature_form: SignatureForm

    def to_dict(self) -> dict[str, str]:
        return {
            "hash_algorithm": self.hash_algorithm.value,
            "signature_form": self.signature_form.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> Self:
        return cls(HashAlgorithm(data["hash_algorithm"]), SignatureForm(data["signature_form"]))

    @property
    def key(self) -> str:
        return f"{self.hash_algorithm.value}/{self.signature_form.value}"


ALL_PROFILES = tuple(Profile(h, f) for h in HashAlgorithm for f in SignatureForm)
