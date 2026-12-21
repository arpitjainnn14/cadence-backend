from datetime import date
from decimal import Decimal

import pytest
from pywebpush import WebPushException

from app.ious.repository import IouRepository
from app.reminders import service
from app.reminders.repository import IouReminderLogRepository
from app.shared.enums import IouDirection
from tests.test_reminders import FakeSender, add_push, repos as base_repos  # noqa: F401

TODAY = date(2026, 12, 21)


@pytest.fixture
def repos(base_repos, db):  # noqa: F811
    return {**base_repos, "ious": IouRepository(db), "iou_log": IouReminderLogRepository(db)}


def run(repos, sender, today=TODAY):
    return service.run_reminders(
        repos["subs"], repos["push"], repos["log"], repos["methods"], today, sender,
        ious=repos["ious"], iou_log=repos["iou_log"],
    )


def add_iou(repos, name="Adi", direction=IouDirection.they_owe, amount="2400", due_on=TODAY, title="Dinner"):
    person = repos["ious"].find_person_by_name(name) or repos["ious"].add_person(name, None)
    return repos["ious"].add_item(
        person, direction=direction, title=title, amount=Decimal(amount), happened_on=date(2026, 12, 1), due_on=due_on
    )


def test_they_owe_copy(repos):
    add_iou(repos)
    add_push(repos)
    sender = FakeSender()
    assert run(repos, sender) == {"due": 1, "sent": 1, "removed": 0}
    assert sender.calls == [("https://push.example/a", {"title": "Adi", "body": "Adi's ₹2,400 is due back today", "url": "/ious"})]


def test_i_owe_copy_uses_remaining(repos):
    item = add_iou(repos, "Aman", IouDirection.i_owe, "1800")
    repos["ious"].add_repayment(item, Decimal("1000"), date(2026, 12, 10), None)
    add_push(repos)
    sender = FakeSender()
    run(repos, sender)
    assert sender.calls[0][1] == {"title": "Aman", "body": "Pay Aman ₹800 today", "url": "/ious"}


def test_sent_once_across_runs(repos):
    add_iou(repos)
    add_push(repos)
    sender = FakeSender()
    assert run(repos, sender)["sent"] == 1
    assert run(repos, sender) == {"due": 0, "sent": 0, "removed": 0}
    assert len(sender.calls) == 1


def test_only_due_today(repos):
    add_iou(repos, "Tomorrow", due_on=date(2026, 12, 22))
    add_iou(repos, "Yesterday", due_on=date(2026, 12, 20))
    add_iou(repos, "NoDue", due_on=None)
    add_push(repos)
    sender = FakeSender()
    assert run(repos, sender) == {"due": 0, "sent": 0, "removed": 0}
    assert sender.calls == []


def test_settled_not_sent(repos):
    item = add_iou(repos)
    repos["ious"].add_repayment(item, Decimal("2400"), date(2026, 12, 10), None)
    add_push(repos)
    sender = FakeSender()
    assert run(repos, sender) == {"due": 0, "sent": 0, "removed": 0}
    assert sender.calls == []


def test_failure_releases_claim_and_retries(repos):
    add_iou(repos)
    add_push(repos)
    failing = FakeSender(error=RuntimeError("network"))
    assert run(repos, failing) == {"due": 1, "sent": 0, "removed": 0}
    ok = FakeSender()
    assert run(repos, ok) == {"due": 1, "sent": 1, "removed": 0}


def test_no_push_subscriptions_releases_claim(repos):
    add_iou(repos)
    assert run(repos, FakeSender()) == {"due": 1, "sent": 0, "removed": 0}
    add_push(repos)
    assert run(repos, FakeSender())["sent"] == 1


def test_gone_endpoint_removed(repos):
    add_iou(repos)
    add_push(repos)
    add_push(repos, "https://push.example/b")
    sender = FakeSender(fail={"https://push.example/b": 410})
    assert run(repos, sender) == {"due": 1, "sent": 1, "removed": 1}


def test_counts_include_subscriptions_and_ious(repos):
    from tests.test_reminders import add_sub

    add_sub(repos, billing_anchor_date=date(2025, 12, 23))  # renews TODAY + 2
    add_iou(repos)
    add_push(repos)
    sender = FakeSender()
    assert run(repos, sender) == {"due": 2, "sent": 2, "removed": 0}
    assert {c[1]["title"] for c in sender.calls} == {"Netflix", "Adi"}


def test_existing_call_without_ious_still_works(repos):
    add_iou(repos)
    add_push(repos)
    sender = FakeSender()
    out = service.run_reminders(repos["subs"], repos["push"], repos["log"], repos["methods"], TODAY, sender)
    assert out == {"due": 0, "sent": 0, "removed": 0}


def test_endpoint_sends_iou_reminders(client, db, monkeypatch):
    from app.core.config import Settings, get_settings
    from app.reminders.deps import get_push_sender

    sent = []
    client.app.dependency_overrides[get_push_sender] = lambda: (lambda sub, payload: sent.append(payload))
    client.app.dependency_overrides[get_settings] = lambda: Settings(scheduler_secret="s3", cookie_secure=False)
    monkeypatch.setattr("app.reminders.router.today_ist", lambda: TODAY)
    repo = IouRepository(db)
    person = repo.add_person("Adi", None)
    repo.add_item(person, direction=IouDirection.they_owe, title="x", amount=Decimal("2400"), happened_on=TODAY, due_on=TODAY)
    from app.reminders.repository import PushSubscriptionRepository

    PushSubscriptionRepository(db).upsert("https://push.example/a", "p", "a")
    r = client.post("/api/internal/run-reminders", headers={"X-Scheduler-Secret": "s3"})
    assert r.status_code == 200 and r.json() == {"due": 1, "sent": 1, "removed": 0}
    assert sent[0]["body"] == "Adi's ₹2,400 is due back today"
