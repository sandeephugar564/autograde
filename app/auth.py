import hashlib
import os
import secrets
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from fastapi import Request
from app.config import SECRET_KEY
from app.database import get_db

serializer = URLSafeTimedSerializer(SECRET_KEY)

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000).hex()
    return f"{salt}:{pw_hash}"

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, pw_hash = stored_hash.split(":")
        check_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000).hex()
        return secrets.compare_digest(pw_hash, check_hash)
    except Exception:
        return False

def create_session_token(user_id: int, role: str = "teacher") -> str:
    return serializer.dumps({"user_id": user_id, "role": role})

def decode_session_token(token: str, max_age: int = 86400 * 7) -> dict | None:
    try:
        data = serializer.loads(token, max_age=max_age)
        # Backwards compatibility with older tokens that stored "teacher_id"
        if "teacher_id" in data and "user_id" not in data:
            data["user_id"] = data["teacher_id"]
            data["role"] = "teacher"
        return data
    except (BadSignature, SignatureExpired, Exception):
        return None

def get_current_user(request: Request):
    token = request.cookies.get("session")
    if not token:
        return None
    session_data = decode_session_token(token)
    if not session_data or not session_data.get("user_id"):
        return None
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, email, role, institution, avatar_url, created_at FROM users WHERE id = ?", (session_data["user_id"],))
        user = cursor.fetchone()
        return user

def get_current_teacher(request: Request):
    user = get_current_user(request)
    if user and user["role"] == "teacher":
        return user
    return None

def get_current_student(request: Request):
    user = get_current_user(request)
    if user and user["role"] == "student":
        return user
    return None
