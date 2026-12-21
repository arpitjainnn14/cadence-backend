import uuid

import pytest

from app.payment_methods.repository import PaymentMethodRepository
from app.shared.enums import PaymentMethodType
from tests.conftest import csrf_headers, login

P = "/api/ious/people"
I = "/api/ious/items"


@pytest.fixture
def auth(client, user):
    assert login(client).status_code == 200
    return client


def h(c):
    return csrf_headers(c)


def add_item(c, person_name="Papa", **over):
    body = {
        "person_name": person_name,
        "direction": "they_owe",
        "title": "TV",
        "amount": "20000",
        "happened_on": "2026-12-01",
        **over,
    }
    return c.post(I, json=body, headers=h(c))


def people(c):
    return c.get(P).json()


# --- auth ---


def test_requires_auth(client):
    assert client.get(P).status_code == 401
    assert client.get("/api/ious/summary").status_code == 401


def test_csrf_required(auth):
    assert auth.post(P, json={"name": "Adi"}, headers={"X-CSRF-Token": "wrong"}).status_code == 403


# --- people ---


def test_create_person(auth):
    r = auth.post(P, json={"name": "  Papa ", "note": "Dad"}, headers=h(auth))
    assert r.status_code == 201
    body = r.json()
    assert body["name"] == "Papa" and body["note"] == "Dad"
    assert body["you_get"] == "0.00" and body["you_give"] == "0.00" and body["net"] == "0.00"
    assert body["open_items"] == 0 and body["next_due_on"] is None


def test_duplicate_person_case_insensitive_409(auth):
    auth.post(P, json={"name": "Papa"}, headers=h(auth))
    assert auth.post(P, json={"name": "papa"}, headers=h(auth)).status_code == 409


def test_blank_name_422(auth):
    assert auth.post(P, json={"name": "  "}, headers=h(auth)).status_code == 422


def test_patch_person(auth):
    pid = auth.post(P, json={"name": "Adi"}, headers=h(auth)).json()["id"]
    other = auth.post(P, json={"name": "Aman"}, headers=h(auth)).json()["id"]
    r = auth.patch(f"{P}/{pid}", json={"name": "Aditya", "note": "college"}, headers=h(auth))
    assert r.status_code == 200 and r.json()["name"] == "Aditya" and r.json()["note"] == "college"
    assert auth.patch(f"{P}/{pid}", json={"name": "AMAN"}, headers=h(auth)).status_code == 409
    # renaming to its own name in another case is fine
    assert auth.patch(f"{P}/{pid}", json={"name": "aditya"}, headers=h(auth)).status_code == 200
    assert auth.patch(f"{P}/{pid}", json={"note": None}, headers=h(auth)).json()["note"] is None
    assert auth.patch(f"{P}/{uuid.uuid4()}", json={"name": "x"}, headers=h(auth)).status_code == 404
    assert other


def test_get_person_404(auth):
    assert auth.get(f"{P}/{uuid.uuid4()}").status_code == 404


def test_delete_person_cascades(auth):
    pid = add_item(auth).json()["person_id"]
    add_item(auth, title="Suit")
    add_item(auth, title="Loan")
    r = auth.delete(f"{P}/{pid}", headers=h(auth))
    assert r.status_code == 200 and r.json() == {"deleted_items": 3}
    assert people(auth) == []
    assert auth.delete(f"{P}/{pid}", headers=h(auth)).status_code == 404


# --- items ---


def test_item_by_new_person_name_creates_person(auth):
    r = add_item(auth, "Adi", amount="2400", title="Dinner", destination="  ")
    assert r.status_code == 201
    item = r.json()
    assert item["amount"] == "2400.00" and item["repaid"] == "0.00" and item["remaining"] == "2400.00"
    assert item["settled"] is False and item["repayments"] == []
    assert item["due_on"] is None and item["payment_method_id"] is None and item["destination"] is None
    assert [p["name"] for p in people(auth)] == ["Adi"]


def test_item_person_name_matches_existing_case_insensitive(auth):
    add_item(auth, "Papa")
    add_item(auth, "  papa ", title="Suit")
    ps = people(auth)
    assert len(ps) == 1 and ps[0]["name"] == "Papa" and ps[0]["open_items"] == 2


