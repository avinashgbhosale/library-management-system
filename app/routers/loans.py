from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from ..db import get_db
from ..models import ROLE_LIBRARIAN, Book, Loan, Reservation, User, local_now
from ..schemas import LoanCreate, LoanOut, ReservationCreate, ReservationOut
from ..security import current_user, librarian
from ..services import (
    conflict,
    issue_book,
    loan_out,
    not_found,
    renew_loan,
    reservation_out,
    reserve_book,
    return_book,
    write_lock,
)
from .books import _like

router = APIRouter(prefix="/api", tags=["loans"])


class LoanPage(BaseModel):
    items: list[LoanOut]
    total: int


@router.get("/loans", response_model=LoanPage)
def list_loans(
    status: Literal["", "open", "active", "overdue", "returned", "unpaid"] = "",
    user_id: int | None = None,
    book_id: int | None = None,
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    me: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    now = local_now()
    stmt = select(Loan).join(Loan.book).join(Loan.user)
    if me.role != ROLE_LIBRARIAN:
        stmt = stmt.where(Loan.user_id == me.id)
    elif user_id is not None:
        stmt = stmt.where(Loan.user_id == user_id)
    if book_id is not None:
        stmt = stmt.where(Loan.book_id == book_id)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if status == "open":
        stmt = stmt.where(Loan.returned_at.is_(None))
    elif status == "active":
        stmt = stmt.where(Loan.returned_at.is_(None), Loan.due_at >= today)
    elif status == "overdue":
        stmt = stmt.where(Loan.returned_at.is_(None), Loan.due_at < today)
    elif status == "returned":
        stmt = stmt.where(Loan.returned_at.is_not(None))
    elif status == "unpaid":
        stmt = stmt.where(Loan.returned_at.is_not(None), Loan.fine_paid.is_(False))
    if q.strip():
        like = _like(q.strip())
        stmt = stmt.where(
            or_(
                Book.title.ilike(like, escape="\\"),
                User.name.ilike(like, escape="\\"),
                User.email.ilike(like, escape="\\"),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    loans = db.scalars(
        stmt.options(joinedload(Loan.book), joinedload(Loan.user))
        .order_by(Loan.returned_at.is_not(None), Loan.due_at, Loan.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return LoanPage(items=[loan_out(ln, now) for ln in loans], total=total)


@router.post("/loans", response_model=LoanOut, status_code=201)
def issue(body: LoanCreate, _: User = Depends(librarian), db: Session = Depends(get_db)):
    return loan_out(issue_book(db, body.book_id, body.user_id, body.days))


@router.post("/loans/{loan_id}/return", response_model=LoanOut)
def give_back(loan_id: int, _: User = Depends(librarian), db: Session = Depends(get_db)):
    return loan_out(return_book(db, loan_id))


@router.post("/loans/{loan_id}/renew", response_model=LoanOut)
def renew(loan_id: int, me: User = Depends(current_user), db: Session = Depends(get_db)):
    loan = db.get(Loan, loan_id)
    if loan is None or (me.role != ROLE_LIBRARIAN and loan.user_id != me.id):
        raise not_found("Loan")
    return loan_out(renew_loan(db, loan))


@router.post("/loans/{loan_id}/pay-fine", response_model=LoanOut)
def pay_fine(loan_id: int, _: User = Depends(librarian), db: Session = Depends(get_db)):
    with write_lock:
        loan = db.get(Loan, loan_id)
        if loan is None:
            raise not_found("Loan")
        if loan.returned_at is None:
            raise conflict("Return the book before collecting the fine")
        if loan.fine_paid:
            raise conflict("No fine is due on this loan")
        loan.fine_paid = True
        db.commit()
    return loan_out(loan)


@router.get("/reservations", response_model=list[ReservationOut])
def list_reservations(
    status: Literal["", "active", "fulfilled", "cancelled"] = "active",
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    me: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Reservation).options(joinedload(Reservation.book), joinedload(Reservation.user))
    if me.role != ROLE_LIBRARIAN:
        stmt = stmt.where(Reservation.user_id == me.id)
    if status:
        stmt = stmt.where(Reservation.status == status)
    stmt = stmt.order_by(Reservation.created_at, Reservation.id)
    rows = db.scalars(stmt.limit(limit).offset(offset))
    return [reservation_out(db, r) for r in rows]


@router.post("/reservations", response_model=ReservationOut, status_code=201)
def reserve(
    body: ReservationCreate, me: User = Depends(current_user), db: Session = Depends(get_db)
):
    target = me
    if body.user_id is not None and body.user_id != me.id:
        if me.role != ROLE_LIBRARIAN:
            raise HTTPException(403, "You can only reserve books for yourself")
        target = db.get(User, body.user_id)
        if target is None:
            raise not_found("Member")
    return reservation_out(db, reserve_book(db, body.book_id, target))


@router.delete("/reservations/{reservation_id}", status_code=204)
def cancel_reservation(
    reservation_id: int, me: User = Depends(current_user), db: Session = Depends(get_db)
):
    with write_lock:
        r = db.get(Reservation, reservation_id)
        if r is None or (me.role != ROLE_LIBRARIAN and r.user_id != me.id):
            raise not_found("Reservation")
        if r.status != "active":
            raise conflict("This reservation is no longer active")
        r.status = "cancelled"
        db.commit()
