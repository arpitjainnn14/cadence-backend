import uuid

import pytest

from tests.conftest import csrf_headers, login

POTS = "/api/savings/pots"
PM = "/api/payment-methods"


@pytest.fixture
def auth(client, user):
    assert login(client).status_code == 200
    return client


def h(c):
    return csrf_headers(c)


def make_pot(c, name="Emergency fund", **over):
    r = c.post(POTS, json={"name": name, **over}, headers=h(c))
    assert r.status_code == 201, r.text
    return r.json()


def detail(c, pot_id):
    return c.get(f"{POTS}/{pot_id}").json()


def gift_card(c, **over):
    data = {"type": "gift_card", "name": "Amazon", **over}
    return c.post(PM, data=data, headers=h(c))


# --- auth ---


def test_requires_auth(client):
    assert client.get(POTS).status_code == 401
    assert client.get("/api/savings/summary").status_code == 401


def test_csrf_required(auth):
    assert auth.post(POTS, json={"name": "X"}, headers={"X-CSRF-Token": "wrong"}).status_code == 403


# --- pots ---


def test_create_pot_shape(auth):
    p = make_pot(auth, place="Slice Atoms", color="#A8E6CF", target="120000", note="rainy day")
    assert p["name"] == "Emergency fund" and p["place"] == "Slice Atoms" and p["color"] == "#a8e6cf"
    assert p["target"] == "120000.00" and p["note"] == "rainy day"
    assert p["balance"] == "0.00" and p["lent_out"] == "0.00" and p["total"] == "0.00"
    assert p["progress"] == 0 and p["lent_items"] == []


def test_create_pot_minimal_has_null_progress(auth):
    p = make_pot(auth)
    assert p["place"] is None and p["color"] is None and p["target"] is None and p["progress"] is None


def test_opening_balance_writes_entry(auth):
    p = make_pot(auth, opening_balance="64000")
    assert p["balance"] == "64000.00" and p["total"] == "64000.00"
    d = detail(auth, p["id"])
    assert len(d["entries"]) == 1 and d["entries"][0]["amount"] == "64000.00" and d["entries"][0]["source"] == "manual"


def test_progress_is_total_over_target(auth):
    p = make_pot(auth, opening_balance="60000", target="120000")
    assert p["progress"] == 0.5


def test_duplicate_name_409_case_insensitive(auth):
    make_pot(auth, name="Stocks")
    r = auth.post(POTS, json={"name": " stocks "}, headers=h(auth))
    assert r.status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"name": ""},
        {"name": "x" * 61},
        {"name": "A", "place": "p" * 61},
        {"name": "A", "target": "0"},
        {"name": "A", "target": "-5"},
        {"name": "A", "color": "red"},
        {"name": "A", "note": "n" * 201},
    ],
)
def test_pot_validation_422(auth, body):
    assert auth.post(POTS, json=body, headers=h(auth)).status_code == 422


def test_list_sorted_by_sort_then_name_and_hides_archived(auth):
    b = make_pot(auth, "Bravo")
    a = make_pot(auth, "Alpha")
    z = make_pot(auth, "Zulu")
    old = make_pot(auth, "Old")
    auth.patch(f"{POTS}/{z['id']}", json={"sort": -1}, headers=h(auth))
    auth.patch(f"{POTS}/{old['id']}", json={"archived": True}, headers=h(auth))
    names = [p["name"] for p in auth.get(POTS).json()]
    assert names == ["Zulu", "Alpha", "Bravo"]
    assert auth.get(f"{POTS}/{old['id']}").status_code == 200  # still reachable by id
    auth.patch(f"{POTS}/{old['id']}", json={"archived": False}, headers=h(auth))
    assert len(auth.get(POTS).json()) == 4
    assert b["name"] == "Bravo" and a["name"] == "Alpha"


def test_get_unknown_404(auth):
    assert auth.get(f"{POTS}/{uuid.uuid4()}").status_code == 404


