from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import throttle
from ..db import get_db
from ..models import User
from ..schemas import LoginIn, PasswordChange, TokenOut, UserOut
from ..security import create_token, current_user, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    if user is None or not user.active:
        raise HTTPException(401, "Wrong email or password")
    wait = throttle.start_attempt(user.id)
    if wait:
        raise HTTPException(
            429,
            f"Too many failed sign-in attempts. Try again in {wait // 60 + 1} minutes.",
            headers={"Retry-After": str(wait)},
        )
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    throttle.clear(user.id)
    return TokenOut(access_token=create_token(user), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.post("/change-password", response_model=TokenOut)
def change_password(
    body: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    user = db.get(User, user.id)
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return TokenOut(access_token=create_token(user), user=UserOut.model_validate(user))