def test_item_by_person_id(auth):
    pid = auth.post(P, json={"name": "Aman"}, headers=h(auth)).json()["id"]
    body = {"person_id": pid, "direction": "i_owe", "title": "Lunch", "amount": "800", "happened_on": "2026-12-02"}
    r = auth.post(I, json=body, headers=h(auth))
    assert r.status_code == 201 and r.json()["person_id"] == pid and r.json()["direction"] == "i_owe"


def test_item_person_id_unknown_404(auth):
    body = {"person_id": str(uuid.uuid4()), "direction": "i_owe", "title": "x", "amount": "1", "happened_on": "2026-12-02"}
    assert auth.post(I, json=body, headers=h(auth)).status_code == 404


def test_item_needs_exactly_one_person_ref(auth):
    base = {"direction": "they_owe", "title": "x", "amount": "5", "happened_on": "2026-12-02"}
    assert auth.post(I, json=base, headers=h(auth)).status_code == 422
    both = {**base, "person_id": str(uuid.uuid4()), "person_name": "Adi"}
    assert auth.post(I, json=both, headers=h(auth)).status_code == 422


@pytest.mark.parametrize(
    "over",
    [{"amount": "0"}, {"amount": "-5"}, {"amount": "1.234"}, {"title": ""}, {"title": "x" * 81},
     {"destination": "x" * 81}, {"direction": "gift"}],
)
def test_item_validation_422(auth, over):
    assert add_item(auth, **over).status_code == 422


def test_item_unknown_payment_method_422(auth):
    assert add_item(auth, payment_method_id=str(uuid.uuid4())).status_code == 422


def test_item_with_card_and_destination(auth, db):
    card = PaymentMethodRepository(db).add(PaymentMethodType.credit_card, "HSBC", "Visa", None)
    db.commit()
    r = add_item(auth, "Rohan", amount="3300", payment_method_id=str(card.id), destination="Slice Atoms", due_on="2026-12-30")
    assert r.status_code == 201
    assert r.json()["payment_method_id"] == str(card.id)
    assert r.json()["destination"] == "Slice Atoms" and r.json()["due_on"] == "2026-12-30"


def test_removing_card_nulls_item_payment_method(auth, db):
    card = PaymentMethodRepository(db).add(PaymentMethodType.credit_card, "HSBC", "Visa", None)
    db.commit()
    iid = add_item(auth, payment_method_id=str(card.id)).json()["id"]
    assert auth.delete(f"/api/payment-methods/{card.id}", headers=h(auth)).status_code == 200
    pid = people(auth)[0]["id"]
    item = auth.get(f"{P}/{pid}").json()["items"][0]
    assert item["id"] == iid and item["payment_method_id"] is None


def test_patch_item(auth):
    item = add_item(auth, due_on="2026-12-30", destination="x").json()
    r = auth.patch(
        f"{I}/{item['id']}",
        json={"title": "Big TV", "amount": "25000", "direction": "i_owe", "due_on": None, "destination": None,
              "happened_on": "2026-11-30"},
        headers=h(auth),
    )
    body = r.json()
    assert r.status_code == 200
    assert (body["title"], body["amount"], body["direction"], body["due_on"], body["destination"]) == (
        "Big TV", "25000.00", "i_owe", None, None)
    assert body["happened_on"] == "2026-11-30"
    assert auth.patch(f"{I}/{uuid.uuid4()}", json={"title": "x"}, headers=h(auth)).status_code == 404
    assert auth.patch(f"{I}/{item['id']}", json={"payment_method_id": str(uuid.uuid4())}, headers=h(auth)).status_code == 422
    assert auth.patch(f"{I}/{item['id']}", json={"amount": "0"}, headers=h(auth)).status_code == 422


def test_delete_item(auth):
    item = add_item(auth).json()
    assert auth.delete(f"{I}/{item['id']}", headers=h(auth)).status_code == 204
    assert auth.delete(f"{I}/{item['id']}", headers=h(auth)).status_code == 404
    assert auth.get(f"{P}/{item['person_id']}").json()["items"] == []


# --- balances & ordering ---


