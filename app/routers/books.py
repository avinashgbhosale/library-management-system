from fastapi import APIRouter, Depends, Query
from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Book, Loan, Reservation, User
from ..schemas import BookCreate, BookOut, BookPage, BookUpdate
from ..security import current_user, librarian
from ..services import books_out, conflict, not_found, open_loan_counts, write_lock

router = APIRouter(prefix="/api", tags=["books"])


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/books", response_model=BookPage)
def list_books(
    q: str = "",
    category: str = "",
    available: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Book)
    if q.strip():
        like = _like(q.strip())
        isbn = q.replace("-", "").replace(" ", "")
        stmt = stmt.where(
            or_(
                Book.title.ilike(like, escape="\\"),
                Book.author.ilike(like, escape="\\"),
                Book.isbn.ilike(_like(isbn), escape="\\") if isbn else false(),
            )
        )
    if category:
        stmt = stmt.where(Book.category == category)
    if available:
        open_loans = (
            select(func.count())
            .where(Loan.book_id == Book.id, Loan.returned_at.is_(None))
            .scalar_subquery()
        )
        held = (
            select(func.count())
            .where(Reservation.book_id == Book.id, Reservation.status == "active")
            .scalar_subquery()
        )
        stmt = stmt.where(Book.total_copies > open_loans + held)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    books = list(
        db.scalars(
            stmt.order_by(func.lower(Book.title), Book.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return BookPage(items=books_out(db, books), total=total, page=page, page_size=page_size)


@router.get("/categories", response_model=list[str])
def categories(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return list(
        db.scalars(
            select(Book.category).where(Book.category != "").distinct().order_by(Book.category)
        )
    )


@router.get("/books/{book_id}", response_model=BookOut)
def get_book(book_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    book = db.get(Book, book_id)
    if book is None:
        raise not_found("Book")
    return books_out(db, [book])[0]


def _check_isbn(db: Session, isbn: str | None, book_id: int | None = None) -> None:
    if isbn:
        other = db.scalar(select(Book).where(Book.isbn == isbn))
        if other is not None and other.id != book_id:
            raise conflict(f"ISBN already used by “{other.title}”")


@router.post("/books", response_model=BookOut, status_code=201)
def create_book(body: BookCreate, _: User = Depends(librarian), db: Session = Depends(get_db)):
    with write_lock:
        _check_isbn(db, body.isbn)
        book = Book(**body.model_dump())
        db.add(book)
        db.commit()
    return books_out(db, [book])[0]


@router.put("/books/{book_id}", response_model=BookOut)
def update_book(
    book_id: int, body: BookUpdate, _: User = Depends(librarian), db: Session = Depends(get_db)
):
    with write_lock:
        book = db.get(Book, book_id)
        if book is None:
            raise not_found("Book")
        _check_isbn(db, body.isbn, book_id)
        on_loan = open_loan_counts(db, [book_id]).get(book_id, 0)
        if body.total_copies < on_loan:
            raise conflict(f"{on_loan} copies are on loan; total cannot be lower than that")
        for key, value in body.model_dump().items():
            setattr(book, key, value)
        db.commit()
    return books_out(db, [book])[0]


@router.delete("/books/{book_id}", status_code=204)
def delete_book(book_id: int, _: User = Depends(librarian), db: Session = Depends(get_db)):
    with write_lock:
        book = db.get(Book, book_id)
        if book is None:
            raise not_found("Book")
        if db.scalar(select(func.count()).where(Loan.book_id == book_id)):
            raise conflict(
                "This book has loan history and cannot be deleted; set its copies to 0 instead"
            )
        for r in db.scalars(select(Reservation).where(Reservation.book_id == book_id)):
            db.delete(r)
        db.delete(book)
        db.commit()
