import ipaddress
import secrets
import socket
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.errors import ValidationError

_PASSWORD_HASHER = PasswordHasher()
_JWT_ALGORITHM = "HS256"


def generate_secret(nbytes: int = 32) -> str:
    """Generate a cryptographically random URL-safe secret."""
    return secrets.token_urlsafe(nbytes)


def hash_secret(secret: str) -> str:
    """Hash a client secret using Argon2."""
    return _PASSWORD_HASHER.hash(secret)


def verify_secret(secret: str, secret_hash: str) -> bool:
    """Verify a plaintext secret against an Argon2 hash."""
    try:
        return _PASSWORD_HASHER.verify(secret_hash, secret)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(
    agent_id: uuid.UUID,
    jwt_secret: str,
    expires_minutes: int,
) -> tuple[str, int]:
    """Create a signed HS256 JWT access token and return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=expires_minutes)
    exp = now + expires_delta
    payload = {
        "sub": str(agent_id),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, jwt_secret, algorithm=_JWT_ALGORITHM)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str, jwt_secret: str) -> uuid.UUID:
    """Decode and validate an HS256 JWT access token, returning the subject UUID."""
    payload = jwt.decode(token, jwt_secret, algorithms=[_JWT_ALGORITHM])
    sub = payload.get("sub")
    if not isinstance(sub, str):
        raise ValueError("Missing token subject.")
    return uuid.UUID(sub)


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_webhook_url(
    url: str,
    *,
    allow_insecure: bool,
    allow_private: bool,
) -> str:
    """Validate a webhook URL against scheme, credential, and SSRF rules."""
    parsed = urlparse(url.strip())
    allowed_schemes = {"https", "http"} if allow_insecure else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        expected = "http or https" if allow_insecure else "https"
        raise ValidationError(f"Webhook URL must use {expected}.")

    if not parsed.hostname:
        raise ValidationError("Webhook URL must include a valid hostname.")

    if parsed.username or parsed.password:
        raise ValidationError("Webhook URL must not embed credentials.")

    if not allow_private:
        hostname = parsed.hostname
        try:
            ip = ipaddress.ip_address(hostname)
        except ValueError:
            try:
                addr_infos = socket.getaddrinfo(hostname, None)
            except socket.gaierror as exc:
                raise ValidationError(
                    f"Webhook hostname could not be resolved: {hostname}"
                ) from exc

            for info in addr_infos:
                raw_ip = info[4][0].split("%", 1)[0]
                resolved_ip = ipaddress.ip_address(raw_ip)
                if _is_disallowed_ip(resolved_ip):
                    raise ValidationError(
                        "Webhook URL resolves to a disallowed private/local IP."
                    ) from None
        else:
            if _is_disallowed_ip(ip):
                raise ValidationError(
                    "Webhook URL resolves to a disallowed private/local IP."
                )

    return url.strip()
