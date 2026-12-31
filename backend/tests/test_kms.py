from zaen_desk.config import get_settings
from zaen_desk.kms import AwsKms, LocalKms, get_kms, reset_kms


class FakeKms:
    def __init__(self) -> None:
        self.store: dict[bytes, bytes] = {}

    def encrypt(self, *, KeyId: str, Plaintext: bytes, EncryptionContext: dict) -> dict:
        blob = b"wrapped:" + Plaintext
        self.store[blob] = Plaintext
        assert KeyId == "alias/zaen-desk-staging"
        assert EncryptionContext["purpose"] == "zaen-desk-envelope"
        return {"CiphertextBlob": blob}

    def decrypt(self, *, CiphertextBlob: bytes, EncryptionContext: dict, KeyId: str) -> dict:
        assert EncryptionContext["purpose"] == "zaen-desk-envelope"
        return {"Plaintext": self.store[CiphertextBlob]}


def test_local_kms_roundtrip():
    kms = LocalKms(b"\x00" * 32)
    wrapped = kms.wrap(b"\x11" * 32)
    assert kms.unwrap(wrapped) == b"\x11" * 32


def test_aws_kms_roundtrip():
    kms = AwsKms("alias/zaen-desk-staging", client=FakeKms())
    wrapped = kms.wrap(b"\x22" * 32)
    assert wrapped.nonce == b""
    assert kms.unwrap(wrapped) == b"\x22" * 32


def test_get_kms_uses_local_without_key_id(monkeypatch):
    monkeypatch.delenv("KMS_KEY_ID", raising=False)
    get_settings.cache_clear()
    reset_kms()
    assert isinstance(get_kms(), LocalKms)
    reset_kms()
    get_settings.cache_clear()
