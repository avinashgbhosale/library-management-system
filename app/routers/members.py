from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ROLE_LIBRARIAN, Reservation, User
from ..schemas import MemberOut, UserCreate, UserUpdate
from ..security import hash_password, librarian
from ..services import conflict, members_out, not_found, write_lock
from .books import _like

router = APIRouter(prefix="/api/members", tags=["members"])


def _email_taken(db: Session, email: str, user_id: int | None = None) -> bool:
    other = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    return other is not None and other.id != user_id


@router.get("", response_model=list[MemberOut])
def list_members(
    q: str = "",
    active: bool | None = None,
    limit: int = Query(200, ge=1, le=500),
    _: User = Depends(librarian),
    db: Session = Depends(get_db),
):
    stmt = select(User)
    if q.strip():
        like = _like(q.strip())
        stmt = stmt.where(
            or_(
                User.name.ilike(like, escape="\\"),
                User.email.ilike(like, escape="\\"),
                User.phone.ilike(like, escape="\\"),
            )
        )
    if active is not None:
        stmt = stmt.where(User.active.is_(active))
    users = list(db.scalars(stmt.order_by(func.lower(User.name), User.id).limit(limit)))
    return members_out(db, users)


@router.get("/{user_id}", response_model=MemberOut)
def get_member(user_id: int, _: User = Depends(librarian), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("Member")
    return members_out(db, [user])[0]


@router.post("", response_model=MemberOut, status_code=201)
def create_member(body: UserCreate, _: User = Depends(librarian), db: Session = Depends(get_db)):
    with write_lock:
        email = body.email.lower()
        if _email_taken(db, email):
            raise conflict("A member with this email already exists")
        user = User(
            name=body.name,
            email=email,
            phone=body.phone.strip(),
            role=body.role,
            password_hash=hash_password(body.password),
        )
        db.add(user)
        db.commit()
    return members_out(db, [user])[0]


@router.put("/{user_id}", response_model=MemberOut)
def update_member(
    user_id: int,
    body: UserUpdate,
    me: User = Depends(librarian),
    db: Session = Depends(get_db),
):
    with write_lock:
        user = db.get(User, user_id)
        if user is None:
            raise not_found("Member")
        data = body.model_dump(exclude_unset=True)
        if user.id == me.id and (
            data.get("active") is False or data.get("role", ROLE_LIBRARIAN) != ROLE_LIBRARIAN
        ):
            raise conflict("You cannot deactivate or demote your own account")
        if data.get("email"):
            data["email"] = data["email"].lower()
            if _email_taken(db, data["email"], user_id):
                raise conflict("A member with this email already exists")
        password = data.pop("password", None)
        if password:
            user.password_hash = hash_password(password)
        for key, value in data.items():
            if value is not None:
                setattr(user, key, value.strip() if isinstance(value, str) else value)
        if not user.active:
            db.execute(
                update(Reservation)
                .where(Reservation.user_id == user.id, Reservation.status == "active")
                .values(status="cancelled")
            )
        db.commit()
    return members_out(db, [user])[0]