def test_person_balances_and_next_due(auth):
    add_item(auth, "Papa", amount="10000", title="Suit", due_on="2026-12-30")
    add_item(auth, "Papa", amount="20000", title="TV", due_on="2026-12-25")
    add_item(auth, "Papa", direction="i_owe", amount="3000", title="Fees", due_on="2026-12-24")
    p = people(auth)[0]
    assert p["you_get"] == "30000.00" and p["you_give"] == "3000.00" and p["net"] == "27000.00"
    assert p["open_items"] == 3 and p["next_due_on"] == "2026-12-24"


def test_people_order_abs_net_then_name(auth):
    add_item(auth, "Aman", amount="800")
    add_item(auth, "Papa", amount="61000")
    add_item(auth, "Zed", direction="i_owe", amount="3000")
    add_item(auth, "Bob", amount="3000")
    add_item(auth, "Nobody", amount="1")
    auth.post(P, json={"name": "Zero"}, headers=h(auth))
    assert [p["name"] for p in people(auth)] == ["Papa", "Bob", "Zed", "Aman", "Nobody", "Zero"]
    assert people(auth)[2]["net"] == "-3000.00"


def test_detail_item_ordering(auth):
    add_item(auth, title="nodue-old", happened_on="2026-10-01")
    add_item(auth, title="nodue-new", happened_on="2026-11-01")
    add_item(auth, title="due-late", due_on="2026-12-30")
    add_item(auth, title="due-soon", due_on="2026-12-20")
    pid = people(auth)[0]["id"]
    titles = [i["title"] for i in auth.get(f"{P}/{pid}").json()["items"]]
    assert titles == ["due-soon", "due-late", "nodue-new", "nodue-old"]


# --- repayments ---


def repay(c, item_id, amount="5000", paid_on="2026-12-10", **over):
    return c.post(f"{I}/{item_id}/repayments", json={"amount": amount, "paid_on": paid_on, **over}, headers=h(c))


def test_partial_repayment(auth):
    item = add_item(auth, amount="31000").json()
    r = repay(auth, item["id"], "5000", note="UPI")
    assert r.status_code == 201
    body = r.json()
    assert (body["amount"], body["repaid"], body["remaining"], body["settled"]) == ("31000.00", "5000.00", "26000.00", False)
    assert len(body["repayments"]) == 1
    rep = body["repayments"][0]
    assert rep["amount"] == "5000.00" and rep["paid_on"] == "2026-12-10" and rep["note"] == "UPI" and rep["id"]
    p = people(auth)[0]
    assert p["you_get"] == "26000.00" and p["open_items"] == 1


def test_repayments_oldest_first(auth):
    item = add_item(auth, amount="100").json()
    repay(auth, item["id"], "10", paid_on="2026-12-12")
    repay(auth, item["id"], "20", paid_on="2026-12-05")
    reps = repay(auth, item["id"], "30", paid_on="2026-12-08").json()["repayments"]
    assert [r["paid_on"] for r in reps] == ["2026-12-05", "2026-12-08", "2026-12-12"]


def test_exact_repayment_settles(auth):
    item = add_item(auth, amount="800", direction="i_owe", person_name="Aman").json()
    repay(auth, item["id"], "300")
    body = repay(auth, item["id"], "500").json()
    assert body["settled"] is True and body["remaining"] == "0.00" and body["repaid"] == "800.00"
    p = people(auth)[0]
    assert p["you_give"] == "0.00" and p["open_items"] == 0 and p["net"] == "0.00"


def test_overpay_422(auth):
    item = add_item(auth, amount="1000").json()
    repay(auth, item["id"], "600")
    assert repay(auth, item["id"], "400.01").status_code == 422
    assert repay(auth, item["id"], "400").status_code == 201


def test_repay_settled_item_422(auth):
    item = add_item(auth, amount="100").json()
    repay(auth, item["id"], "100")
    assert repay(auth, item["id"], "1").status_code == 422


def test_repayment_validation_and_404(auth):
    item = add_item(auth).json()
    assert repay(auth, item["id"], "0").status_code == 422
    assert repay(auth, item["id"], "-1").status_code == 422
    assert repay(auth, item["id"], "1.005").status_code == 422
    assert repay(auth, str(uuid.uuid4())).status_code == 404


