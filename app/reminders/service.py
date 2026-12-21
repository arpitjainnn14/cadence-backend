import logging
from collections.abc import Callable
from datetime import date, timedelta
from urllib.parse import urlparse

from pywebpush import WebPushException

from app.ious.models import IouItem
from app.ious.repository import IouRepository
from app.payment_methods.repository import PaymentMethodRepository
from app.reminders.models import PushSubscription
from app.reminders.repository import IouReminderLogRepository, PushSubscriptionRepository, ReminderLogRepository
from app.shared.billing import next_renewal
from app.shared.enums import Currency, IouDirection, SubscriptionStatus
from app.shared.money import format_inr, format_usd
from app.subscriptions.models import Subscription
from app.subscriptions.repository import SubscriptionRepository

logger = logging.getLogger("app.reminders")

Sender = Callable[[PushSubscription, dict], None]
GONE_STATUSES = {404, 410}
REMINDER_DAYS = 2


def _describe(push_sub: PushSubscription) -> str:
    """Subscription id and endpoint host only (the full endpoint is a bearer capability)."""
    return f"{push_sub.id} ({urlparse(push_sub.endpoint).hostname})"


def send_to_all(
    push_repo: PushSubscriptionRepository,
    sender: Sender,
    payload: dict,
    targets: list[PushSubscription] | None = None,
) -> tuple[int, int]:
    """Send `payload` to every push subscription. Returns (sent, removed).

    Subscriptions the push service reports gone (404/410) are deleted. Other failures are
    logged and skipped, so one bad endpoint never blocks the rest.
    """
    sent = removed = 0
    for push_sub in list(push_repo.list() if targets is None else targets):
        try:
            sender(push_sub, payload)
            sent += 1
        except WebPushException as exc:
            if exc.status_code in GONE_STATUSES:
                push_repo.delete(push_sub)
                if targets is not None:
                    targets.remove(push_sub)
                removed += 1
            else:
                logger.warning("push failed for %s: %s", _describe(push_sub), exc)
        except Exception as exc:  # network errors etc.: never abort the run
            logger.warning("push failed for %s: %s", _describe(push_sub), exc)
    return sent, removed


def _body(sub: Subscription, method_name: str | None) -> str:
    amount = format_usd(sub.amount) if sub.currency == Currency.USD else format_inr(sub.amount)
    return f"{sub.merchant_name} renews in {REMINDER_DAYS} days · {amount} · {method_name or 'no card'}"


def _iou_payload(item: IouItem) -> dict:
    name = item.person.name
    amount = format_inr(item.remaining)
    if item.direction == IouDirection.they_owe:
        body = f"{name}'s {amount} is due back today"
    else:
        body = f"Pay {name} {amount} today"
    return {"title": name, "body": body, "url": "/ious"}


def run_reminders(
    subs: SubscriptionRepository,
    push_repo: PushSubscriptionRepository,
    reminder_log: ReminderLogRepository,
    payment_methods: PaymentMethodRepository,
    today: date,
    sender: Sender,
    ious: IouRepository | None = None,
    iou_log: IouReminderLogRepository | None = None,
) -> dict[str, int]:
    """Remind about active subscriptions renewing exactly 2 days from `today`.

    The job is scheduled 3x daily (09:00, 13:00, 18:00 IST). Each (subscription, renewal date) is claimed in the
    reminder log before sending, so concurrent runs cannot both send it. The claim is kept only if at least one
    delivery succeeded, so a success is never resent. If no delivery succeeded (every send failed, the endpoints
    were gone, or there are no push subscriptions) the claim is released and the next run that day retries it.
    Open IOU items due `today` are reminded the same way (own log, same claim/release rules).
    If the request raises mid-run, the claims roll back but sends already made stay sent, so a same-day re-run
    may duplicate.
    """
    target = today + timedelta(days=REMINDER_DAYS)
    due = sent = removed = 0
    targets = push_repo.list()
    for sub in subs.list(status=SubscriptionStatus.active):
        if next_renewal(sub.billing_anchor_date, sub.billing_cycle, today) != target:
            continue
        if not reminder_log.claim(sub.id, target):
            continue
        due += 1
        method = payment_methods.get(sub.payment_method_id) if sub.payment_method_id else None
        payload = {"title": sub.merchant_name, "body": _body(sub, method.display_name if method else None), "url": "/"}
        s, r = send_to_all(push_repo, sender, payload, targets)
        sent += s
        removed += r
        if s == 0:
            reminder_log.release(sub.id, target)
    if ious is not None and iou_log is not None:
        for item in ious.open_items_due_on(today):
            if item.settled or not iou_log.claim(item.id, today):
                continue
            due += 1
            s, r = send_to_all(push_repo, sender, _iou_payload(item), targets)
            sent += s
            removed += r
            if s == 0:
                iou_log.release(item.id, today)
    return {"due": due, "sent": sent, "removed": removed}
