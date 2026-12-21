from app.core.db import DbSession
from app.savings.repository import SavingsRepository


def get_savings_repo(db: DbSession) -> SavingsRepository:
    return SavingsRepository(db)
