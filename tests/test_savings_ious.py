import uuid

import pytest

from tests.conftest import csrf_headers, login

POTS = "/api/savings/pots"
I = "/api/ious/items"


@pytest.fixture
def auth(client, user):
    assert login(client).status_code == 200
    return client


def h(c):
    return csrf_headers(c)


def pot(c, name="Emergency fund", **over):
    r = c.post(POTS, json={"name": name, **over}, headers=h(c))
    assert r.status_code == 201, r.text
    return r.json()


def loan(c, pot_id=None, person="Papa", amount="31000", **over):
    body = {
        "person_name": person,
        "direction": "they_owe",
        "title": "Loan",
        "amount": amount,
        "happened_on": "2026-12-01",
        **over,
    }
    if pot_id is not None:
        body["savings_pot_id"] = pot_id
    return c.post(I, json=body, headers=h(c))


def repay(c, item_id, amount="10000", **over):
    return c.post(f"{I}/{item_id}/repayments", json={"amount": amount, "paid_on": "2026-12-21", **over}, headers=h(c))


def detail(c, pot_id):
    return c.get(f"{POTS}/{pot_id}").json()


# --- linking ---


def test_link_on_create_and_item_shape(auth):
    p = pot(auth)
    r = loan(auth, p["id"])
    assert r.status_code == 201 and r.json()["savings_pot_id"] == p["id"]
    assert loan(auth, person="Aman").json()["savings_pot_id"] is None


def test_unknown_pot_422(auth):
    assert loan(auth, str(uuid.uuid4())).status_code == 422


def test_i_owe_with_pot_422(auth):
    p = pot(auth)
    assert loan(auth, p["id"], direction="i_owe").status_code == 422


def test_update_link_unlink_and_rules(auth):
    p = pot(auth)
    item = loan(auth).json()
    r = auth.patch(f"{I}/{item['id']}", json={"savings_pot_id": p["id"]}, headers=h(auth))
    assert r.status_code == 200 and r.json()["savings_pot_id"] == p["id"]
    assert auth.patch(f"{I}/{item['id']}", json={"direction": "i_owe"}, headers=h(auth)).status_code == 422
    assert auth.patch(f"{I}/{item['id']}", json={"savings_pot_id": str(uuid.uuid4())}, headers=h(auth)).status_code == 422
    r = auth.patch(f"{I}/{item['id']}", json={"savings_pot_id": None, "direction": "i_owe"}, headers=h(auth))
    assert r.status_code == 200 and r.json()["savings_pot_id"] is None and r.json()["direction"] == "i_owe"
    assert auth.patch(f"{I}/{item['id']}", json={"savings_pot_id": p["id"]}, headers=h(auth)).status_code == 422


# --- lent out ---


def test_pot_lent_out_and_total(auth):
    p = pot(auth, opening_balance="64000", target="120000")
    loan(auth, p["id"])
    d = detail(auth, p["id"])
    assert d["balance"] == "64000.00" and d["lent_out"] == "31000.00" and d["total"] == "95000.00"
    assert d["lent_items"] == [
        {"iou_item_id": d["lent_items"][0]["iou_item_id"], "person_name": "Papa", "title": "Loan", "remaining": "31000.00"}
    ]
    assert abs(d["progress"] - 95000 / 120000) < 1e-9
    assert auth.get(POTS).json()[0]["lent_out"] == "31000.00"
    assert auth.get("/api/savings/summary").json() == {"saved": "95000.00", "returning": "31000.00"}


def test_settled_items_not_lent_out(auth):
    p = pot(auth)
    item = loan(auth, p["id"], amount="100").json()
    repay(auth, item["id"], "100", to_pot=False)
    d = detail(auth, p["id"])
    assert d["lent_out"] == "0.00" and d["lent_items"] == []


def test_archived_pot_excluded_from_summary_but_lent_counted_in_pot(auth):
    p = pot(auth, opening_balance="100")
    loan(auth, p["id"], amount="50")
    auth.patch(f"{POTS}/{p['id']}", json={"archived": True}, headers=h(auth))
    assert auth.get("/api/savings/summary").json() == {"saved": "0.00", "returning": "0.00"}


# --- repayments to pot ---


def test_repayment_adds_pot_entry_by_default(auth):
    p = pot(auth, opening_balance="64000")
    item = loan(auth, p["id"]).json()
    r = repay(auth, item["id"], "10000", note="part 1")
    assert r.status_code == 201 and r.json()["remaining"] == "21000.00"
    d = detail(auth, p["id"])
    assert d["balance"] == "74000.00" and d["lent_out"] == "21000.00" and d["total"] == "95000.00"
    e = next(x for x in d["entries"] if x["source"] == "iou")
    assert e["amount"] == "10000.00" and e["happened_on"] == "2026-12-21" and "Papa" in e["note"]


