import uuid

import pytest

from tests.conftest import csrf_headers, login

PLANS = "/api/plans"
POTS = "/api/savings/pots"


@pytest.fixture
def auth(client, user):
    assert login(client).status_code == 200
    return client


def h(c):
    return csrf_headers(c)


def card(c, name="Slice", **over):
    data = {"type": "credit_card", "network": "visa", "name": name, **over}
    r = c.post("/api/payment-methods", data=data, headers=h(c))
    assert r.status_code == 201
    return r.json()


def pot(c, name="Emergency fund", **over):
    return c.post(POTS, json={"name": name, **over}, headers=h(c)).json()


def owe_item(c, person="Aman", amount="800", direction="i_owe", title="Dinner"):
    r = c.post(
        "/api/ious/items",
        json={"person_name": person, "direction": direction, "title": title, "amount": amount, "happened_on": "2026-12-01"},
        headers=h(c),
    )
    assert r.status_code == 201
    return r.json()


def plan(c, available="8000", lines=None, **over):
    body = {"available": available, **over}
    if lines is not None:
        body["lines"] = lines
    return c.post(PLANS, json=body, headers=h(c))


def done(c, line_id, on="2026-12-21"):
    return c.post(f"{PLANS}/lines/{line_id}/done", json={"on": on}, headers=h(c))


def undo(c, line_id):
    return c.delete(f"{PLANS}/lines/{line_id}/done", headers=h(c))


def pot_detail(c, pot_id):
    return c.get(f"{POTS}/{pot_id}").json()


# --- auth ---


def test_requires_auth(client):
    assert client.get(PLANS).status_code == 401


# --- create ---


def test_create_empty_plan_defaults(auth):
    r = plan(auth)
    assert r.status_code == 201
    b = r.json()
    assert b["available"] == "8000.00" and b["planned"] == "0.00" and b["left"] == "8000.00" and b["done"] == "0.00"
    assert b["closed"] is False and b["lines"] == [] and b["title"].startswith("Plan · ")
    assert len(b["made_on"]) == 10


def test_create_with_lines_computes_totals(auth):
    s, hd = card(auth, "Slice"), card(auth, "HDFC")
    p = pot(auth)
    b = plan(
        auth,
        lines=[
            {"kind": "card", "ref_id": s["id"], "amount": "2000"},
            {"kind": "card", "ref_id": hd["id"], "amount": "3000"},
            {"kind": "pot", "ref_id": p["id"], "amount": "2200"},
            {"kind": "other", "label": "Rent share", "amount": "1000"},
        ],
        title="December cash",
    ).json()
    assert b["title"] == "December cash"
    assert b["planned"] == "8200.00" and b["left"] == "-200.00" and b["done"] == "0.00"
    kinds = [(ln["kind"], ln["label"], ln["amount"], ln["done"]) for ln in b["lines"]]
    assert kinds == [
        ("card", "Slice", "2000.00", False),
        ("card", "HDFC", "3000.00", False),
        ("pot", "Emergency fund", "2200.00", False),
        ("other", "Rent share", "1000.00", False),
    ]
    assert b["lines"][0]["ref_id"] == s["id"] and b["lines"][3]["ref_id"] is None


def test_iou_line_label(auth):
    it = owe_item(auth)
    b = plan(auth, lines=[{"kind": "iou", "ref_id": it["id"], "amount": "800"}]).json()
    assert b["lines"][0]["label"] == "Aman · Dinner"


@pytest.mark.parametrize(
    "line",
    [
        {"kind": "other", "amount": "10"},  # label required
        {"kind": "other", "label": "x" * 61, "amount": "10"},
        {"kind": "other", "label": "x", "amount": "0"},
        {"kind": "card", "amount": "10"},  # ref required
        {"kind": "card", "ref_id": str(uuid.uuid4()), "amount": "10"},
        {"kind": "pot", "ref_id": str(uuid.uuid4()), "amount": "10"},
        {"kind": "iou", "ref_id": str(uuid.uuid4()), "amount": "10"},
        {"kind": "other", "label": "x", "ref_id": str(uuid.uuid4()), "amount": "10"},
        {"kind": "bogus", "label": "x", "amount": "10"},
    ],
)
def test_bad_lines_422(auth, line):
    assert plan(auth, lines=[line]).status_code == 422
    assert auth.get(PLANS).json() == []  # nothing half-created


