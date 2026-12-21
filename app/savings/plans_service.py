import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.ious.repository import IouRepository
from app.payment_methods.repository import PaymentMethodRepository
from app.savings.models import CashPlan, CashPlanLine
from app.savings.plans_repository import PlanRepository
from app.savings.plans_schemas import LineIn, LineOut, PlanCreate, PlanOut, PlanUpdate
from app.savings.repository import SavingsRepository
from app.shared.billing import today_ist
from app.shared.enums import IouDirection

ZERO = Decimal("0.00")


class PlanNotFound(Exception):
    pass


class LineNotFound(Exception):
    pass


class PlanConflict(Exception):
    """Maps to 409."""


class InvalidPlan(Exception):
    """Business-rule violation; maps to 422."""


@dataclass
class Repos:
    plans: PlanRepository
    methods: PaymentMethodRepository
    pots: SavingsRepository
    ious: IouRepository


# --- presentation ---


def _line_out(line: CashPlanLine) -> LineOut:
    return LineOut(
        id=line.id,
        kind=line.kind,
        ref_id=line.ref_id,
        label=line.label,
        amount=line.amount,
        done=line.done_at is not None,
    )


def plan_out(plan: CashPlan) -> PlanOut:
    planned = sum((ln.amount for ln in plan.lines), ZERO)
    done = sum((ln.amount for ln in plan.lines if ln.done_at is not None), ZERO)
    return PlanOut(
        id=plan.id,
        title=plan.title,
        available=plan.available,
        made_on=plan.made_on,
        closed=plan.closed_at is not None,
        planned=planned,
        left=plan.available - planned,
        done=done,
        lines=[_line_out(ln) for ln in plan.lines],
    )


# --- helpers ---


def get_plan(r: Repos, plan_id: uuid.UUID) -> CashPlan:
    plan = r.plans.get_plan(plan_id)
    if plan is None:
        raise PlanNotFound
    return plan


def _default_title(day: date) -> str:
    return f"Plan · {day.day} {day:%b}"


def _resolve(r: Repos, line: LineIn) -> dict:
    """Validate a line and snapshot its label; returns the column values for the line."""
    fields: dict = {
        "kind": line.kind,
        "amount": line.amount,
        "payment_method_id": None,
        "pot_id": None,
        "iou_item_id": None,
    }
    if line.kind == "other":
        if line.ref_id is not None:
            raise InvalidPlan("An 'other' line has no ref_id")
        if not line.label:
            raise InvalidPlan("An 'other' line needs a label")
        fields["label"] = line.label
        return fields
    if line.ref_id is None:
        raise InvalidPlan(f"A '{line.kind}' line needs a ref_id")
    if line.kind == "card":
        method = r.methods.get(line.ref_id)
        if method is None:
            raise InvalidPlan("Unknown card")
        fields["payment_method_id"] = method.id
        derived = method.display_name
    elif line.kind == "pot":
        pot = r.pots.get_pot(line.ref_id)
        if pot is None:
            raise InvalidPlan("Unknown pot")
        fields["pot_id"] = pot.id
        derived = pot.name
    else:
        item = r.ious.get_item(line.ref_id)
        if item is None:
            raise InvalidPlan("Unknown Paisa Vasool item")
        if item.direction != IouDirection.i_owe:
            raise InvalidPlan("Only an item you have to pay can be paid from a plan")
        fields["iou_item_id"] = item.id
        derived = f"{item.person.name} · {item.title}"
    fields["label"] = (line.label or derived)[:60]
    return fields


def _orphaned(old: CashPlanLine, line: LineIn) -> bool:
    """An existing card/pot/iou line whose target is gone and that the client sends back without a ref."""
    return (
        line.kind == old.kind
        and old.kind != "other"
        and line.ref_id is None
        and old.payment_method_id is None
        and old.pot_id is None
        and old.iou_item_id is None
    )


def _same_target(existing: CashPlanLine, fields: dict) -> bool:
    return (
        existing.kind == fields["kind"]
        and existing.payment_method_id == fields["payment_method_id"]
        and existing.pot_id == fields["pot_id"]
        and existing.iou_item_id == fields["iou_item_id"]
        and existing.amount == fields["amount"]
    )


# --- plans ---


def list_plans(r: Repos, open_: bool | None) -> list[PlanOut]:
    return [plan_out(p) for p in r.plans.list_plans(open_)]


def create_plan(r: Repos, data: PlanCreate) -> PlanOut:
    if r.plans.open_plan() is not None:
        raise PlanConflict("There is already an open plan; close it first")
    resolved = [_resolve(r, ln) for ln in data.lines]  # validate everything before writing
    today = today_ist()
    plan = r.plans.add_plan(data.title or _default_title(today), data.available, today)
    for i, fields in enumerate(resolved):
        r.plans.add_line(plan, sort=i, **fields)
    r.plans.refresh_lines(plan)
    return plan_out(plan)


