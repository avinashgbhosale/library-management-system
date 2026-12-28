from app.config import settings


def issue(staff, book, member, **extra):
    return staff.post("/api/loans", json={"book_id": book["id"], "user_id": member["id"], **extra})


def test_issue_and_return(staff, make_book, make_member):
    book = make_book(copies=1)
    asha, asha_api = make_member("Asha")
    ravi, _ = make_member("Ravi")

    loan = issue(staff, book, asha)
    assert loan.status_code == 201
    assert loan.json()["status"] == "active"
    assert staff.get(f"/api/books/{book['id']}").json()["available_copies"] == 0
    assert staff.get("/api/books", params={"available": True}).json()["total"] == 0

    assert issue(staff, book, ravi).status_code == 409  # no copies left
    assert asha_api.post("/api/loans", json={"book_id": 1, "user_id": 1}).status_code == 403

    returned = staff.post(f"/api/loans/{loan.json()['id']}/return").json()
    assert returned["status"] == "returned" and returned["fine"] == 0 and returned["fine_paid"]
    assert staff.post(f"/api/loans/{returned['id']}/return").status_code == 409
    assert staff.get(f"/api/books/{book['id']}").json()["available_copies"] == 1


def test_same_book_twice_and_loan_limit(staff, make_book, make_member):
    asha, _ = make_member()
    first = make_book("Book 0", copies=2)
    assert issue(staff, first, asha).status_code == 201
    assert issue(staff, first, asha).status_code == 409
    for i in range(1, settings.max_loans):
        assert issue(staff, make_book(f"Book {i}"), asha).status_code == 201
    r = issue(staff, make_book("One too many"), asha)
    assert r.status_code == 409 and "limit" in r.json()["detail"]


def test_overdue_fine_blocks_borrowing_until_paid(staff, make_book, make_member, shift_due):
    asha, _ = make_member()
    book, other = make_book("Late"), make_book("Next")
    loan = issue(staff, book, asha).json()
    shift_due(loan["id"], -(settings.loan_days + 3))

    listed = staff.get("/api/loans", params={"status": "overdue"}).json()["items"]
    assert [(ln["id"], ln["days_overdue"]) for ln in listed] == [(loan["id"], 3)]
    assert listed[0]["fine"] == 3 * settings.fine_per_day
    assert staff.post(f"/api/loans/{loan['id']}/renew").status_code == 409
    assert staff.post(f"/api/loans/{loan['id']}/pay-fine").status_code == 409  # not returned

    returned = staff.post(f"/api/loans/{loan['id']}/return").json()
    assert returned["fine"] == 3 * settings.fine_per_day and not returned["fine_paid"]
    assert staff.get(f"/api/members/{asha['id']}").json()["unpaid_fines"] == returned["fine"]
    assert staff.get("/api/stats").json()["unpaid_fines"] == returned["fine"]
    assert issue(staff, other, asha).status_code == 409

    assert staff.post(f"/api/loans/{loan['id']}/pay-fine").json()["fine_paid"]
    assert staff.post(f"/api/loans/{loan['id']}/pay-fine").status_code == 409
    assert issue(staff, other, asha).status_code == 201


def test_renewals(staff, make_book, make_member):
    asha, asha_api = make_member("Asha")
    _, ravi_api = make_member("Ravi")
    loan = issue(staff, make_book(), asha).json()

    assert ravi_api.post(f"/api/loans/{loan['id']}/renew").status_code == 404
    due = loan["due_at"]
    for _ in range(settings.max_renewals):
        renewed = asha_api.post(f"/api/loans/{loan['id']}/renew")
        assert renewed.status_code == 200 and renewed.json()["due_at"] > due
        due = renewed.json()["due_at"]
    assert asha_api.post(f"/api/loans/{loan['id']}/renew").status_code == 409


def test_members_only_see_their_own_loans(staff, make_book, make_member):
    asha, asha_api = make_member("Asha")
    ravi, ravi_api = make_member("Ravi")
    issue(staff, make_book("A"), asha)
    issue(staff, make_book("B"), ravi)
    assert staff.get("/api/loans").json()["total"] == 2
    mine = ravi_api.get("/api/loans", params={"user_id": asha["id"]}).json()
    assert [ln["user_id"] for ln in mine["items"]] == [ravi["id"]]


