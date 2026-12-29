def test_login_and_roles(anon, staff, make_member):
    assert anon.get("/api/books").status_code == 401
    bad = anon.post("/api/auth/login", json={"email": "admin@example.com", "password": "nope"})
    assert bad.status_code == 401
    assert staff.get("/api/auth/me").json()["role"] == "librarian"

    _, member = make_member()
    assert member.get("/api/books").status_code == 200
    assert member.get("/api/members").status_code == 403
    assert member.get("/api/stats").status_code == 403
    new_book = {"title": "X", "author": "Y"}
    assert member.post("/api/books", json=new_book).status_code == 403


def test_change_password(anon, make_member):
    _, member = make_member()
    body = {"current_password": "wrong", "new_password": "new-password-1"}
    assert member.post("/api/auth/change-password", json=body).status_code == 400
    body["current_password"] = "member-pass"
    changed = member.post("/api/auth/change-password", json=body)
    assert changed.status_code == 200
    assert member.get("/api/auth/me").status_code == 401  # the old token is dead
    member.token = changed.json()["access_token"]
    assert member.get("/api/auth/me").status_code == 200
    anon.login("asha@example.com", "new-password-1")


def test_password_reset_signs_member_out(staff, make_member):
    info, member = make_member()
    staff.put(f"/api/members/{info['id']}", json={"password": "reset-by-staff"})
    assert member.get("/api/auth/me").status_code == 401


def test_long_passwords_are_fully_checked(staff, anon):
    long = "p" * 71 + "é"  # 73 bytes
    body = {"name": "Long", "email": "long@example.com", "password": long}
    assert staff.post("/api/members", json=body).status_code == 201
    wrong = {"email": "long@example.com", "password": "p" * 71 + "è"}
    assert anon.post("/api/auth/login", json=wrong).status_code == 401
    anon.login("long@example.com", long)


def test_deactivated_member_is_signed_out(staff, make_member):
    info, member = make_member()
    assert staff.put(f"/api/members/{info['id']}", json={"active": False}).status_code == 200
    assert member.get("/api/auth/me").status_code == 401


def test_librarian_cannot_lock_self_out(staff):
    me = staff.get("/api/auth/me").json()
    assert staff.put(f"/api/members/{me['id']}", json={"active": False}).status_code == 409
    assert staff.put(f"/api/members/{me['id']}", json={"role": "member"}).status_code == 409
    assert staff.put(f"/api/members/{me['id']}", json={"name": "Head"}).json()["name"] == "Head"


def test_local_domain_emails_can_be_edited(staff):
    body = {"name": "Desk", "email": "Desk@Library.local", "password": "member-pass"}
    made = staff.post("/api/members", json=body).json()
    assert made["email"] == "desk@library.local"
    edit = {"name": "Front desk", "email": "desk@library.local"}
    assert staff.put(f"/api/members/{made['id']}", json=edit).json()["name"] == "Front desk"
    for bad in ("nope", "a@b", "a b@c.d"):
        assert staff.post("/api/members", json={**body, "email": bad}).status_code == 422


def test_repeated_wrong_passwords_lock_sign_in(staff, make_member, anon):
    make_member("Asha")
    wrong = {"email": "asha@example.com", "password": "guess"}
    for _ in range(5):
        assert anon.post("/api/auth/login", json=wrong).status_code == 401
    right = {"email": "Asha@example.com", "password": "member-pass"}
    r = anon.post("/api/auth/login", json=right)
    assert r.status_code == 429 and "Retry-After" in r.headers
    nobody = {"email": "nobody@example.com", "password": "guess"}
    assert [anon.post("/api/auth/login", json=nobody).status_code for _ in range(7)] == [401] * 7


def test_member_search_filters_by_active(staff, make_member):
    asha, _ = make_member("Asha")
    make_member("Ashok")
    staff.put(f"/api/members/{asha['id']}", json={"active": False})
    found = staff.get("/api/members", params={"q": "ash", "active": True}).json()
    assert [m["name"] for m in found] == ["Ashok"]


def test_member_search_ignores_case_of_accented_letters(staff, make_member):
    make_member("Élodie", email="member7@example.com")
    found = staff.get("/api/members", params={"q": "élodie"}).json()
    assert [m["name"] for m in found] == ["Élodie"]
    make_member("ΚΟΣΜΟΣ", email="member8@example.com")
    found = staff.get("/api/members", params={"q": "ΚΟΣ"}).json()
    assert [m["name"] for m in found] == ["ΚΟΣΜΟΣ"]


def test_email_with_letters_that_fold_differently(staff, anon):
    body = {"name": "Jörg", "email": "Straße@example.com", "password": "member-pass"}
    assert staff.post("/api/members", json=body).status_code == 201
    assert staff.post("/api/members", json=body).status_code == 409
    anon.login("STRAßE@example.com", "member-pass")


def test_duplicate_email_rejected(staff, make_member):
    make_member()
    body = {"name": "Other", "email": "ASHA@example.com", "password": "member-pass"}
    assert staff.post("/api/members", json=body).status_code == 409


def test_book_crud_and_search(staff, make_book):
    book = make_book("Malgudi Days", copies=2, isbn="978-0-14-303965-4", category="Fiction")
    assert book["isbn"] == "9780143039654"
    assert book["available_copies"] == 2
    make_book("Wings of Fire", category="Biography")

    assert staff.get("/api/books", params={"q": "malgudi"}).json()["total"] == 1
    assert staff.get("/api/books", params={"q": "narayan"}).json()["total"] == 2
    assert staff.get("/api/books", params={"q": "978-0-14-303965-4"}).json()["total"] == 1
    assert staff.get("/api/books", params={"q": "%"}).json()["total"] == 0
    assert staff.get("/api/books", params={"category": "Biography"}).json()["total"] == 1
    assert staff.get("/api/categories").json() == ["Biography", "Fiction"]

    dup = {"title": "Copy", "author": "A", "isbn": "9780143039654"}
    assert staff.post("/api/books", json=dup).status_code == 409
    assert (
        staff.post("/api/books", json={"title": "T", "author": "A", "isbn": "12"}).status_code
        == 422
    )

    updated = {**book, "title": "Malgudi Days (2nd ed.)"}
    r = staff.put(f"/api/books/{book['id']}", json=updated)
    assert r.json()["title"] == "Malgudi Days (2nd ed.)"
    assert staff.delete(f"/api/books/{book['id']}").status_code == 204
    assert staff.get(f"/api/books/{book['id']}").status_code == 404


def test_pagination(staff, make_book):
    for i in range(5):
        make_book(f"Book {i}")
    page = staff.get("/api/books", params={"page": 2, "page_size": 2}).json()
    assert page["total"] == 5
    assert [b["title"] for b in page["items"]] == ["Book 2", "Book 3"]
