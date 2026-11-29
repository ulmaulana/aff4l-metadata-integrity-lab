"""Username and password rules and the Argon2id password hash (coverage_db.credentials)."""

import time
import unicodedata

import pytest

from coverage_db import credentials
from coverage_db.credentials import (
    CURRENT_PROFILE,
    Argon2Profile,
    CredentialError,
    CredentialProblem,
)

PASSWORD = "correct horse battery"  # a fixture, not a secret
CHEAP = Argon2Profile(memory_cost_kib=8192, iterations=1)


def test_a_hash_is_a_phc_string_with_the_owasp_profile_and_a_fresh_salt() -> None:
    first = credentials.hash_password(PASSWORD)
    second = credentials.hash_password(PASSWORD)
    assert first.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert PASSWORD not in first
    assert first != second  # a new 16-byte salt each time
    salt, digest = first.split("$")[4:]
    assert len(salt) == 22  # 16 bytes, unpadded base64
    assert len(digest) == 43  # 32 bytes
    assert Argon2Profile(19_456, 2, 1, 16, 32) == CURRENT_PROFILE


def test_the_right_password_verifies_and_a_wrong_one_does_not() -> None:
    stored = credentials.hash_password(PASSWORD)
    assert credentials.verify_password(PASSWORD, stored)
    assert not credentials.verify_password(PASSWORD + " ", stored)
    assert not credentials.verify_password(PASSWORD.upper(), stored)
    assert not credentials.verify_password("", stored)


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "not a phc string",
        "$argon2i$v=19$m=19456,t=2,p=1$c2FsdHNhbHRzYWx0c2FsdA$aGFzaGhhc2hoYXNoaGFzaGhhc2hoYXNoaGFzaGhhc2g",
        "$argon2id$v=19$m=8,t=1,p=1$AAAA$BBBB",
    ],
)
def test_a_malformed_stored_hash_never_verifies(stored: str) -> None:
    assert not credentials.verify_password(PASSWORD, stored)
    assert credentials.needs_rehash(stored)


def test_a_hash_with_other_parameters_needs_a_rehash() -> None:
    assert not credentials.needs_rehash(credentials.hash_password(PASSWORD))
    old = credentials.hash_password(PASSWORD, CHEAP)
    assert credentials.verify_password(PASSWORD, old)  # still verifies with its own parameters
    assert credentials.needs_rehash(old)
    for profile in (
        Argon2Profile(lanes=2),
        Argon2Profile(salt_bytes=32),
        Argon2Profile(hash_bytes=64),
    ):
        assert credentials.needs_rehash(credentials.hash_password(PASSWORD, profile))


def test_check_password_does_one_derivation_with_or_without_a_stored_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored = credentials.hash_password(PASSWORD)
    calls: list[str] = []
    real_hash, real_verify = credentials.hash_password, credentials.verify_password

    def counted_hash(password: str, profile: Argon2Profile = CURRENT_PROFILE) -> str:
        calls.append("hash")
        return real_hash(password, profile)

    def counted_verify(password: str, phc: str) -> bool:
        calls.append("verify")
        return real_verify(password, phc)

    monkeypatch.setattr(credentials, "hash_password", counted_hash)
    monkeypatch.setattr(credentials, "verify_password", counted_verify)
    assert credentials.check_password(PASSWORD, stored)
    assert not credentials.check_password(PASSWORD, None)
    assert not credentials.check_password(None, stored)
    assert calls == ["verify", "hash", "hash"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ada", "ada"),
        ("Ada_Lovelace-1815", "ada_lovelace-1815"),
        ("  ada  ", "ada"),
        ("0xff", "0xff"),
        ("a" * 32, "a" * 32),
        ("ab", None),
        ("a" * 33, None),
        ("_ada", None),
        ("-ada", None),
        ("ada.lovelace", None),
        ("ada lovelace", None),
        ("\u00e1da", None),
        ("\u212aelvin", None),  # str.lower() would make it ASCII "kelvin"
        ("\uff41\uff44\uff41", None),  # fullwidth letters are not normalized into a name
        ("", None),
    ],
)
def test_usernames_follow_the_rules_and_are_stored_lower_case(
    raw: str, expected: str | None
) -> None:
    assert credentials.canonical_username(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "admin",
        "Administrator",
        "ROOT",
        "system",
        "demo",
        "support",
        "api",
        "coverage",
        "examiner",
        "github-12345",
        "Google-abc",
    ],
)
def test_reserved_usernames_cannot_be_registered(raw: str) -> None:
    with pytest.raises(CredentialError) as raised:
        credentials.new_username(raw)
    assert raised.value.problem is CredentialProblem.USERNAME_RESERVED
    assert raw not in str(raised.value)


def test_the_system_account_name_is_reserved() -> None:
    assert credentials.is_reserved(credentials.SYSTEM_USERNAME)
    assert not credentials.is_reserved("github")  # only the prefix with its dash
    assert credentials.new_username("Githubber") == "githubber"


