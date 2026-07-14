import pytest

from novae_api.security.member_identity import derive_member_id


def test_member_id_is_stable_hmac_without_key_fragment() -> None:
    identity = derive_member_id("sk-secret-value", secret="server-secret")

    assert identity == derive_member_id("sk-secret-value", secret="server-secret")
    assert "sk-secret-value" not in identity
    assert identity.startswith("api:")


def test_member_id_changes_with_credential_and_server_secret() -> None:
    identity = derive_member_id("sk-first", secret="server-secret")

    assert identity != derive_member_id("sk-second", secret="server-secret")
    assert identity != derive_member_id("sk-first", secret="other-server-secret")


@pytest.mark.parametrize("credential,secret", [("", "server-secret"), ("sk-key", "")])
def test_member_id_rejects_blank_inputs(credential: str, secret: str) -> None:
    with pytest.raises(ValueError):
        derive_member_id(credential, secret=secret)
