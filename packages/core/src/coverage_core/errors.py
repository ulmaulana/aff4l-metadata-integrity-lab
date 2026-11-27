"""Exceptions raised by the core library."""

from enum import StrEnum


class CoverageError(Exception):
    """Base class for every error the core library raises on purpose."""


class RejectionReason(StrEnum):
    TOO_LARGE = "too_large"
    NOT_ZIP = "not_zip"
    TOO_MANY_MEMBERS = "too_many_members"
    UNCOMPRESSED_TOO_LARGE = "uncompressed_too_large"
    RATIO_TOO_HIGH = "ratio_too_high"
    UNSUPPORTED_COMPRESSION = "unsupported_compression"
    ENCRYPTED_MEMBER = "encrypted_member"
    TURTLE_TOO_LARGE = "turtle_too_large"
    DUPLICATE_MEMBER = "duplicate_member"
    CORRUPT_MEMBER = "corrupt_member"


class ContainerRejected(CoverageError):
    """The bytes are not accepted as a container under the upload limits."""

    def __init__(self, reason: RejectionReason, detail: str) -> None:
        super().__init__(f"{reason.value}: {detail}")
        self.reason = reason
        self.detail = detail


class TurtleSyntaxError(CoverageError):
    """The text is not Turtle the editing tokenizer can follow."""

    def __init__(self, message: str, line: int, column: int) -> None:
        super().__init__(f"{message} (line {line}, column {column})")
        self.line = line
        self.column = column


class MutationError(CoverageError):
    """A mutation cannot be prepared or applied to this source container."""


class MutationNotApplicable(MutationError):
    """The source container lacks the element the mutation changes."""


class SigningError(CoverageError):
    """Signing material is unusable (key and certificate disagree, bad PEM, ...)."""


class OpenSSLUnavailable(CoverageError):
    """The OpenSSL command line cannot be found or started."""
