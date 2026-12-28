import os

os.environ["LIBRARY_DATABASE_URL"] = "sqlite:///:memory:"
os.environ["LIBRARY_ADMIN_EMAIL"] = "admin@example.com"
os.environ["LIBRARY_ADMIN_PASSWORD"] = "admin-pass-1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as database  # noqa: E402
from app import throttle  # noqa: E402
from app.main import app  # noqa: E402


class Api:
    def __init__(self, client: TestClient, token: str | None = None):
        self.client, self.token = client, token

    def request(self, method: str, url: str, **kwargs):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        return self.client.request(method, url, headers=headers, **kwargs)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def put(self, url, **kw):
        return self.request("PUT", url, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)

    def login(self, email: str, password: str) -> "Api":
        r = self.client.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return Api(self.client, r.json()["access_token"])


@pytest.fixture
def client():
    database.Base.metadata.drop_all(database.engine)
    throttle.clear()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def anon(client):
    return Api(client)


@pytest.fixture
def staff(anon):
    return anon.login("admin@example.com", "admin-pass-1")


@pytest.fixture
def make_member(staff):
    def make(name="Asha", email=None, password="member-pass"):
        email = email or f"{name.lower()}@example.com"
        r = staff.post("/api/members", json={"name": name, "email": email, "password": password})
        assert r.status_code == 201, r.text
        return r.json(), staff.login(email, password)

    return make


@pytest.fixture
def make_book(staff):
    def make(title="Malgudi Days", copies=1, **extra):
        body = {"title": title, "author": "R. K. Narayan", "total_copies": copies, **extra}
        r = staff.post("/api/books", json=body)
        assert r.status_code == 201, r.text
        return r.json()

    return make


@pytest.fixture
def shift_due():
    """Move a loan's due date by a number of days (negative = into the past)."""
    from datetime import timedelta

    from app.models import Loan

    def shift(loan_id: int, days: int):
        with database.SessionLocal() as s:
            loan = s.get(Loan, loan_id)
            loan.due_at += timedelta(days=days)
            s.commit()

    return shift