def test_iou_line_must_be_i_owe(auth):
    it = owe_item(auth, direction="they_owe")
    assert plan(auth, lines=[{"kind": "iou", "ref_id": it["id"], "amount": "10"}]).status_code == 422


def test_available_must_be_positive(auth):
    assert plan(auth, "0").status_code == 422
    assert plan(auth, "-5").status_code == 422
    assert plan(auth, title="x" * 61).status_code == 422


def test_one_open_plan_at_a_time(auth):
    first = plan(auth).json()
    assert plan(auth).status_code == 409
    auth.patch(f"{PLANS}/{first['id']}", json={"closed": True}, headers=h(auth))
    assert plan(auth).status_code == 201


# --- list / patch / delete ---


def test_list_filter_open(auth):
    a = plan(auth, title="A").json()
    auth.patch(f"{PLANS}/{a['id']}", json={"closed": True}, headers=h(auth))
    b = plan(auth, title="B").json()
    assert [p["id"] for p in auth.get(PLANS).json()] == [b["id"], a["id"]]
    assert [p["id"] for p in auth.get(PLANS, params={"open": "true"}).json()] == [b["id"]]
    assert [p["id"] for p in auth.get(PLANS, params={"open": "false"}).json()] == [a["id"]]


def test_patch_plan(auth):
    p = plan(auth).json()
    r = auth.patch(f"{PLANS}/{p['id']}", json={"title": "New", "available": "5000"}, headers=h(auth))
    assert r.status_code == 200 and r.json()["title"] == "New" and r.json()["left"] == "5000.00"
    r = auth.patch(f"{PLANS}/{p['id']}", json={"closed": True}, headers=h(auth))
    assert r.json()["closed"] is True
    r = auth.patch(f"{PLANS}/{p['id']}", json={"closed": False}, headers=h(auth))
    assert r.json()["closed"] is False
    assert auth.patch(f"{PLANS}/{p['id']}", json={"available": "0"}, headers=h(auth)).status_code == 422
    assert auth.patch(f"{PLANS}/{p['id']}", json={"title": None}, headers=h(auth)).status_code == 422
    assert auth.patch(f"{PLANS}/{uuid.uuid4()}", json={"title": "x"}, headers=h(auth)).status_code == 404


def test_reopen_blocked_by_other_open_plan(auth):
    a = plan(auth).json()
    auth.patch(f"{PLANS}/{a['id']}", json={"closed": True}, headers=h(auth))
    plan(auth)
    assert auth.patch(f"{PLANS}/{a['id']}", json={"closed": False}, headers=h(auth)).status_code == 409


def test_delete_plan(auth):
    p = plan(auth, lines=[{"kind": "other", "label": "x", "amount": "5"}]).json()
    assert auth.delete(f"{PLANS}/{p['id']}", headers=h(auth)).status_code == 204
    assert auth.get(PLANS).json() == []
    assert auth.delete(f"{PLANS}/{p['id']}", headers=h(auth)).status_code == 404


# --- PUT lines ---


def test_put_lines_replaces_and_keeps_done(auth):
    s = card(auth)
    b = plan(auth, lines=[{"kind": "card", "ref_id": s["id"], "amount": "2000"}, {"kind": "other", "label": "A", "amount": "100"}]).json()
    keep, drop = b["lines"]
    done(auth, keep["id"])
    r = auth.put(
        f"{PLANS}/{b['id']}/lines",
        json=[
            {"id": keep["id"], "kind": "card", "ref_id": s["id"], "amount": "2000"},
            {"kind": "other", "label": "B", "amount": "50"},
        ],
        headers=h(auth),
    )
    assert r.status_code == 200
    out = r.json()
    assert [ln["label"] for ln in out["lines"]] == ["Slice", "B"]
    assert out["lines"][0]["id"] == keep["id"] and out["lines"][0]["done"] is True
    assert out["planned"] == "2050.00" and out["done"] == "2000.00"
    assert drop["id"] not in [ln["id"] for ln in out["lines"]]


def test_put_cannot_drop_or_change_done_line(auth):
    s = card(auth)
    b = plan(auth, lines=[{"kind": "card", "ref_id": s["id"], "amount": "2000"}]).json()
    line = b["lines"][0]
    done(auth, line["id"])
    assert auth.put(f"{PLANS}/{b['id']}/lines", json=[], headers=h(auth)).status_code == 409
    changed = [{"id": line["id"], "kind": "card", "ref_id": s["id"], "amount": "1"}]
    assert auth.put(f"{PLANS}/{b['id']}/lines", json=changed, headers=h(auth)).status_code == 409


