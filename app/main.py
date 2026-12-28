import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import db as database
from .models import ROLE_LIBRARIAN, User
from .routers import auth, books, loans, members, stats
from .security import hash_password

log = logging.getLogger("library")
STATIC = Path(__file__).parent / "static"


def ensure_librarian() -> None:
    """Create the first librarian account so a fresh install can be signed in to."""
    with database.SessionLocal() as session:
        if session.scalar(select(User.id).where(User.role == ROLE_LIBRARIAN).limit(1)):
            return
        email = os.environ.get("LIBRARY_ADMIN_EMAIL", "admin@library.local").lower()
        password = os.environ.get("LIBRARY_ADMIN_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(9)
        session.add(
            User(
                name="Librarian",
                email=email,
                role=ROLE_LIBRARIAN,
                password_hash=hash_password(password),
            )
        )
        session.commit()
        if generated:
            print(f"\n  First librarian account created: {email} / {password}\n", flush=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.Base.metadata.create_all(database.engine)
    ensure_librarian()
    yield


app = FastAPI(title="Library Management System", version="1.0.0", lifespan=lifespan)
for module in (auth, books, members, loans, stats):
    app.include_router(module.router)

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
