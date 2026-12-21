import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.auth.deps import current_user
from app.savings import service
from app.savings.deps import get_savings_repo
from app.savings.repository import SavingsRepository
from app.savings.schemas import (
    BalanceSet,
    EntryCreate,
    PotCreate,
    PotDeleted,
    PotDetailOut,
    PotOut,
    PotUpdate,
    SummaryOut,
)

router = APIRouter(prefix="/api/savings", tags=["savings"], dependencies=[Depends(current_user)])

Repo = Annotated[SavingsRepository, Depends(get_savings_repo)]


def _call(fn, *args):
    """Run a service function, mapping its domain errors to HTTP errors."""
    try:
        return fn(*args)
    except service.PotNotFound:
        raise HTTPException(status_code=404, detail="Pot not found") from None
    except service.EntryNotFound:
        raise HTTPException(status_code=404, detail="Entry not found") from None
    except service.DuplicatePot:
        raise HTTPException(status_code=409, detail="A pot with that name already exists") from None
    except service.EntryLocked:
        raise HTTPException(status_code=409, detail="This entry came from a Paisa Vasool repayment or a cash plan; undo it there") from None


@router.get("/summary", response_model=SummaryOut)
def get_summary(repo: Repo) -> SummaryOut:
    return service.summary(repo)


@router.get("/pots", response_model=list[PotOut])
def list_pots(repo: Repo) -> list[PotOut]:
    return service.list_pots(repo)


@router.post("/pots", status_code=201, response_model=PotOut)
def create_pot(data: PotCreate, repo: Repo) -> PotOut:
    return _call(service.create_pot, repo, data)


@router.get("/pots/{pot_id}", response_model=PotDetailOut)
def get_pot(pot_id: uuid.UUID, repo: Repo) -> PotDetailOut:
    return _call(service.get_pot_detail, repo, pot_id)


@router.patch("/pots/{pot_id}", response_model=PotOut)
def update_pot(pot_id: uuid.UUID, data: PotUpdate, repo: Repo) -> PotOut:
    return _call(service.update_pot, repo, pot_id, data)


@router.delete("/pots/{pot_id}", response_model=PotDeleted)
def delete_pot(pot_id: uuid.UUID, repo: Repo) -> PotDeleted:
    return PotDeleted(deleted_entries=_call(service.delete_pot, repo, pot_id))


@router.post("/pots/{pot_id}/entries", status_code=201, response_model=PotDetailOut)
def add_entry(pot_id: uuid.UUID, data: EntryCreate, repo: Repo) -> PotDetailOut:
    return _call(service.add_entry, repo, pot_id, data)


@router.post("/pots/{pot_id}/balance", status_code=201, response_model=PotDetailOut)
def set_balance(pot_id: uuid.UUID, data: BalanceSet, repo: Repo) -> PotDetailOut:
    return _call(service.set_balance, repo, pot_id, data)


@router.delete("/entries/{entry_id}", response_model=PotDetailOut)
def delete_entry(entry_id: uuid.UUID, repo: Repo) -> PotDetailOut:
    return _call(service.delete_entry, repo, entry_id)
