"""Lending rules shared by the API routes."""

import threading
from datetime import datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .models import Book, Loan, Reservation, User, local_now
from .schemas import BookOut, LoanOut, MemberOut, ReservationOut

# SQLite has one writer; this keeps check-then-write lending rules atomic in-process.
write_lock = threading.Lock()


def conflict(msg: str) -> HTTPException:
    return HTTPException(409, msg)


def not_found(what: str) -> HTTPException:
    return HTTPException(404, f"{what} not found")


def due_date(start: datetime, days: int) -> datetime:
    return datetime.combine((start + timedelta(days=days)).date(), time(23, 59, 59))


def days_overdue(loan: Loan, now: datetime | None = None) -> int:
    ref = loan.returned_at or now or local_now()
    return max(0, (ref.date() - loan.due_at.date()).days)


def open_loan_counts(db: Session, book_ids: list[int]) -> dict[int, int]:
    if not book_ids:
        return {}
    rows = db.execute(
        select(Loan.book_id, func.count())
        .where(Loan.book_id.in_(book_ids), Loan.returned_at.is_(None))
        .group_by(Loan.book_id)
    )
    return dict(rows.all())


def reservation_counts(db: Session, book_ids: list[int]) -> dict[int, int]:
    if not book_ids:
        return {}
    rows = db.execute(
        select(Reservation.book_id, func.count())
        .where(Reservation.book_id.in_(book_ids), Reservation.status == "active")
        .group_by(Reservation.book_id)
    )
    return dict(rows.all())


def books_out(db: Session, books: list[Book]) -> list[BookOut]:
    ids = [b.id for b in books]
    loans, queue = open_loan_counts(db, ids), reservation_counts(db, ids)
    out = []
    for b in books:
        item = BookOut.model_validate(b)
        item.available_copies = max(0, b.total_copies - loans.get(b.id, 0))
        item.reservations = queue.get(b.id, 0)
        out.append(item)
    return out


def available_copies(db: Session, book: Book) -> int:
    return max(0, book.total_copies - open_loan_counts(db, [book.id]).get(book.id, 0))


def queue_for(db: Session, book_id: int) -> list[Reservation]:
    return list(
        db.scalars(
            select(Reservation)
            .where(Reservation.book_id == book_id, Reservation.status == "active")
            .order_by(Reservation.created_at, Reservation.id)
        )
    )


def loan_out(loan: Loan, now: datetime | None = None) -> LoanOut:
    late = days_overdue(loan, now)
    if loan.returned_at is not None:
        status, fine = "returned", loan.fine
    else:
        status, fine = ("overdue" if late else "active"), late * settings.fine_per_day
    return LoanOut(
        id=loan.id,
        book_id=loan.book_id,
        book_title=loan.book.title,
        book_author=loan.book.author,
        user_id=loan.user_id,
        user_name=loan.user.name,
        user_email=loan.user.email,
        issued_at=loan.issued_at,
        due_at=loan.due_at,
        returned_at=loan.returned_at,
        renewals=loan.renewals,
        status=status,
        days_overdue=late,
        fine=fine,
        fine_paid=loan.fine_paid,
    )


def reservation_out(db: Session, r: Reservation) -> ReservationOut:
    position, ready = None, False
    if r.status == "active":
        ids = [q.id for q in queue_for(db, r.book_id)]
        position = ids.index(r.id) + 1
        ready = position <= available_copies(db, r.book)
    return ReservationOut(
        id=r.id,
        book_id=r.book_id,
        book_title=r.book.title,
        user_id=r.user_id,
        user_name=r.user.name,
        created_at=r.created_at,
        status=r.status,
        position=position,
        ready=ready,
    )


def unpaid_fines(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.coalesce(func.sum(Loan.fine), 0)).where(
            Loan.user_id == user_id, Loan.returned_at.is_not(None), Loan.fine_paid.is_(False)
        )
    )