def test_reservation_queue(staff, make_book, make_member):
    book = make_book(copies=1)
    asha, asha_api = make_member("Asha")
    ravi, ravi_api = make_member("Ravi")
    meera, meera_api = make_member("Meera")
    reserve = {"book_id": book["id"]}

    assert ravi_api.post("/api/reservations", json=reserve).status_code == 409  # copy is free
    loan = issue(staff, book, asha).json()
    assert asha_api.post("/api/reservations", json=reserve).status_code == 409  # holds it

    first = ravi_api.post("/api/reservations", json=reserve)
    assert first.status_code == 201 and first.json()["position"] == 1 and not first.json()["ready"]
    assert ravi_api.post("/api/reservations", json=reserve).status_code == 409
    second = meera_api.post("/api/reservations", json=reserve).json()
    assert second["position"] == 2
    other = {"book_id": book["id"], "user_id": asha["id"]}
    assert meera_api.post("/api/reservations", json=other).status_code == 403

    assert asha_api.post(f"/api/loans/{loan['id']}/renew").status_code == 409  # reserved
    staff.post(f"/api/loans/{loan['id']}/return")
    assert ravi_api.get("/api/reservations").json()[0]["ready"]
    assert staff.get("/api/books", params={"available": True}).json()["total"] == 0  # held
    assert not meera_api.get("/api/reservations").json()[0]["ready"]

    assert issue(staff, book, asha).status_code == 409  # held for the queue
    assert issue(staff, book, meera).status_code == 409  # not first in the queue
    assert issue(staff, book, ravi).status_code == 201
    assert ravi_api.get("/api/reservations").json() == []
    assert meera_api.get("/api/reservations").json()[0]["position"] == 1

    assert ravi_api.delete(f"/api/reservations/{second['id']}").status_code == 404
    assert meera_api.delete(f"/api/reservations/{second['id']}").status_code == 204
    assert meera_api.delete(f"/api/reservations/{second['id']}").status_code == 409


def test_deactivating_a_member_releases_their_reservation(staff, make_book, make_member):
    book = make_book(copies=1)
    asha, _ = make_member("Asha")
    ravi, ravi_api = make_member("Ravi")
    meera, _ = make_member("Meera")
    loan = issue(staff, book, asha).json()
    assert ravi_api.post("/api/reservations", json={"book_id": book["id"]}).status_code == 201
    staff.post(f"/api/loans/{loan['id']}/return")
    assert issue(staff, book, meera).status_code == 409
    staff.put(f"/api/members/{ravi['id']}", json={"active": False})
    assert staff.get("/api/reservations").json() == []
    assert issue(staff, book, meera).status_code == 201


def test_reservations_can_be_paged(staff, make_book, make_member):
    asha, _ = make_member("Asha")
    _, ravi_api = make_member("Ravi")
    for n in range(3):
        book = make_book(title=f"Book {n}", copies=1)
        issue(staff, book, asha)
        ravi_api.post("/api/reservations", json={"book_id": book["id"]})
    first = staff.get("/api/reservations", params={"limit": 2}).json()
    rest = staff.get("/api/reservations", params={"limit": 2, "offset": 2}).json()
    assert [r["book_title"] for r in first + rest] == ["Book 0", "Book 1", "Book 2"]


def test_copies_and_delete_guards(staff, make_book, make_member):
    asha, _ = make_member()
    book = make_book(copies=2)
    loan = issue(staff, book, asha).json()
    assert (
        staff.put(f"/api/books/{book['id']}", json={**book, "total_copies": 0}).status_code == 409
    )
    assert staff.delete(f"/api/books/{book['id']}").status_code == 409
    staff.post(f"/api/loans/{loan['id']}/return")
    assert staff.delete(f"/api/books/{book['id']}").status_code == 409  # keeps loan history
    assert (
        staff.put(f"/api/books/{book['id']}", json={**book, "total_copies": 0}).status_code == 200
    )


def test_deactivated_member_cannot_borrow(staff, make_book, make_member):
    asha, _ = make_member()
    staff.put(f"/api/members/{asha['id']}", json={"active": False})
    assert issue(staff, make_book(), asha).status_code == 409


def test_stats(staff, make_book, make_member, shift_due):
    asha, _ = make_member()
    loan = issue(staff, make_book(copies=3), asha).json()
    make_book("Other")
    shift_due(loan["id"], -settings.loan_days - 1)
    s = staff.get("/api/stats").json()
    assert (s["titles"], s["copies"], s["members"]) == (2, 4, 1)
    assert (s["open_loans"], s["overdue_loans"]) == (1, 1)
    assert s["top_books"][0]["loans"] == 1 and len(s["overdue"]) == 1
