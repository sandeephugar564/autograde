import hashlib
import os
import secrets
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from fastapi import Request, HTTPException, status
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

def create_session_token(teacher_id: int) -> str:
    return serializer.dumps({"teacher_id": teacher_id})

def decode_session_token(token: str, max_age: int = 86400 * 7) -> int | None:
    try:
        data = serializer.loads(token, max_age=max_age)
        return data.get("teacher_id")
    except (BadSignature, SignatureExpired, Exception):
        return None

def get_current_teacher(request: Request):
    token = request.cookies.get("session")
    if not token:
        return None
    teacher_id = decode_session_token(token)
    if not teacher_id:
        return None
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, email, created_at FROM teachers WHERE id = ?", (teacher_id,))
        teacher = cursor.fetchone()
        return teacher
