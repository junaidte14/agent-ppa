"""Password hashing, JWTs, opaque tokens, and API-key encryption."""
import hashlib, os, secrets
from datetime import datetime, timedelta, timezone
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

_password_hasher = PasswordHasher()

def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    if len(password) > 1024:
        raise ValueError("Password is too long.")
    return _password_hasher.hash(password)

def verify_password(password: str, encoded: str) -> bool:
    try:
        return _password_hasher.verify(encoded, password)
    except (VerifyMismatchError, VerificationError):
        return False

def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def new_opaque_token() -> str:
    return secrets.token_urlsafe(48)

def _jwt_secret() -> str:
    value=os.getenv("JWT_SECRET_KEY", "")
    if len(value) < 32:
        raise RuntimeError("JWT_SECRET_KEY must be configured with at least 32 characters.")
    return value

def create_access_token(user_id, role: str) -> str:
    now=datetime.now(timezone.utc)
    minutes=int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    return jwt.encode({"sub":str(user_id),"role":role,"type":"access","iat":now,"exp":now+timedelta(minutes=minutes)}, _jwt_secret(), algorithm=os.getenv("JWT_ALGORITHM","HS256"))

def decode_access_token(token: str) -> dict:
    payload=jwt.decode(token,_jwt_secret(),algorithms=[os.getenv("JWT_ALGORITHM","HS256")])
    if payload.get("type") != "access" or not payload.get("sub"):
        raise jwt.InvalidTokenError("Invalid access token.")
    return payload

def encrypt_secret(value: str) -> str:
    key=os.getenv("CREDENTIAL_ENCRYPTION_KEY", "")
    if not key: raise RuntimeError("CREDENTIAL_ENCRYPTION_KEY is not configured.")
    return Fernet(key.encode()).encrypt(value.encode()).decode()

def decrypt_secret(value: str) -> str:
    key=os.getenv("CREDENTIAL_ENCRYPTION_KEY", "")
    if not key: raise RuntimeError("CREDENTIAL_ENCRYPTION_KEY is not configured.")
    try: return Fernet(key.encode()).decrypt(value.encode()).decode()
    except (InvalidToken, ValueError) as exc: raise RuntimeError("Stored provider credential cannot be decrypted.") from exc