def test_patch_pot(auth):
    p = make_pot(auth, place="Slice", target="1000")
    r = auth.patch(f"{POTS}/{p['id']}", json={"name": "EF", "place": None, "target": None, "note": "n"}, headers=h(auth))
    assert r.status_code == 200
    b = r.json()
    assert b["name"] == "EF" and b["place"] is None and b["target"] is None and b["progress"] is None and b["note"] == "n"


def test_patch_name_clash_409_and_null_name_422(auth):
    make_pot(auth, "A")
    b = make_pot(auth, "B")
    assert auth.patch(f"{POTS}/{b['id']}", json={"name": "a"}, headers=h(auth)).status_code == 409
    assert auth.patch(f"{POTS}/{b['id']}", json={"name": None}, headers=h(auth)).status_code == 422
    assert auth.patch(f"{POTS}/{b['id']}", json={"name": "B"}, headers=h(auth)).status_code == 200  # own name ok


def test_patch_unknown_404(auth):
    assert auth.patch(f"{POTS}/{uuid.uuid4()}", json={"note": "x"}, headers=h(auth)).status_code == 404


def test_delete_pot_reports_entries(auth):
    p = make_pot(auth, opening_balance="100")
    auth.post(f"{POTS}/{p['id']}/entries", json={"amount": "-10", "happened_on": "2026-12-02"}, headers=h(auth))
    r = auth.delete(f"{POTS}/{p['id']}", headers=h(auth))
    assert r.status_code == 200 and r.json() == {"deleted_entries": 2}
    assert auth.get(f"{POTS}/{p['id']}").status_code == 404
    assert auth.delete(f"{POTS}/{p['id']}", headers=h(auth)).status_code == 404


# --- entries ---


def test_add_entry_returns_detail_newest_first(auth):
    p = make_pot(auth)
    auth.post(f"{POTS}/{p['id']}/entries", json={"amount": "5000", "happened_on": "2026-12-01", "note": "top-up"}, headers=h(auth))
    r = auth.post(f"{POTS}/{p['id']}/entries", json={"amount": "-1200.5", "happened_on": "2026-12-10"}, headers=h(auth))
    assert r.status_code == 201
    d = r.json()
    assert d["balance"] == "3799.50" and d["total"] == "3799.50"
    assert [e["amount"] for e in d["entries"]] == ["-1200.50", "5000.00"]
    assert d["entries"][1]["note"] == "top-up" and d["entries"][0]["note"] is None
    assert d["entries"][0]["happened_on"] == "2026-12-10"


@pytest.mark.parametrize("amount", ["0", "abc", "1.234", "1000000000000"])
def test_entry_validation_422(auth, amount):
    p = make_pot(auth)
    r = auth.post(f"{POTS}/{p['id']}/entries", json={"amount": amount, "happened_on": "2026-12-01"}, headers=h(auth))
    assert r.status_code == 422


def test_entry_unknown_pot_404(auth):
    r = auth.post(f"{POTS}/{uuid.uuid4()}/entries", json={"amount": "1", "happened_on": "2026-12-01"}, headers=h(auth))
    assert r.status_code == 404


def test_set_balance_writes_difference(auth):
    p = make_pot(auth, opening_balance="64000")
    r = auth.post(f"{POTS}/{p['id']}/balance", json={"balance": "59000", "happened_on": "2026-11-02"}, headers=h(auth))
    assert r.status_code == 201
    d = r.json()
    assert d["balance"] == "59000.00"
    diff = next(e for e in d["entries"] if e["amount"] == "-5000.00")
    assert diff["happened_on"] == "2026-11-02" and diff["source"] == "manual"
    assert len(d["entries"]) == 2  # history kept


def test_set_balance_same_writes_nothing(auth):
    p = make_pot(auth, opening_balance="100")
    d = auth.post(f"{POTS}/{p['id']}/balance", json={"balance": "100", "happened_on": "2026-12-01"}, headers=h(auth)).json()
    assert len(d["entries"]) == 1


