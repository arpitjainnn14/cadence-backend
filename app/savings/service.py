import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.savings.models import PotEntry, SavingsPot
from app.savings.repository import SavingsRepository
from app.shared.billing import today_ist
from app.savings.schemas import (
    BalanceSet,
    EntryCreate,
    EntryOut,
    LentItemOut,
    PotCreate,
    PotDetailOut,
    PotOut,
    PotUpdate,
    SummaryOut,
)

ZERO = Decimal("0.00")


class PotNotFound(Exception):
    pass


class EntryNotFound(Exception):
    pass


class DuplicatePot(Exception):
    pass


class EntryLocked(Exception):
    """The entry was written by an IOU repayment or a cash plan; undo it there. Maps to 409."""


# --- presentation ---


def _lent(repo: SavingsRepository, pot_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[LentItemOut]]:
    out: dict[uuid.UUID, list[LentItemOut]] = {}
    for item in repo.lent_items(pot_ids):
        if item.settled:
            continue
        out.setdefault(item.savings_pot_id, []).append(
            LentItemOut(iou_item_id=item.id, person_name=item.person.name, title=item.title, remaining=item.remaining)
        )
    return out


def _pot_fields(pot: SavingsPot, balance: Decimal, lent: list[LentItemOut]) -> dict:
    lent_out = sum((i.remaining for i in lent), ZERO)
    total = balance + lent_out
    return {
        "id": pot.id,
        "name": pot.name,
        "place": pot.place,
        "color": pot.color,
        "target": pot.target,
        "note": pot.note,
        "balance": balance,
        "lent_out": lent_out,
        "total": total,
        "progress": float(total / pot.target) if pot.target else None,
        "lent_items": lent,
    }


def pots_out(repo: SavingsRepository, pots: list[SavingsPot]) -> list[PotOut]:
    ids = [p.id for p in pots]
    balances = repo.balances(ids)
    lent = _lent(repo, ids)
    return [PotOut(**_pot_fields(p, balances.get(p.id, ZERO), lent.get(p.id, []))) for p in pots]


def _entry_out(entry: PotEntry) -> EntryOut:
    return EntryOut(
        id=entry.id, amount=entry.amount, happened_on=entry.happened_on, note=entry.note, source=entry.source
    )


def pot_detail(repo: SavingsRepository, pot: SavingsPot) -> PotDetailOut:
    base = pots_out(repo, [pot])[0]
    return PotDetailOut(**base.model_dump(), entries=[_entry_out(e) for e in repo.entries(pot.id)])


# --- pots ---


def get_pot(repo: SavingsRepository, pot_id: uuid.UUID) -> SavingsPot:
    pot = repo.get_pot(pot_id)
    if pot is None:
        raise PotNotFound
    return pot


def list_pots(repo: SavingsRepository) -> list[PotOut]:
    return pots_out(repo, repo.list_pots())


def get_pot_detail(repo: SavingsRepository, pot_id: uuid.UUID) -> PotDetailOut:
    return pot_detail(repo, get_pot(repo, pot_id))


def create_pot(repo: SavingsRepository, data: PotCreate) -> PotOut:
    if repo.find_pot_by_name(data.name) is not None:
        raise DuplicatePot
    try:
        pot = repo.add_pot(name=data.name, place=data.place, color=data.color, target=data.target, note=data.note)
    except IntegrityError:  # a double submit won the race on the unique name
        raise DuplicatePot from None
    if data.opening_balance:
        repo.add_entry(pot.id, data.opening_balance, today_ist(), "Opening balance")
    return pots_out(repo, [pot])[0]


def update_pot(repo: SavingsRepository, pot_id: uuid.UUID, data: PotUpdate) -> PotOut:
    pot = get_pot(repo, pot_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes:
        clash = repo.find_pot_by_name(changes["name"])
        if clash is not None and clash.id != pot.id:
            raise DuplicatePot
    if "archived" in changes:
        archived = changes.pop("archived")
        changes["archived_at"] = (pot.archived_at or datetime.now(UTC)) if archived else None
    try:
        repo.update_pot(pot, changes)
    except IntegrityError:
        raise DuplicatePot from None
    return pots_out(repo, [pot])[0]


def delete_pot(repo: SavingsRepository, pot_id: uuid.UUID) -> int:
    return repo.delete_pot(get_pot(repo, pot_id))


# --- entries ---


def add_entry(repo: SavingsRepository, pot_id: uuid.UUID, data: EntryCreate) -> PotDetailOut:
    pot = get_pot(repo, pot_id)
    repo.add_entry(pot.id, data.amount, data.happened_on, data.note)
    return pot_detail(repo, pot)


def set_balance(repo: SavingsRepository, pot_id: uuid.UUID, data: BalanceSet) -> PotDetailOut:
    pot = get_pot(repo, pot_id)
    current = repo.balances([pot.id]).get(pot.id, ZERO)
    diff = data.balance - current
    if diff != 0:
        repo.add_entry(pot.id, diff, data.happened_on, f"Set balance to {data.balance:.2f}")
    return pot_detail(repo, pot)


def delete_entry(repo: SavingsRepository, entry_id: uuid.UUID) -> PotDetailOut:
    entry = repo.get_entry(entry_id)
    if entry is None:
        raise EntryNotFound
    if entry.source != "manual":
        raise EntryLocked
    pot = get_pot(repo, entry.pot_id)
    repo.delete_entry(entry)
    return pot_detail(repo, pot)


# --- summary ---


def summary(repo: SavingsRepository) -> SummaryOut:
    pots = pots_out(repo, repo.list_pots())
    return SummaryOut(
        saved=sum((p.total for p in pots), ZERO), returning=sum((p.lent_out for p in pots), ZERO)
    )