def test_repayment_to_pot_false_writes_nothing(auth):
    p = pot(auth, opening_balance="100")
    item = loan(auth, p["id"], amount="500").json()
    repay(auth, item["id"], "200", to_pot=False)
    d = detail(auth, p["id"])
    assert d["balance"] == "100.00" and len(d["entries"]) == 1


def test_repayment_on_unlinked_item_ignores_to_pot(auth):
    p = pot(auth)
    item = loan(auth).json()
    assert repay(auth, item["id"], "100", to_pot=True).status_code == 201
    assert detail(auth, p["id"])["entries"] == []


def test_failed_repayment_writes_no_entry(auth):
    p = pot(auth)
    item = loan(auth, p["id"], amount="100").json()
    assert repay(auth, item["id"], "500").status_code == 422
    assert detail(auth, p["id"])["entries"] == []


def test_delete_repayment_cascades_entry(auth):
    p = pot(auth, opening_balance="100")
    item = loan(auth, p["id"], amount="1000").json()
    rep = repay(auth, item["id"], "400").json()["repayments"][0]
    assert detail(auth, p["id"])["balance"] == "500.00"
    r = auth.delete(f"/api/ious/repayments/{rep['id']}", headers=h(auth))
    assert r.status_code == 200
    d = detail(auth, p["id"])
    assert d["balance"] == "100.00" and d["lent_out"] == "1000.00" and len(d["entries"]) == 1


def test_delete_iou_entry_409(auth):
    p = pot(auth)
    item = loan(auth, p["id"]).json()
    repay(auth, item["id"], "100")
    eid = detail(auth, p["id"])["entries"][0]["id"]
    assert auth.delete(f"/api/savings/entries/{eid}", headers=h(auth)).status_code == 409
    assert detail(auth, p["id"])["balance"] == "100.00"


def test_delete_pot_unlinks_items(auth):
    p = pot(auth, opening_balance="10")
    item = loan(auth, p["id"]).json()
    repay(auth, item["id"], "100")
    r = auth.delete(f"{POTS}/{p['id']}", headers=h(auth))
    assert r.status_code == 200 and r.json() == {"deleted_entries": 2}
    people = auth.get("/api/ious/people").json()
    got = auth.get(f"/api/ious/people/{people[0]['id']}").json()["items"][0]
    assert got["savings_pot_id"] is None and got["repaid"] == "100.00"


# --- deleting an item or a person keeps the pot entries its repayments wrote ---


def _papa_repaid_into_pot(c):
    p = pot(c, opening_balance="64000")
    item = loan(c, p["id"]).json()
    assert repay(c, item["id"], "31000", to_pot=True).status_code == 201
    assert detail(c, p["id"])["balance"] == "95000.00"
    return p, item


def test_delete_person_keeps_pot_entries(auth):
    p, item = _papa_repaid_into_pot(auth)
    person_id = item["person_id"]
    assert auth.delete(f"/api/ious/people/{person_id}", headers=h(auth)).status_code == 200
    d = detail(auth, p["id"])
    assert d["balance"] == "95000.00"
    assert {e["source"] for e in d["entries"]} == {"manual"}


def test_delete_item_keeps_pot_entries(auth):
    p, item = _papa_repaid_into_pot(auth)
    assert auth.delete(f"{I}/{item['id']}", headers=h(auth)).status_code == 204
    assert detail(auth, p["id"])["balance"] == "95000.00"


def test_delete_single_repayment_still_removes_pot_entry(auth):
    p, item = _papa_repaid_into_pot(auth)
    rep_id = auth.get(f"/api/ious/people/{item['person_id']}").json()["items"][0]["repayments"][0]["id"]
    assert auth.delete(f"/api/ious/repayments/{rep_id}", headers=h(auth)).status_code == 200
    assert detail(auth, p["id"])["balance"] == "64000.00"


def test_archived_pot_cannot_be_newly_linked(auth):
    p = pot(auth)
    auth.patch(f"{POTS}/{p['id']}", json={"archived": True}, headers=h(auth))
    assert loan(auth, p["id"]).status_code == 422
    item = loan(auth).json()
    assert auth.patch(f"{I}/{item['id']}", json={"savings_pot_id": p["id"]}, headers=h(auth)).status_code == 422


def test_item_already_linked_keeps_pot_after_archive(auth):
    p = pot(auth)
    item = loan(auth, p["id"]).json()
    auth.patch(f"{POTS}/{p['id']}", json={"archived": True}, headers=h(auth))
    r = auth.patch(f"{I}/{item['id']}", json={"title": "Loan 2"}, headers=h(auth))
    assert r.status_code == 200 and r.json()["savings_pot_id"] == p["id"]