def test_set_balance_negative_422(auth):
    p = make_pot(auth)
    r = auth.post(f"{POTS}/{p['id']}/balance", json={"balance": "-1", "happened_on": "2026-12-01"}, headers=h(auth))
    assert r.status_code == 422


def test_delete_manual_entry_returns_detail(auth):
    p = make_pot(auth, opening_balance="100")
    d = auth.post(f"{POTS}/{p['id']}/entries", json={"amount": "50", "happened_on": "2026-12-01"}, headers=h(auth)).json()
    eid = next(e["id"] for e in d["entries"] if e["amount"] == "50.00")
    r = auth.delete(f"/api/savings/entries/{eid}", headers=h(auth))
    assert r.status_code == 200 and r.json()["balance"] == "100.00" and len(r.json()["entries"]) == 1
    assert auth.delete(f"/api/savings/entries/{eid}", headers=h(auth)).status_code == 404


# --- summary ---


def test_summary(auth):
    assert auth.get("/api/savings/summary").json() == {"saved": "0.00", "returning": "0.00"}
    make_pot(auth, "A", opening_balance="64000")
    make_pot(auth, "B", opening_balance="29900")
    gone = make_pot(auth, "Old", opening_balance="500")
    auth.patch(f"{POTS}/{gone['id']}", json={"archived": True}, headers=h(auth))
    assert auth.get("/api/savings/summary").json() == {"saved": "93900.00", "returning": "0.00"}


# --- gift card balance ---


def test_gift_card_balance_create_and_out(auth):
    r = gift_card(auth, balance="1500.5")
    assert r.status_code == 201 and r.json()["balance"] == "1500.50"
    assert auth.get(PM).json()[0]["balance"] == "1500.50"


def test_gift_card_without_balance_is_null(auth):
    assert gift_card(auth).json()["balance"] is None


def test_balance_on_other_type_422(auth):
    r = auth.post(PM, data={"type": "upi", "name": "GPay", "balance": "10"}, headers=h(auth))
    assert r.status_code == 422
    r = auth.post(PM, data={"type": "credit_card", "name": "Swiggy", "network": "visa", "balance": "10"}, headers=h(auth))
    assert r.status_code == 422


def test_negative_balance_422(auth):
    assert gift_card(auth, balance="-1").status_code == 422


def test_patch_gift_card_balance(auth):
    gid = gift_card(auth, balance="100").json()["id"]
    r = auth.patch(f"{PM}/{gid}", json={"balance": "250"}, headers=h(auth))
    assert r.status_code == 200 and r.json()["balance"] == "250.00"
    r = auth.patch(f"{PM}/{gid}", json={"balance": None}, headers=h(auth))
    assert r.status_code == 200 and r.json()["balance"] is None


def test_patch_balance_on_non_gift_card_422(auth):
    uid = auth.post(PM, data={"type": "upi", "name": "GPay"}, headers=h(auth)).json()["id"]
    assert auth.patch(f"{PM}/{uid}", json={"balance": "5"}, headers=h(auth)).status_code == 422
    assert auth.patch(f"{PM}/{uid}", json={"balance": None}, headers=h(auth)).status_code == 200


def test_opening_balance_dated_ist_today(auth, monkeypatch):
    from datetime import date

    monkeypatch.setattr("app.savings.service.today_ist", lambda: date(2026, 12, 22))
    p = make_pot(auth, opening_balance="500")
    assert auth.get(f"/api/savings/pots/{p['id']}").json()["entries"][0]["happened_on"] == "2026-12-22"


def test_pot_name_race_409(auth, monkeypatch):
    make_pot(auth, "Emergency fund")
    other = make_pot(auth, "Trip")
    monkeypatch.setattr("app.savings.repository.SavingsRepository.find_pot_by_name", lambda self, name: None)
    assert auth.post("/api/savings/pots", json={"name": "emergency FUND"}, headers=csrf_headers(auth)).status_code == 409
    r = auth.patch(f"/api/savings/pots/{other['id']}", json={"name": "EMERGENCY fund"}, headers=csrf_headers(auth))
    assert r.status_code == 409