def test_passwords_are_normalized_with_nfkc_before_the_length_rules() -> None:
    assert credentials.new_password("\uff41" * 10, "ada") == "a" * 10
    composed = "e\u0301" * 10  # twenty code points, ten characters after NFKC
    assert credentials.new_password(composed, "ada") == "\u00e9" * 10
    assert credentials.sign_in_password("\ufb03" * 4) == "ffi" * 4
    with pytest.raises(CredentialError) as raised:
        credentials.new_password("\ufb03" * 3, "ada")  # nine characters
    assert raised.value.problem is CredentialProblem.PASSWORD_TOO_SHORT


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ("", CredentialProblem.PASSWORD_TOO_SHORT),
        ("x" * 9, CredentialProblem.PASSWORD_TOO_SHORT),
        ("x" * 129, CredentialProblem.PASSWORD_TOO_LONG),
        ("\ufdfa" * 8, CredentialProblem.PASSWORD_TOO_LONG),  # 8 characters, 144 after NFKC
        ("x" * 100_000, CredentialProblem.PASSWORD_TOO_LONG),
        ("Lovelace-Ada", CredentialProblem.PASSWORD_MATCHES_USERNAME),
    ],
)
def test_password_rules(raw: str, problem: CredentialProblem) -> None:
    with pytest.raises(CredentialError) as raised:
        credentials.new_password(raw, "lovelace-ada")
    assert raised.value.problem is problem


def test_password_bounds_and_no_composition_rules() -> None:
    assert credentials.new_password("x" * 10, "ada") == "x" * 10
    assert credentials.new_password("x" * 128, "ada") == "x" * 128
    assert credentials.new_password("aaaaaaaaaa", "ada") == "aaaaaaaaaa"  # no character classes
    assert credentials.sign_in_password("x" * 129) is None
    assert credentials.sign_in_password("x" * 100_000) is None


def test_no_input_that_could_normalize_to_an_allowed_length_is_cut_off_early() -> None:
    longest = max(len(unicodedata.normalize("NFD", chr(code))) for code in range(0x110000))
    assert longest == 4  # so NFKC shrinks a string at most fourfold
    assert longest * credentials.PASSWORD_MAX == credentials.RAW_PASSWORD_LIMIT
    # 512 code points can still compose to 128 characters and are accepted.
    accepted = credentials.new_password("\u03b1\u0313\u0300\u0345" * 128, "ada")
    assert accepted == "\u1f82" * 128


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "ada"),
        ("", "ada"),
        ("   ", "ada"),
        (" Ada Lovelace ", "Ada Lovelace"),
        ("\uff21da", "Ada"),
        ("Ad\u00e1 L\u00f6velace", "Ad\u00e1 L\u00f6velace"),
    ],
)
def test_display_names_default_to_the_username(raw: str | None, expected: str) -> None:
    assert credentials.display_name_for(raw, "ada") == expected


@pytest.mark.parametrize("raw", ["x" * 65, "Ada\u202e", "Ada\u200b", "Ada\nLovelace", "Ada\x00"])
def test_display_names_refuse_hidden_and_overlong_text(raw: str) -> None:
    with pytest.raises(CredentialError) as raised:
        credentials.display_name_for(raw, "ada")
    assert raised.value.problem is CredentialProblem.DISPLAY_NAME_INVALID


def test_generated_passwords_meet_the_rules() -> None:
    generated = {credentials.generate_password() for _ in range(20)}
    assert len(generated) == 20
    for password in generated:
        assert len(password) == 24
        assert credentials.new_password(password, "ada") == password


@pytest.mark.parametrize(
    "raw",
    [
        chr(0xFDFA) * 350_000,  # each expands to 18 characters under NFKC
        (chr(0x0301) + "a") * 300_000,  # alternating combining marks
    ],
)
def test_an_overlong_display_name_is_refused_before_normalizing(raw: str) -> None:
    started = time.perf_counter()
    with pytest.raises(CredentialError) as raised:
        credentials.display_name_for(raw, "ada")
    assert raised.value.problem is CredentialProblem.DISPLAY_NAME_INVALID
    assert time.perf_counter() - started < 0.1


def test_the_display_name_bound_still_admits_input_that_composes_to_64_characters() -> None:
    composing = chr(0x03B1) + chr(0x0313) + chr(0x0300) + chr(0x0345)  # one character after NFKC
    assert credentials.RAW_DISPLAY_NAME_LIMIT == 4 * credentials.DISPLAY_NAME_MAX
    padded = "   " + composing * 64 + "   "  # surrounding spaces do not count
    assert credentials.display_name_for(padded, "ada") == chr(0x1F82) * 64
    with pytest.raises(CredentialError):
        credentials.display_name_for(composing * 64 + "a", "ada")  # 257 code points