def update_plan(r: Repos, plan_id: uuid.UUID, data: PlanUpdate) -> PlanOut:
    plan = get_plan(r, plan_id)
    changes = data.model_dump(exclude_unset=True)
    if "closed" in changes:
        closed = changes.pop("closed")
        if closed:
            changes["closed_at"] = plan.closed_at or _now()
        else:
            other = r.plans.open_plan()
            if other is not None and other.id != plan.id:
                raise PlanConflict("There is already an open plan; close it first")
            changes["closed_at"] = None
    r.plans.update_plan(plan, changes)
    return plan_out(plan)


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def delete_plan(r: Repos, plan_id: uuid.UUID) -> None:
    """Delete the plan. Anything its ticked lines already wrote (pot entries, repayments) stays."""
    r.plans.delete_plan(get_plan(r, plan_id))


def replace_lines(r: Repos, plan_id: uuid.UUID, lines: list[LineIn]) -> PlanOut:
    plan = get_plan(r, plan_id)
    existing = {ln.id: ln for ln in plan.lines}
    keep_ids = {ln.id for ln in lines if ln.id is not None}
    if len(keep_ids) != sum(1 for ln in lines if ln.id is not None):
        raise InvalidPlan("A line id appears twice")
    for line_id in keep_ids:
        if line_id not in existing:
            raise InvalidPlan("Unknown line id")
    prepared: list[tuple[CashPlanLine | None, dict]] = []
    for ln in lines:
        old = existing.get(ln.id) if ln.id is not None else None
        if old is not None and _orphaned(old, ln):
            # its card/pot/item was deleted: keep the snapshot label and the empty link
            fields = {
                "kind": old.kind, "amount": ln.amount, "payment_method_id": None, "pot_id": None,
                "iou_item_id": None, "label": (ln.label or old.label)[:60],
            }
        else:
            fields = _resolve(r, ln)
        if old is not None:
            if ln.label is None:
                fields["label"] = old.label  # keep the snapshot
            if old.done_at is not None and not _same_target(old, fields):
                raise PlanConflict("A ticked line cannot be changed; untick it first")
        prepared.append((old, fields))
    for line_id, old in existing.items():
        if line_id not in keep_ids and old.done_at is not None:
            raise PlanConflict("A ticked line cannot be removed; untick it first")
    for line_id, old in existing.items():
        if line_id not in keep_ids:
            r.plans.delete_line(old)
    for i, (old, fields) in enumerate(prepared):
        if old is None:
            r.plans.add_line(plan, sort=i, **fields)
        else:
            r.plans.update_line(old, {**fields, "sort": i})
    r.plans.refresh_lines(plan)
    return plan_out(plan)


# --- done / undo ---


def _get_line(r: Repos, line_id: uuid.UUID) -> CashPlanLine:
    line = r.plans.get_line(line_id, lock=True)  # a double tap waits here, then sees done_at set
    if line is None:
        raise LineNotFound
    return line


def mark_done(r: Repos, line_id: uuid.UUID, on: date) -> PlanOut:
    line = _get_line(r, line_id)
    plan = get_plan(r, line.plan_id)
    if line.done_at is not None:
        return plan_out(plan)  # already ticked: no second side effect
    changes: dict = {"done_at": on}
    if line.kind == "pot":
        if line.pot_id is None:
            raise InvalidPlan("That pot no longer exists")
        r.pots.add_entry(line.pot_id, line.amount, on, f"Cash plan · {plan.title}"[:200], plan_line_id=line.id)
    elif line.kind == "iou":
        item = r.ious.get_item(line.iou_item_id, lock=True) if line.iou_item_id else None
        if item is None:
            raise InvalidPlan("That Paisa Vasool item no longer exists")
        if item.direction != IouDirection.i_owe:
            raise InvalidPlan("That item is not one you have to pay")
        if line.amount > item.remaining:
            raise InvalidPlan("This is more than what remains on the item")
        repayment = r.ious.add_repayment(item, line.amount, on, f"You paid {item.person.name} · {item.title}"[:200])
        changes["iou_repayment_id"] = repayment.id
    r.plans.update_line(line, changes)
    return plan_out(plan)


def undo_done(r: Repos, line_id: uuid.UUID) -> PlanOut:
    line = _get_line(r, line_id)
    plan = get_plan(r, line.plan_id)
    if line.done_at is None:
        return plan_out(plan)
    if line.kind == "pot":
        r.pots.delete_entries_for_plan_line(line.id)
    elif line.kind == "iou" and line.iou_repayment_id is not None:
        repayment = r.ious.get_repayment(line.iou_repayment_id)
        if repayment is not None:  # may already have been deleted by hand
            r.ious.delete_repayment(repayment)
    r.plans.update_line(line, {"done_at": None, "iou_repayment_id": None})
    return plan_out(plan)
