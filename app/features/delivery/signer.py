import hashlib
import hmac
import time


def compute_signature(secret: str, timestamp: str, raw_body: bytes | str) -> str:
    """Compute X-Signature header (`sha256=<hex>`) over `<timestamp>.<raw_body>`."""
    body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    signed_payload = f"{timestamp}.".encode() + body_bytes
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(
    secret: str,
    timestamp: str,
    raw_body: bytes | str,
    signature_header: str,
    *,
    max_age_seconds: int | None = 300,
    now: int | None = None,
) -> bool:
    """Verify X-Signature and optional timestamp freshness in constant time."""
    if not signature_header or not timestamp:
        return False

    if max_age_seconds is not None:
        try:
            ts = int(timestamp)
        except ValueError:
            return False
        current = int(time.time()) if now is None else now
        if abs(current - ts) > max_age_seconds:
            return False

    expected = compute_signature(secret, timestamp, raw_body)
    return hmac.compare_digest(expected, signature_header)