def test_put_foreign_line_id_422_and_invalid_leaves_plan(auth):
    b = plan(auth, lines=[{"kind": "other", "label": "A", "amount": "10"}]).json()
    r = auth.put(f"{PLANS}/{b['id']}/lines", json=[{"id": str(uuid.uuid4()), "kind": "other", "label": "x", "amount": "1"}], headers=h(auth))
    assert r.status_code == 422
    r = auth.put(f"{PLANS}/{b['id']}/lines", json=[{"kind": "other", "amount": "1"}], headers=h(auth))
    assert r.status_code == 422
    assert [ln["label"] for ln in auth.get(PLANS).json()[0]["lines"]] == ["A"]
    assert auth.put(f"{PLANS}/{uuid.uuid4()}/lines", json=[], headers=h(auth)).status_code == 404


# --- label snapshot ---


def test_label_snapshot_survives_ref_deletion(auth):
    s = card(auth, "Slice")
    p = pot(auth)
    plan(auth, lines=[{"kind": "card", "ref_id": s["id"], "amount": "100"}, {"kind": "pot", "ref_id": p["id"], "amount": "50"}])
    assert auth.delete(f"/api/payment-methods/{s['id']}", headers=h(auth)).status_code == 200
    assert auth.delete(f"{POTS}/{p['id']}", headers=h(auth)).status_code == 200
    lines = auth.get(PLANS).json()[0]["lines"]
    assert [(ln["label"], ln["ref_id"]) for ln in lines] == [("Slice", None), ("Emergency fund", None)]


def test_renaming_ref_does_not_change_label(auth):
    p = pot(auth, "Old name")
    plan(auth, lines=[{"kind": "pot", "ref_id": p["id"], "amount": "5"}])
    auth.patch(f"{POTS}/{p['id']}", json={"name": "New name"}, headers=h(auth))
    assert auth.get(PLANS).json()[0]["lines"][0]["label"] == "Old name"


# --- done / undo ---


def test_card_line_tick_and_untick(auth):
    s = card(auth)
    b = plan(auth, lines=[{"kind": "card", "ref_id": s["id"], "amount": "2000"}]).json()
    r = done(auth, b["lines"][0]["id"])
    assert r.status_code == 200 and r.json()["lines"][0]["done"] is True and r.json()["done"] == "2000.00"
    r = undo(auth, b["lines"][0]["id"])
    assert r.status_code == 200 and r.json()["lines"][0]["done"] is False and r.json()["done"] == "0.00"


def test_done_unknown_line_404_and_idempotent(auth):
    assert done(auth, uuid.uuid4()).status_code == 404
    assert undo(auth, uuid.uuid4()).status_code == 404
    b = plan(auth, lines=[{"kind": "other", "label": "x", "amount": "5"}]).json()
    lid = b["lines"][0]["id"]
    assert undo(auth, lid).status_code == 200  # not done: no-op
    done(auth, lid)
    assert done(auth, lid).json()["done"] == "5.00"


def test_pot_line_writes_and_undo_removes_entry(auth):
    p = pot(auth, opening_balance="1000")
    b = plan(auth, lines=[{"kind": "pot", "ref_id": p["id"], "amount": "2200"}]).json()
    lid = b["lines"][0]["id"]
    done(auth, lid, "2026-12-22")
    d = pot_detail(auth, p["id"])
    assert d["balance"] == "3200.00"
    e = next(x for x in d["entries"] if x["source"] == "plan")
    assert e["amount"] == "2200.00" and e["happened_on"] == "2026-12-22"
    assert auth.delete(f"/api/savings/entries/{e['id']}", headers=h(auth)).status_code == 409
    undo(auth, lid)
    d = pot_detail(auth, p["id"])
    assert d["balance"] == "1000.00" and all(x["source"] != "plan" for x in d["entries"])
    done(auth, lid)  # tick again after undo works
    assert pot_detail(auth, p["id"])["balance"] == "3200.00"


def test_double_tick_writes_one_entry(auth):
    p = pot(auth)
    lid = plan(auth, lines=[{"kind": "pot", "ref_id": p["id"], "amount": "10"}]).json()["lines"][0]["id"]
    done(auth, lid)
    done(auth, lid)
    assert pot_detail(auth, p["id"])["balance"] == "10.00"


