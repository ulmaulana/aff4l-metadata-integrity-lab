"""Usernames, passwords and the stored password hash (PRD F1, ADR 0007).

Usernames have 3 to 32 characters from `a-z`, `0-9`, `_` and `-` and start
with a letter or digit. They are compared case-insensitively and stored
lower-case. A few names cannot be registered (`RESERVED_USERNAMES`), nor any
name starting with `github-` or `google-`: migration 0004 gave those names to
the accounts that signed in through OAuth before.

Passwords are normalized with NFKC and must then have 10 to 128 characters.
There are no composition rules; a password must not equal the username,
compared case-insensitively. The upper bound caps the hashing work one
request can cause.

The stored form is the PHC string of Argon2id from `cryptography`: 19,456 KiB
of memory, 2 iterations, 1 lane, a 16-byte random salt and a 32-byte output
(OWASP's minimum profile, which fits a Vercel function). `verify_password`
uses cryptography's verifier, which compares in constant time, and
`needs_rehash` reports a stored hash made with other parameters, so a
successful sign-in can upgrade it.

Nothing here logs, stores or returns a password; callers pass the normalized
password only to the hashing functions.
"""

import re
import secrets
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

USERNAME_MIN: Final = 3
USERNAME_MAX: Final = 32
_USERNAME: Final = re.compile(r"[a-z0-9][a-z0-9_-]{2,31}", re.ASCII | re.IGNORECASE)
USERNAME_SQL_PATTERN: Final = "^[a-z0-9][a-z0-9_-]{2,31}$"
"""The stored form as a PostgreSQL regular expression (lower-case only)."""

SYSTEM_USERNAME: Final = "demo"
"""The built-in account that owns the public demonstration run set."""

RESERVED_USERNAMES: Final = frozenset(
    {
        "admin",
        "administrator",
        "root",
        "system",
        "demo",
        "support",
        "api",
        "coverage",
        "examiner",
        SYSTEM_USERNAME,
    }
)
RESERVED_PREFIXES: Final = ("github-", "google-")

PASSWORD_MIN: Final = 10
PASSWORD_MAX: Final = 128
RAW_PASSWORD_LIMIT: Final = 4 * PASSWORD_MAX
"""Longest input that NFKC could still bring down to PASSWORD_MAX characters.

Composition merges at most four code points into one (the longest canonical
decomposition, U+1F82, has four), so a longer input always normalizes to more
than PASSWORD_MAX characters. It is refused before normalizing, which also
bounds the work of NFKC's expansion (up to 18 characters for one).
"""

DISPLAY_NAME_MAX: Final = 64
RAW_DISPLAY_NAME_LIMIT: Final = 4 * DISPLAY_NAME_MAX
"""Longest trimmed input that NFKC could still bring down to DISPLAY_NAME_MAX characters
(the reasoning of RAW_PASSWORD_LIMIT); a longer one is refused before normalizing."""
GENERATED_PASSWORD_BYTES: Final = 18
"""A generated password: 18 random bytes, 24 URL-safe characters."""


class CredentialProblem(StrEnum):
    """Why a username, password or display name was refused; the API's error codes."""

    USERNAME_INVALID = "username_invalid"
    USERNAME_RESERVED = "username_reserved"
    PASSWORD_TOO_SHORT = "password_too_short"  # noqa: S105  # an error code
    PASSWORD_TOO_LONG = "password_too_long"  # noqa: S105  # an error code
    PASSWORD_MATCHES_USERNAME = "password_matches_username"  # noqa: S105  # an error code
    DISPLAY_NAME_INVALID = "display_name_invalid"


