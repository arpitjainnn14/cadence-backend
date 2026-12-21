from app.core.db import DbSession
from app.ious.repository import IouRepository


def get_iou_repo(db: DbSession) -> IouRepository:
    return IouRepository(db)
