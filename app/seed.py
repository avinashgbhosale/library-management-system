"""Fill an empty database with demo data: python -m app.seed"""

from datetime import timedelta

from sqlalchemy import select

from . import db as database
from .config import settings
from .models import ROLE_LIBRARIAN, Book, Loan, Reservation, User, local_now
from .security import hash_password
from .services import due_date

DEMO_PASSWORD = "demo1234"

BOOKS = [
    ("Malgudi Days", "R. K. Narayan", "9780143039655", "Fiction", 1943, 3),
    ("The God of Small Things", "Arundhati Roy", "9780679457312", "Fiction", 1997, 2),
    ("Midnight's Children", "Salman Rushdie", "9780224018234", "Fiction", 1981, 2),
    ("A Suitable Boy", "Vikram Seth", "9780060786526", "Fiction", 1993, 1),
    ("The White Tiger", "Aravind Adiga", "9781416562603", "Fiction", 2008, 2),
    ("Train to Pakistan", "Khushwant Singh", "9780143065883", "Fiction", 1956, 1),
    ("The Guide", "R. K. Narayan", "9780143039648", "Fiction", 1958, 2),
    ("Wings of Fire", "A. P. J. Abdul Kalam", "9788173711466", "Biography", 1999, 4),
    (
        "The Story of My Experiments with Truth",
        "M. K. Gandhi",
        "9780807059098",
        "Biography",
        1927,
        2,
    ),
    ("Playing It My Way", "Sachin Tendulkar", "9781473605206", "Biography", 2014, 1),
    ("The Discovery of India", "Jawaharlal Nehru", "9780143031031", "History", 1946, 2),
    ("India After Gandhi", "Ramachandra Guha", "9780060958589", "History", 2007, 2),
    ("Sapiens", "Yuval Noah Harari", "9780062316097", "History", 2011, 3),
    ("A Brief History of Time", "Stephen Hawking", "9780553380163", "Science", 1988, 2),
    ("Cosmos", "Carl Sagan", "9780345539434", "Science", 1980, 1),
    ("The Selfish Gene", "Richard Dawkins", "9780199291151", "Science", 1976, 1),
    ("Clean Code", "Robert C. Martin", "9780132350884", "Technology", 2008, 2),
    (
        "The Pragmatic Programmer",
        "Andrew Hunt, David Thomas",
        "9780135957059",
        "Technology",
        2019,
        2,
    ),
    ("Fluent Python", "Luciano Ramalho", "9781492056355", "Technology", 2022, 1),
    (
        "Introduction to Algorithms",
        "Cormen, Leiserson, Rivest, Stein",
        "9780262046305",
        "Technology",
        2022,
        1,
    ),
    ("Panchatantra", "Vishnu Sharma", "9780140455205", "Children", None, 3),
    ("The Jungle Book", "Rudyard Kipling", "9780141325293", "Children", 1894, 2),
    ("Gitanjali", "Rabindranath Tagore", "9780684839349", "Poetry", 1910, 2),
    ("The Argumentative Indian", "Amartya Sen", "9780312426026", "Essays", 2005, 1),
]

MEMBERS = [
    ("Asha Kulkarni", "asha@demo.lib", "98200 11111"),
    ("Ravi Deshmukh", "ravi@demo.lib", "98200 22222"),
    ("Meera Iyer", "meera@demo.lib", "98200 33333"),
    ("Imran Shaikh", "imran@demo.lib", "98200 44444"),
    ("Sneha Patil", "sneha@demo.lib", ""),
]


def seed() -> bool:
    database.Base.metadata.create_all(database.engine)
    with database.SessionLocal() as s:
        if s.scalar(select(Book.id).limit(1)):
            return False
        pw = hash_password(DEMO_PASSWORD)
        if not s.scalar(select(User.id).where(User.email == "librarian@demo.lib")):
            s.add(
                User(
                    name="Demo Librarian",
                    email="librarian@demo.lib",
                    role=ROLE_LIBRARIAN,
                    password_hash=pw,
                )
            )
        members = [User(name=n, email=e, phone=p, password_hash=pw) for n, e, p in MEMBERS]
        books = [
            Book(
                title=t,
                author=a,
                isbn=i,
                category=c,
                year=y,
                total_copies=n,
                shelf=f"{c[:3].upper()}-{k % 6 + 1}",
            )
            for k, (t, a, i, c, y, n) in enumerate(BOOKS)
        ]
        s.add_all(members + books)
        s.flush()

        now = local_now()

        def loan(book, member, issued_days_ago, returned_days_ago=None, paid=True):
            issued = now - timedelta(days=issued_days_ago)
            ln = Loan(
                book_id=books[book].id,
                user_id=members[member].id,
                issued_at=issued,
                due_at=due_date(issued, settings.loan_days),
            )
            if returned_days_ago is not None:
                ln.returned_at = now - timedelta(days=returned_days_ago)
                late = max(0, (ln.returned_at.date() - ln.due_at.date()).days)
                ln.fine = late * settings.fine_per_day
                ln.fine_paid = paid or ln.fine == 0
            s.add(ln)

        loan(3, 0, 3)  # A Suitable Boy: only copy out, reserved below
        loan(0, 0, 10)
        loan(7, 1, 20)  # overdue
        loan(14, 1, 25)  # overdue
        loan(16, 2, 1)
        loan(12, 3, 6)
        loan(12, 2, 40, 30)
        loan(0, 3, 60, 50)
        loan(7, 4, 45, 24, paid=False)  # returned late, fine unpaid
        loan(12, 4, 90, 80)
        loan(1, 0, 70, 49, paid=True)
        s.add(Reservation(book_id=books[3].id, user_id=members[2].id))
        s.commit()
        return True


if __name__ == "__main__":
    if seed():
        print(f"Demo data added. Librarian: librarian@demo.lib / {DEMO_PASSWORD}")
        print(f"Members: asha@demo.lib, ravi@demo.lib, meera@demo.lib ... / {DEMO_PASSWORD}")
    else:
        print("The database already has books; nothing was added.")