class CredentialError(ValueError):
    """A refused username, password or display name. The message never holds the value."""

    def __init__(self, problem: CredentialProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


def canonical_username(raw: str) -> str | None:
    """The stored (lower-case) form of a username, or None when it breaks the rules.

    Only ASCII letters are lowered: Unicode case mapping could turn other
    characters into ASCII ones (the Kelvin sign into `k`).
    """
    candidate = raw.strip()
    if len(candidate) > USERNAME_MAX or not _USERNAME.fullmatch(candidate):
        return None
    return candidate.lower()


def is_reserved(username: str) -> bool:
    return username in RESERVED_USERNAMES or username.startswith(RESERVED_PREFIXES)


def new_username(raw: str) -> str:
    """The stored form of a username a new account may take; raises CredentialError."""
    username = canonical_username(raw)
    if username is None:
        raise CredentialError(CredentialProblem.USERNAME_INVALID)
    if is_reserved(username):
        raise CredentialError(CredentialProblem.USERNAME_RESERVED)
    return username


def new_password(raw: str, username: str) -> str:
    """The normalized form of a password an account may set; raises CredentialError."""
    if len(raw) > RAW_PASSWORD_LIMIT:
        raise CredentialError(CredentialProblem.PASSWORD_TOO_LONG)
    password = unicodedata.normalize("NFKC", raw)
    if len(password) < PASSWORD_MIN:
        raise CredentialError(CredentialProblem.PASSWORD_TOO_SHORT)
    if len(password) > PASSWORD_MAX:
        raise CredentialError(CredentialProblem.PASSWORD_TOO_LONG)
    if password.casefold() == username.casefold():
        raise CredentialError(CredentialProblem.PASSWORD_MATCHES_USERNAME)
    return password


def sign_in_password(raw: str) -> str | None:
    """The normalized form of a password given to sign in; None when none could be that long."""
    if len(raw) > RAW_PASSWORD_LIMIT:
        return None
    password = unicodedata.normalize("NFKC", raw)
    return password if len(password) <= PASSWORD_MAX else None


def display_name_for(raw: str | None, username: str) -> str:
    """The display name of a new account: NFKC, trimmed, the username when blank.

    Control, format, private-use and unassigned characters are refused, so a
    name cannot reorder or hide text where it is shown. Input too long to ever
    be allowed is refused before NFKC, whose cost grows with the input.
    """
    trimmed = (raw or "").strip()
    if len(trimmed) > RAW_DISPLAY_NAME_LIMIT:
        raise CredentialError(CredentialProblem.DISPLAY_NAME_INVALID)
    name = unicodedata.normalize("NFKC", trimmed).strip()
    if not name:
        return username
    if len(name) > DISPLAY_NAME_MAX or any(
        unicodedata.category(character).startswith("C") for character in name
    ):
        raise CredentialError(CredentialProblem.DISPLAY_NAME_INVALID)
    return name


@dataclass(frozen=True, slots=True)
class Argon2Profile:
    """Argon2id parameters; the defaults are OWASP's minimum profile."""

    memory_cost_kib: int = 19_456
    iterations: int = 2
    lanes: int = 1
    salt_bytes: int = 16
    hash_bytes: int = 32


CURRENT_PROFILE: Final = Argon2Profile()

_PHC: Final = re.compile(
    r"\$argon2id\$v=19\$m=(\d{1,10}),t=(\d{1,10}),p=(\d{1,10})"
    r"\$([A-Za-z0-9+/]{1,1024})\$([A-Za-z0-9+/]{1,1024})"
)


def hash_password(password: str, profile: Argon2Profile = CURRENT_PROFILE) -> str:
    """The PHC string of a normalized password, with a fresh random salt."""
    kdf = Argon2id(
        salt=secrets.token_bytes(profile.salt_bytes),
        length=profile.hash_bytes,
        iterations=profile.iterations,
        lanes=profile.lanes,
        memory_cost=profile.memory_cost_kib,
    )
    return str(kdf.derive_phc_encoded(password.encode("utf-8")))


def verify_password(password: str, stored: str) -> bool:
    """Whether a normalized password matches a stored PHC string (constant-time compare)."""
    try:
        Argon2id.verify_phc_encoded(password.encode("utf-8"), stored)
    except (InvalidKey, ValueError):  # a wrong password, or a malformed stored string
        return False
    return True


def check_password(password: str | None, stored: str | None) -> bool:
    """Whether the password matches, doing one Argon2id derivation either way.

    When there is no usable stored hash (an unknown, system, deleted or
    migrated account) or the password could never match (too long), a
    throwaway hash is computed instead, so the time taken does not tell
    whether the account exists.
    """
    if password is None or stored is None:
        hash_password(password or "")
        return False
    return verify_password(password, stored)


def _decoded_length(unpadded_base64: str) -> int:
    return len(unpadded_base64) * 3 // 4


def needs_rehash(stored: str, profile: Argon2Profile = CURRENT_PROFILE) -> bool:
    """Whether a stored PHC string was made with parameters other than the profile's."""
    match = _PHC.fullmatch(stored)
    if match is None:
        return True
    found = (
        int(match[1]),
        int(match[2]),
        int(match[3]),
        _decoded_length(match[4]),
        _decoded_length(match[5]),
    )
    wanted = (
        profile.memory_cost_kib,
        profile.iterations,
        profile.lanes,
        profile.salt_bytes,
        profile.hash_bytes,
    )
    return found != wanted


def generate_password() -> str:
    """A random password for an operator reset (24 URL-safe characters, 144 bits)."""
    return secrets.token_urlsafe(GENERATED_PASSWORD_BYTES)
