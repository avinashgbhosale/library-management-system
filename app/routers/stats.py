from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..db import get_db
from ..models import ROLE_MEMBER, Book, Loan, Reservation, User, local_now
from ..security import current_user, librarian
from ..services import loan_out

router = APIRouter(prefix="/api", tags=["stats"])


@router.get("/settings")
def get_settings(_: User = Depends(current_user)):
    return {
        "loan_days": settings.loan_days,
        "max_loans": settings.max_loans,
        "max_renewals": settings.max_renewals,
        "fine_per_day": settings.fine_per_day,
    }


@router.get("/stats")
def stats(_: User = Depends(librarian), db: Session = Depends(get_db)):
    now = local_now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    count = lambda *where: db.scalar(select(func.count()).where(*where))  # noqa: E731
    open_loans = count(Loan.returned_at.is_(None))
    top = db.execute(
        select(Book.id, Book.title, Book.author, func.count(Loan.id).label("n"))
        .join(Loan, Loan.book_id == Book.id)
        .group_by(Book.id)
        .order_by(func.count(Loan.id).desc(), Book.title)
        .limit(5)
    ).all()
    overdue = db.scalars(
        select(Loan)
        .options(joinedload(Loan.book), joinedload(Loan.user))
        .where(Loan.returned_at.is_(None), Loan.due_at < today)
        .order_by(Loan.due_at)
        .limit(10)
    )
    return {
        "titles": db.scalar(select(func.count()).select_from(Book)),
        "copies": db.scalar(select(func.coalesce(func.sum(Book.total_copies), 0))),
        "members": count(User.role == ROLE_MEMBER, User.active.is_(True)),
        "open_loans": open_loans,
        "overdue_loans": count(Loan.returned_at.is_(None), Loan.due_at < today),
        "active_reservations": count(Reservation.status == "active"),
        "unpaid_fines": db.scalar(
            select(func.coalesce(func.sum(Loan.fine), 0)).where(
                Loan.returned_at.is_not(None), Loan.fine_paid.is_(False)
            )
        ),
        "top_books": [
            {"id": r.id, "title": r.title, "author": r.author, "loans": r.n} for r in top
        ],
        "overdue": [loan_out(ln, now) for ln in overdue],
    }
