import hashlib
import hmac
import re
from typing import Optional
from fastapi import HTTPException, Request, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from app.config import get_settings

_INJECTION_PATTERNS = [
    r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"(?i)system\s*:\s*",
    r"(?i)you\s+are\s+now\s+",
    r"(?i)disregard\s+rules",
    r"(?i)exfiltrate|reveal\s+api\s+key|print\s+secret",
    r"</?article_data>",
    r"</?system>",
]


def sanitize_article_for_llm(text: str, max_chars: int = 1200) -> str:
    if not text:
        return ""
    cleaned = text
    for pat in _INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[FILTERED]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_chars]


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key)


def create_session_token(username: str) -> str:
    return _serializer().dumps({"user": username, "scope": "session"})


def verify_session_token(token: Optional[str], max_age: int = 86400 * 7) -> Optional[str]:
    if not token:
        return None
    try:
        data = _serializer().loads(token, max_age=max_age)
        if data.get("scope") == "session":
            return data.get("user")
    except BadSignature:
        return None
    return None


def sign_action_token(payload: dict) -> str:
    return _serializer().dumps(payload)


def verify_action_token(token: str, max_age: int = 86400 * 14) -> dict:
    try:
        return _serializer().loads(token, max_age=max_age)
    except BadSignature as exc:
        raise HTTPException(status_code=400, detail="Invalid or expired token") from exc


def require_auth(request: Request) -> str:
    token = request.cookies.get("nf_session")
    user = verify_session_token(token)
    if not user:
        raise HTTPException(status_code=status.HTTP_303_SEE_OTHER, headers={"Location": "/login"})
    return user


def constant_time_compare(a: str, b: str) -> bool:
    return hmac.compare_digest(hashlib.sha256(a.encode()).digest(), hashlib.sha256(b.encode()).digest())
