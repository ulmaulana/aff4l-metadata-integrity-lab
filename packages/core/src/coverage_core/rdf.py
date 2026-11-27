"""Graph-level reading of AFF4-L metadata with rdflib.

Parsing never fetches remote resources: data is passed as a string with a fixed
public identifier, and Turtle has no import mechanism of its own.
"""

from dataclasses import dataclass

import rdflib
from rdflib.term import Literal, URIRef

from coverage_core.errors import TurtleSyntaxError
from coverage_core.spec import (
    AFF4_HASH,
    AFF4_ZIP_SEGMENT,
    AFF4_ZIP_VOLUME,
    AFF4L_ALTERNATES,
    DESCRIPTION_FILE,
    PRIMARY_METADATA,
    RDF_TYPE,
    HashAlgorithm,
)
from coverage_core.turtle import decode
from coverage_core.zipio import Container

PUBLIC_ID = "aff4://coverage-lab-relative-base/"


def parse_graph(data: bytes) -> rdflib.Graph:
    """Parse one Turtle member. Raises TurtleSyntaxError when rdflib rejects it."""
    text = decode(data)
    graph = rdflib.Graph()
    try:
        graph.parse(data=text, format="turtle", publicID=PUBLIC_ID)
    except Exception as error:  # rdflib raises several unrelated exception types
        raise TurtleSyntaxError(_first_line(str(error)), _line_of(str(error)), 1) from error
    return graph


def _first_line(message: str) -> str:
    return message.strip().splitlines()[0] if message.strip() else "not valid Turtle"


def _line_of(message: str) -> int:
    marker = "at line "
    if marker in message:
        digits = message.split(marker, 1)[1].split()[0].rstrip(":")
        if digits.isdigit():
            return int(digits)
    return 1


@dataclass(frozen=True, slots=True)
class RecordedDigest:
    subject: str
    algorithm: HashAlgorithm | None
    datatype: str
    value: str


def recorded_digests(graph: rdflib.Graph, subject: str) -> list[RecordedDigest]:
    """Every aff4:hash literal recorded for subject, in a stable order."""
    result: list[RecordedDigest] = []
    for obj in graph.objects(URIRef(subject), URIRef(AFF4_HASH)):
        if not isinstance(obj, Literal):
            continue
        datatype = str(obj.datatype) if obj.datatype is not None else ""
        algorithm = next((a for a in HashAlgorithm if a.datatype == datatype), None)
        result.append(RecordedDigest(subject, algorithm, datatype, str(obj).strip().lower()))
    return sorted(result, key=lambda d: (d.datatype, d.value))


def volume_arn(container: Container, primary: rdflib.Graph | None) -> str | None:
    """The ARN of the container's ZipVolume.

    Taken from the subject typed aff4:ZipVolume in the primary store, falling
    back to container.description (AFF4 Standard v1.0).
    """
    if primary is not None:
        volumes = sorted(
            str(subject)
            for subject in primary.subjects(URIRef(RDF_TYPE), URIRef(AFF4_ZIP_VOLUME))
            if isinstance(subject, URIRef)
        )
        if volumes:
            return volumes[0]
    description = container.data(DESCRIPTION_FILE)
    if description:
        text = description.decode("utf-8", errors="replace").strip().splitlines()
        if text and text[0].startswith("aff4://"):
            return text[0].strip()
    return None


def member_for_resource(volume: str | None, resource: str) -> str | None:
    """Map a resource name inside the volume to its ZIP member name (draft section 9)."""
    if volume is not None:
        prefix = volume.rstrip("/") + "/"
        if resource.startswith(prefix):
            return resource[len(prefix) :]
    return None


def resource_for_member(volume: str, member: str) -> str:
    return volume.rstrip("/") + "/" + member


def imports(primary: rdflib.Graph) -> list[str]:
    """Resources listed with aff4l:imports, under either namespace spelling."""
    found: set[str] = set()
    for namespace in AFF4L_ALTERNATES:
        for obj in primary.objects(None, URIRef(namespace + "imports")):
            if isinstance(obj, URIRef):
                found.add(str(obj))
    return sorted(found)


def zip_segments(graph: rdflib.Graph) -> list[str]:
    """ARNs of objects whose stream is stored as a ZIP segment (draft section 6.1)."""
    return sorted(
        str(subject)
        for subject in graph.subjects(URIRef(RDF_TYPE), URIRef(AFF4_ZIP_SEGMENT))
        if isinstance(subject, URIRef)
    )


def primary_subject(volume: str) -> str:
    """Resource name the hash file uses for the primary store."""
    return resource_for_member(volume, PRIMARY_METADATA)
