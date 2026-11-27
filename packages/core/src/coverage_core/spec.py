"""Names and vocabulary fixed by the specification under test.

The specification is the draft "AFF4-L Standard v1.0-ALPHA", Revision 1,
September 2026 (github.com/aff4/Standard, inprogress/AFF4-L-StandardSpecification-v1.0.md).
"""

import re
from enum import StrEnum
from typing import Final

SPEC_TITLE: Final = "AFF4-L Standard v1.0-ALPHA"
SPEC_REVISION: Final = "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026"

# Namespaces. Section 4.1 of the draft names https://aff4.org/Schema/2022/# in
# prose while every example uses http://. Writers use the example form; readers
# honour both, as section 4.1 allows (docs/adr/0003-aff4l-lexicon.md).
AFF4: Final = "http://aff4.org/Schema#"
AFF4L: Final = "http://aff4.org/Schema/2022/#"
AFF4L_ALTERNATES: Final = ("http://aff4.org/Schema/2022/#", "https://aff4.org/Schema/2022/#")
RDF_TYPE: Final = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
XSD: Final = "http://www.w3.org/2001/XMLSchema#"

AFF4_HASH: Final = AFF4 + "hash"
AFF4_ZIP_VOLUME: Final = AFF4 + "ZipVolume"
AFF4_ZIP_SEGMENT: Final = AFF4 + "ZipSegment"
AFF4_FILE_IMAGE: Final = AFF4 + "FileImage"

PRIMARY_METADATA: Final = "information.turtle"
HASH_FILE: Final = "information.turtle.hashes"
SIGNATURE_FILE: Final = "information.turtle.sig"
CERTIFICATE_FILE: Final = "information.turtle.cer"
VERSION_FILE: Final = "version.txt"
DESCRIPTION_FILE: Final = "container.description"
DEFAULT_SECONDARY: Final = "information.turtle.2"

# Section 10.2: "/information.turtle." + extensible-part + ".sig" / ".cer".
NAMED_SIGNATURE = re.compile(r"^information\.turtle\.(?P<part>.+)\.sig$")
NAMED_CERTIFICATE = re.compile(r"^information\.turtle\.(?P<part>.+)\.cer$")

# Section 3: AFF4-L v1.0 containers carry major 2, minor 1.
VERSION_MAJOR: Final = 2
VERSION_MINOR: Final = 1


class HashAlgorithm(StrEnum):
    """Digest algorithms the metadata integrity hash may use."""

    SHA256 = "sha256"
    SHA512 = "sha512"

    @property
    def datatype(self) -> str:
        """The RDF datatype IRI that types a digest literal of this algorithm."""
        return AFF4 + {"sha256": "SHA256", "sha512": "SHA512"}[self.value]

    @property
    def hex_length(self) -> int:
        return {"sha256": 64, "sha512": 128}[self.value]

    @property
    def label(self) -> str:
        return {"sha256": "SHA-256", "sha512": "SHA-512"}[self.value]


class SignatureForm(StrEnum):
    """Content form of information.turtle.sig. The draft does not fix one."""

    CMS = "cms"
    RAW = "raw"

    @property
    def label(self) -> str:
        return {"cms": "Detached CMS", "raw": "Raw signature"}[self.value]


# Stream hash datatypes the reference verifier can recompute for evidence members.
STREAM_HASH_DATATYPES: Final = {
    AFF4 + "MD5": "md5",
    AFF4 + "SHA1": "sha1",
    AFF4 + "SHA256": "sha256",
    AFF4 + "SHA512": "sha512",
}

TURTLE_STORE_NAME = re.compile(r"^information\.turtle(?:\.(?!sig$|cer$)[^/]+)?$")


def is_turtle_store_name(name: str) -> bool:
    """True for members that hold Turtle: the primary store, secondary stores and the hash file."""
    if name.endswith((".sig", ".cer")):
        return False
    return TURTLE_STORE_NAME.match(name) is not None
