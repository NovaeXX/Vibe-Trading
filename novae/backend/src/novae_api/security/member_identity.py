import hashlib
import hmac


def derive_member_id(api_key: str, *, secret: str) -> str:
    if not api_key.strip() or not secret.strip():
        raise ValueError("credential and identity secret are required")
    digest = hmac.new(
        secret.encode("utf-8"),
        api_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"api:{digest[:32]}"
