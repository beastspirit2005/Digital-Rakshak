from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional
import logging
import time
import uuid
from jose import jwt
import bcrypt
from core.config import settings

logger = logging.getLogger(__name__)

# Bounded per-process JTI revocation fallback when Redis is unreachable in local dev/test.
_REVOKED_JTI_CACHE: Dict[str, float] = {}
_MAX_LOCAL_REVOKED = 10_000

def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not hashed_password or not plain_password:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))
    except Exception:
        return False

def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode('utf-8'), salt)
    return hashed.decode('utf-8')

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({
        "exp": expire,
        "iss": "digital-rakshak",
        "jti": to_encode.get("jti") or uuid.uuid4().hex,
    })
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def _prune_revoked_cache(now_ts: float) -> None:
    if len(_REVOKED_JTI_CACHE) <= _MAX_LOCAL_REVOKED:
        return
    expired_keys = [k for k, exp_ts in _REVOKED_JTI_CACHE.items() if exp_ts <= now_ts]
    for k in expired_keys:
        _REVOKED_JTI_CACHE.pop(k, None)


async def revoke_token_payload(payload: Optional[Dict[str, Any]]) -> bool:
    """Revokes an access token's `jti` in Redis (with bounded local cache backup)."""
    if not payload or not isinstance(payload, dict):
        return False
    jti = payload.get("jti")
    if not jti:
        return False

    now_ts = time.time()
    exp_raw = payload.get("exp")
    try:
        exp_ts = float(exp_raw) if exp_raw is not None else (now_ts + settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    except (TypeError, ValueError):
        exp_ts = now_ts + settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

    ttl_seconds = max(60, int(exp_ts - now_ts) + 60)
    _prune_revoked_cache(now_ts)
    _REVOKED_JTI_CACHE[str(jti)] = exp_ts

    try:
        from infrastructure.event_bus.redis_streams import event_bus

        r_client = await event_bus._get_redis()
        if r_client is not None:
            await r_client.set(f"dr:auth:revoked:{jti}", "1", ex=ttl_seconds)
    except Exception as exc:
        logger.debug("Redis token revocation fallback to local cache: %s", exc)
    return True


async def is_token_revoked(payload: Optional[Dict[str, Any]]) -> bool:
    """Checks whether a decoded JWT's `jti` has been revoked."""
    if not payload or not isinstance(payload, dict):
        return True
    jti = payload.get("jti")
    if not jti:
        return False

    now_ts = time.time()
    cached_exp = _REVOKED_JTI_CACHE.get(str(jti))
    if cached_exp is not None:
        if cached_exp > now_ts:
            return True
        _REVOKED_JTI_CACHE.pop(str(jti), None)

    try:
        from infrastructure.event_bus.redis_streams import event_bus

        r_client = await event_bus._get_redis()
        if r_client is not None:
            exists = await r_client.get(f"dr:auth:revoked:{jti}")
            if exists:
                _REVOKED_JTI_CACHE[str(jti)] = now_ts + 3600
                return True
    except Exception as exc:
        logger.debug("Redis revocation lookup skipped: %s", exc)
    return False

ACCEPTED_ALGORITHMS = ["HS256"]

def decode_access_token(token: str):
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=ACCEPTED_ALGORITHMS)
        # Enforce sovereign issuer claim verification
        token_iss = payload.get("iss")
        if token_iss != "digital-rakshak":
            return None
        return payload
    except jwt.JWTError as e:
        import logging
        logging.getLogger("uvicorn.error").warning(f"JWT Decode Error: {e} | Token: {token[:10]}...")
        return None