def members_out(db: Session, users: list[User]) -> list[MemberOut]:
    ids = [u.id for u in users]
    active, fines = {}, {}
    if ids:
        active = dict(
            db.execute(
                select(Loan.user_id, func.count())
                .where(Loan.user_id.in_(ids), Loan.returned_at.is_(None))
                .group_by(Loan.user_id)
            ).all()
        )
        fines = dict(
            db.execute(
                select(Loan.user_id, func.sum(Loan.fine))
                .where(
                    Loan.user_id.in_(ids),
                    Loan.returned_at.is_not(None),
                    Loan.fine_paid.is_(False),
                )
                .group_by(Loan.user_id)
            ).all()
        )
    out = []
    for u in users:
        item = MemberOut.model_validate(u)
        item.active_loans = active.get(u.id, 0)
        item.unpaid_fines = fines.get(u.id, 0) or 0
        out.append(item)
    return out


def issue_book(db: Session, book_id: int, user_id: int, days: int | None = None) -> Loan:
    with write_lock:
        book = db.get(Book, book_id)
        if book is None:
            raise not_found("Book")
        user = db.get(User, user_id)
        if user is None:
            raise not_found("Member")
        if not user.active:
            raise conflict("This member is deactivated")
        open_loans = list(
            db.scalars(select(Loan).where(Loan.user_id == user_id, Loan.returned_at.is_(None)))
        )
        if any(ln.book_id == book_id for ln in open_loans):
            raise conflict("This member already has a copy of this book")
        if len(open_loans) >= settings.max_loans:
            raise conflict(f"Loan limit reached ({settings.max_loans} books)")
        owed = unpaid_fines(db, user_id)
        if owed:
            raise conflict(f"Member has unpaid fines of {owed}; collect them first")

        available = available_copies(db, book)
        queue = queue_for(db, book_id)
        mine = next((r for r in queue if r.user_id == user_id), None)
        if available <= 0:
            raise conflict("No copies available")
        if mine is not None:
            if queue.index(mine) + 1 > available:
                raise conflict("Copies are held for members earlier in the reservation queue")
            mine.status = "fulfilled"
        elif available <= len(queue):
            raise conflict("Available copies are held for members who reserved this book")

        now = local_now()
        loan = Loan(
            book_id=book_id,
            user_id=user_id,
            issued_at=now,
            due_at=due_date(now, days or settings.loan_days),
        )
        db.add(loan)
        db.commit()
        db.refresh(loan)
        return loan


def return_book(db: Session, loan_id: int) -> Loan:
    with write_lock:
        loan = db.get(Loan, loan_id)
        if loan is None:
            raise not_found("Loan")
        if loan.returned_at is not None:
            raise conflict("This book was already returned")
        loan.returned_at = local_now()
        loan.fine = days_overdue(loan) * settings.fine_per_day
        loan.fine_paid = loan.fine == 0
        db.commit()
        return loan


def renew_loan(db: Session, loan: Loan) -> Loan:
    with write_lock:
        db.refresh(loan)
        if loan.returned_at is not None:
            raise conflict("This book was already returned")
        if days_overdue(loan):
            raise conflict("Overdue loans cannot be renewed; return the book first")
        if loan.renewals >= settings.max_renewals:
            raise conflict(f"Renewal limit reached ({settings.max_renewals})")
        if queue_for(db, loan.book_id):
            raise conflict("Another member has reserved this book")
        loan.due_at = due_date(loan.due_at, settings.loan_days)
        loan.renewals += 1
        db.commit()
        return loan


def reserve_book(db: Session, book_id: int, user: User) -> Reservation:
    with write_lock:
        book = db.get(Book, book_id)
        if book is None:
            raise not_found("Book")
        if not user.active:
            raise conflict("This member is deactivated")
        queue = queue_for(db, book_id)
        if any(r.user_id == user.id for r in queue):
            raise conflict("This book is already reserved by this member")
        holding = db.scalar(
            select(Loan.id).where(
                Loan.book_id == book_id, Loan.user_id == user.id, Loan.returned_at.is_(None)
            )
        )
        if holding:
            raise conflict("This member already has a copy of this book")
        if available_copies(db, book) > len(queue):
            raise conflict("A copy is available now; borrow it instead of reserving")
        r = Reservation(book_id=book_id, user_id=user.id)
        db.add(r)
        db.commit()
        db.refresh(r)
        return r
