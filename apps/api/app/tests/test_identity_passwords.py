import pytest

from app.domain.identity.passwords import PasswordPolicyError, hash_password, verify_password


def test_scrypt_password_hash_round_trip_and_never_contains_plaintext():
    password = "Manufacturing-2026!"

    encoded = hash_password(password)

    assert encoded.startswith("scrypt$")
    assert password not in encoded
    assert verify_password(password, encoded) is True
    assert verify_password("wrong-password", encoded) is False


@pytest.mark.parametrize("encoded", ["", "plain-text", "scrypt$broken", "pbkdf2$1$2$3"])
def test_malformed_or_unknown_password_hash_fails_closed(encoded: str):
    assert verify_password("Manufacturing-2026!", encoded) is False


@pytest.mark.parametrize("password", ["short", " " * 12, "x" * 129])
def test_password_policy_rejects_unsafe_lengths(password: str):
    with pytest.raises(PasswordPolicyError):
        hash_password(password)
