# Library Management System

A small library system: a Python (FastAPI + SQLAlchemy + SQLite) backend and a web UI served
by the same process. No Node or build step.

## What it does

- **Catalog** – add, edit and delete books; search by title, author or ISBN; filter by category
  and availability; several copies per title.
- **Members** – librarians create member and librarian accounts, edit them, and deactivate them.
- **Loans** – issue a book to a member, return it, renew it. Each loan has a due date.
- **Fines** – a late return is charged per day. A member with an unpaid fine cannot borrow
  until a librarian collects it.
- **Reservations** – when every copy is out, a member can join a queue. A returned copy is held
  for the first member in the queue, and a reserved book cannot be renewed.
- **Dashboard** – counts of titles, copies, members, loans, overdue books and unpaid fines, plus
  the overdue list and the most borrowed books.

Two roles: a **librarian** manages everything; a **member** browses the catalog, sees and renews
their own loans, and reserves books.

## Run it

Needs Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app.seed                 # optional: demo books, members and loans
uvicorn app.main:app --reload
```

Open http://localhost:8000. The API docs are at http://localhost:8000/docs.

**Signing in**

- With the demo data: `librarian@demo.lib` / `demo1234`. Members such as `asha@demo.lib` use the
  same password.
- Without it: the first start creates `admin@library.local` and prints a generated password in
  the terminal. Set `LIBRARY_ADMIN_EMAIL` and `LIBRARY_ADMIN_PASSWORD` to choose your own.

### Docker

```bash
docker build -t library .
docker run -p 8000:8000 -v library-data:/data -e LIBRARY_SECRET_KEY="$(openssl rand -hex 32)" library
```

## Settings

All settings are environment variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `LIBRARY_DATABASE_URL` | `sqlite:///./library.db` | SQLAlchemy database URL |
| `LIBRARY_SECRET_KEY` | random at each start | Signs login tokens. Set it, or everyone is signed out on restart |
| `LIBRARY_TIMEZONE` | `Asia/Kolkata` | The library's time zone; due dates and fines count its calendar days |
| `LIBRARY_TOKEN_HOURS` | `12` | How long a login lasts |
| `LIBRARY_LOAN_DAYS` | `14` | Loan length, and the length of each renewal |
| `LIBRARY_MAX_LOANS` | `5` | Books a member can hold at once |
| `LIBRARY_MAX_RENEWALS` | `2` | Renewals allowed per loan |
| `LIBRARY_FINE_PER_DAY` | `5` | Fine per day late, in rupees |
| `LIBRARY_ADMIN_EMAIL`, `LIBRARY_ADMIN_PASSWORD` | see above | First librarian account |

Run a single server process: lending rules and the sign-in lockout (five wrong passwords for an
account block sign-in to it for 15 minutes) are kept in that process.

The server speaks plain HTTP. Anywhere other than your own machine, put it behind a reverse proxy
that terminates HTTPS (Caddy, nginx, a cloud load balancer) so passwords and login tokens are
encrypted in transit, and keep `LIBRARY_SECRET_KEY` secret and stable.

## API

Every route except login needs an `Authorization: Bearer <token>` header.

| Route | Who | Purpose |
| --- | --- | --- |
| `POST /api/auth/login` | anyone | Get a token |
| `GET /api/auth/me`, `POST /api/auth/change-password` | signed in | Own account |
| `GET /api/books`, `GET /api/books/{id}`, `GET /api/categories` | signed in | Browse the catalog |
| `POST /api/books`, `PUT`/`DELETE /api/books/{id}` | librarian | Manage books |
| `GET`/`POST /api/members`, `GET`/`PUT /api/members/{id}` | librarian | Manage members |
| `GET /api/loans` | signed in | Loans (members see only their own) |
| `POST /api/loans`, `POST /api/loans/{id}/return`, `POST /api/loans/{id}/pay-fine` | librarian | Issue, return, collect a fine |
| `POST /api/loans/{id}/renew` | librarian or the borrower | Renew |
| `GET`/`POST /api/reservations`, `DELETE /api/reservations/{id}` | signed in | Reservation queue |
| `GET /api/stats` | librarian | Dashboard numbers |

## Tests

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
```

## Layout

```
app/main.py        app setup, first librarian account
app/models.py      tables: users, books, loans, reservations
app/services.py    lending rules (issue, return, renew, reserve, fines)
app/routers/       API routes
app/static/        web UI (plain HTML, CSS, JavaScript)
app/seed.py        demo data
tests/             API tests
```
