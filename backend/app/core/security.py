import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
from typing import Any, Dict, Optional, Tuple
import uuid

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from jose import jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ENCRYPTED_PREFIX = "enc:v1:"


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


get_password_hash = hash_password


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def hash_token(raw_token: str) -> str:
    """Return a deterministic SHA-256 hex digest for storing refresh/reset tokens safely."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_opaque_token(nbytes: int = 48) -> str:
    return secrets.token_urlsafe(nbytes)


def create_access_token(
    subject: str | Any,
    expires_delta: Optional[timedelta] = None,
    jti: Optional[str] = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode = {
        "exp": int(expire.timestamp()),
        "iat": int(now.timestamp()),
        "jti": jti or str(uuid.uuid4()),
        "sub": str(subject),
        "type": "access",
    }
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(
    subject: str | Any,
    session_id: Optional[str] = None,
    expires_delta: Optional[timedelta] = None,
    jti: Optional[str] = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS))
    to_encode: Dict[str, Any] = {
        "exp": int(expire.timestamp()),
        "iat": int(now.timestamp()),
        "jti": jti or str(uuid.uuid4()),
        "sub": str(subject),
        "type": "refresh",
    }
    if session_id:
        to_encode["sid"] = str(session_id)
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


def _get_fernet() -> Fernet:
    raw_key = getattr(settings, "INTEGRATION_ENCRYPTION_KEY", "") or ""
    if raw_key.strip():
        try:
            return Fernet(raw_key.strip().encode("utf-8"))
        except Exception:
            pass
    # Derive deterministic 32-byte URL-safe key from SECRET_KEY via HKDF
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"lifesync-integration-token-salt-v1",
        info=b"oauth-token-encryption",
    )
    derived = base64.urlsafe_b64encode(hkdf.derive(settings.SECRET_KEY.encode("utf-8")))
    return Fernet(derived)


def encrypt_secret(plaintext: Optional[str]) -> Optional[str]:
    if plaintext is None or plaintext == "":
        return plaintext
    if plaintext.startswith(ENCRYPTED_PREFIX):
        return plaintext
    token = _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")
    return f"{ENCRYPTED_PREFIX}{token}"


def decrypt_secret(ciphertext: Optional[str]) -> Optional[str]:
    if ciphertext is None or ciphertext == "":
        return ciphertext
    if not ciphertext.startswith(ENCRYPTED_PREFIX):
        # Legacy plaintext fallback during migration; re-save encrypted on next refresh
        return ciphertext
    raw = ciphertext[len(ENCRYPTED_PREFIX):]
    try:
        return _get_fernet().decrypt(raw.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def generate_pkce_pair() -> Tuple[str, str]:
    """Generate (code_verifier, code_challenge) using PKCE S256."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def sign_oauth_state(payload: Dict[str, Any], ttl_seconds: int = 600) -> str:
    """Create HMAC-SHA256 signed, expiring OAuth state token."""
    data = dict(payload)
    data["nonce"] = secrets.token_urlsafe(16)
    data["exp"] = int((datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).timestamp())
    body = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")).decode("ascii")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_oauth_state(state_token: str) -> Optional[Dict[str, Any]]:
    """Verify HMAC signature and expiration on an OAuth state token."""
    if not state_token or "." not in state_token:
        return None
    try:
        body, sig = state_token.rsplit(".", 1)
        expected = hmac.new(settings.SECRET_KEY.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        decoded = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
        exp = int(decoded.get("exp", 0))
        if datetime.now(timezone.utc).timestamp() > exp:
            return None
        return decoded
    except Exception:
        return None