def test_pot_line_for_deleted_pot_422(auth):
    p = pot(auth)
    lid = plan(auth, lines=[{"kind": "pot", "ref_id": p["id"], "amount": "10"}]).json()["lines"][0]["id"]
    auth.delete(f"{POTS}/{p['id']}", headers=h(auth))
    assert done(auth, lid).status_code == 422
    assert auth.get(PLANS).json()[0]["lines"][0]["done"] is False


def test_iou_line_records_repayment_and_undo_reverses(auth):
    it = owe_item(auth, amount="800")
    lid = plan(auth, lines=[{"kind": "iou", "ref_id": it["id"], "amount": "500"}]).json()["lines"][0]["id"]
    done(auth, lid, "2026-12-22")
    pid = it["person_id"]
    got = auth.get(f"/api/ious/people/{pid}").json()["items"][0]
    assert got["repaid"] == "500.00" and got["remaining"] == "300.00"
    rep = got["repayments"][0]
    assert rep["paid_on"] == "2026-12-22" and rep["note"].startswith("You paid")
    undo(auth, lid)
    got = auth.get(f"/api/ious/people/{pid}").json()["items"][0]
    assert got["repaid"] == "0.00" and got["repayments"] == []


def test_iou_line_over_remaining_422(auth):
    it = owe_item(auth, amount="100")
    lid = plan(auth, lines=[{"kind": "iou", "ref_id": it["id"], "amount": "500"}]).json()["lines"][0]["id"]
    assert done(auth, lid).status_code == 422
    assert auth.get(f"/api/ious/people/{it['person_id']}").json()["items"][0]["repaid"] == "0.00"


def test_iou_line_undo_after_repayment_deleted_by_hand(auth):
    it = owe_item(auth, amount="800")
    lid = plan(auth, lines=[{"kind": "iou", "ref_id": it["id"], "amount": "500"}]).json()["lines"][0]["id"]
    done(auth, lid)
    rep = auth.get(f"/api/ious/people/{it['person_id']}").json()["items"][0]["repayments"][0]
    auth.delete(f"/api/ious/repayments/{rep['id']}", headers=h(auth))
    assert undo(auth, lid).status_code == 200


def test_delete_plan_keeps_done_side_effects(auth):
    p = pot(auth)
    b = plan(auth, lines=[{"kind": "pot", "ref_id": p["id"], "amount": "10"}]).json()
    done(auth, b["lines"][0]["id"])
    assert auth.delete(f"{PLANS}/{b['id']}", headers=h(auth)).status_code == 204
    d = pot_detail(auth, p["id"])
    assert d["balance"] == "10.00" and d["entries"][0]["source"] == "manual"


def test_plan_defaults_use_ist_today(auth, monkeypatch):
    from datetime import date

    monkeypatch.setattr("app.savings.plans_service.today_ist", lambda: date(2026, 12, 22))
    b = plan(auth).json()
    assert b["made_on"] == "2026-12-22" and b["title"] == "Plan · 22 Dec"


def test_put_lines_keeps_line_whose_ref_was_deleted(auth):
    s = card(auth, "Slice")
    p = pot(auth)
    b = plan(auth, lines=[
        {"kind": "card", "ref_id": s["id"], "amount": "100"},
        {"kind": "pot", "ref_id": p["id"], "amount": "50"},
    ]).json()
    auth.delete(f"/api/payment-methods/{s['id']}", headers=h(auth))
    auth.delete(f"{POTS}/{p['id']}", headers=h(auth))
    lines = auth.get(PLANS).json()[0]["lines"]
    body = [{"id": ln["id"], "kind": ln["kind"], "ref_id": ln["ref_id"], "amount": ln["amount"]} for ln in lines]
    body[0]["amount"] = "120"
    body.append({"kind": "other", "label": "Rent", "amount": "10"})
    r = auth.put(f"{PLANS}/{b['id']}/lines", json=body, headers=h(auth))
    assert r.status_code == 200, r.text
    assert [(ln["label"], ln["ref_id"], ln["amount"]) for ln in r.json()["lines"]] == [
        ("Slice", None, "120.00"), ("Emergency fund", None, "50.00"), ("Rent", None, "10.00")
    ]
