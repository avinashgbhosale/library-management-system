import base64
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import ROLE_LIBRARIAN, User

_bearer = HTTPBearer(auto_error=False)


def _prehash(password: str) -> bytes:
    # bcrypt reads at most 72 bytes; hashing first makes every byte of the password count.
    return base64.b64encode(hashlib.sha256(password.encode()).digest())


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_prehash(password), hashed.encode())
    except ValueError:
        return False


def _password_stamp(user: User) -> str:
    """Changes whenever the password does, so older tokens stop working."""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def create_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=settings.token_hours)
    claims = {"sub": str(user.id), "exp": exp, "pwd": _password_stamp(user)}
    return jwt.encode(claims, settings.secret_key, algorithm="HS256")


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Not signed in", {"WWW-Authenticate": "Bearer"}
    )
    if creds is None:
        raise unauthorized
    try:
        payload = jwt.decode(creds.credentials, settings.secret_key, algorithms=["HS256"])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized from None
    user = db.get(User, user_id)
    if user is None or not user.active:
        raise unauthorized
    if not hmac.compare_digest(str(payload.get("pwd", "")), _password_stamp(user)):
        raise unauthorized
    return user


def librarian(user: User = Depends(current_user)) -> User:
    if user.role != ROLE_LIBRARIAN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Librarian access required")
    return user
