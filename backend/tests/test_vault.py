from cryptography.fernet import Fernet

from app import vault


def test_credentials_are_encrypted_and_round_trip(monkeypatch):
    monkeypatch.setenv("ANTON_MASTER_KEY", Fernet.generate_key().decode("ascii"))
    secret = "not-a-real-password"
    encrypted = vault.encrypt_text(secret)

    assert encrypted != secret
    assert vault.decrypt_text(encrypted) == secret


def test_empty_credentials_remain_empty():
    assert vault.encrypt_text("") == ""
    assert vault.decrypt_text("") == ""