def test_delete_repayment_reopens(auth):
    item = add_item(auth, amount="100").json()
    done = repay(auth, item["id"], "100").json()
    rid = done["repayments"][0]["id"]
    r = auth.delete(f"/api/ious/repayments/{rid}", headers=h(auth))
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == item["id"] and body["settled"] is False and body["remaining"] == "100.00"
    assert body["repayments"] == []
    assert people(auth)[0]["open_items"] == 1
    assert auth.delete(f"/api/ious/repayments/{rid}", headers=h(auth)).status_code == 404


def test_amount_below_repaid_422(auth):
    item = add_item(auth, amount="1000").json()
    repay(auth, item["id"], "600")
    assert auth.patch(f"{I}/{item['id']}", json={"amount": "599.99"}, headers=h(auth)).status_code == 422
    r = auth.patch(f"{I}/{item['id']}", json={"amount": "600"}, headers=h(auth))
    assert r.status_code == 200 and r.json()["settled"] is True


def test_settled_items_listed_after_open(auth):
    done = add_item(auth, title="old", happened_on="2026-11-01").json()
    repay(auth, done["id"], "20000")
    add_item(auth, title="open")
    done2 = add_item(auth, title="newer-settled", happened_on="2026-11-20").json()
    repay(auth, done2["id"], "20000")
    pid = people(auth)[0]["id"]
    detail = auth.get(f"{P}/{pid}").json()
    assert [i["title"] for i in detail["items"]] == ["open", "newer-settled", "old"]
    assert detail["open_items"] == 1


def test_delete_item_removes_repayments(auth):
    item = add_item(auth).json()
    rid = repay(auth, item["id"]).json()["repayments"][0]["id"]
    assert auth.delete(f"{I}/{item['id']}", headers=h(auth)).status_code == 204
    assert auth.delete(f"/api/ious/repayments/{rid}", headers=h(auth)).status_code == 404


def test_delete_person_with_repayments(auth):
    item = add_item(auth).json()
    repay(auth, item["id"])
    assert auth.delete(f"{P}/{item['person_id']}", headers=h(auth)).json() == {"deleted_items": 1}


# --- summary ---


def test_summary_empty(auth):
    assert auth.get("/api/ious/summary").json() == {"you_get": "0.00", "you_give": "0.00"}


def test_summary_totals_across_people(auth):
    add_item(auth, "Papa", amount="61000")
    add_item(auth, "Adi", amount="2400")
    add_item(auth, "Aman", amount="800", direction="i_owe")
    add_item(auth, "Aman", amount="2200", direction="i_owe")
    settled = add_item(auth, "Rohan", amount="999").json()
    repay(auth, settled["id"], "999")
    partial = add_item(auth, "Papa", amount="1000").json()
    repay(auth, partial["id"], "200")  # 800 remains
    assert auth.get("/api/ious/summary").json() == {"you_get": "64200.00", "you_give": "3000.00"}


# --- a name clash that slips past the pre-check (double submit) is a 409, not a 500 ---


def test_create_person_race_409(auth, monkeypatch):
    assert auth.post(P, json={"name": "Papa"}, headers=h(auth)).status_code == 201
    monkeypatch.setattr("app.ious.repository.IouRepository.find_person_by_name", lambda self, name: None)
    assert auth.post(P, json={"name": "papa"}, headers=h(auth)).status_code == 409
    monkeypatch.undo()
    assert len(people(auth)) == 1  # the session still works


def test_update_person_race_409(auth, monkeypatch):
    auth.post(P, json={"name": "Papa"}, headers=h(auth))
    b = auth.post(P, json={"name": "Aman"}, headers=h(auth)).json()
    monkeypatch.setattr("app.ious.repository.IouRepository.find_person_by_name", lambda self, name: None)
    assert auth.patch(f"{P}/{b['id']}", json={"name": "PAPA"}, headers=h(auth)).status_code == 409


def test_create_item_by_name_race_reuses_person(auth, monkeypatch):
    from app.ious.repository import IouRepository

    auth.post(P, json={"name": "Papa"}, headers=h(auth))
    real = IouRepository.find_person_by_name
    calls = []

    def flaky(self, name):
        calls.append(name)
        return None if len(calls) == 1 else real(self, name)

    monkeypatch.setattr(IouRepository, "find_person_by_name", flaky)
    assert add_item(auth, "papa").status_code == 201
    monkeypatch.undo()
    assert len(people(auth)) == 1
