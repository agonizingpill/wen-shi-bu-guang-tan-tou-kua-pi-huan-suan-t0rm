from datetime import date

from fastapi import APIRouter

from .auth import CanCapture, Current, Db, Supervisor
from .constants import Mode
from .drift_schema import DriftConfirmationEntry, PatrolReadingEntry
from .drift_service import confirm, record_patrol, scan

router = APIRouter(prefix="/drift", tags=["巡检漂移"])


@router.get("")
def view(db: Db, _operator: Current, probe_id: int | None = None, day: date | None = None,
         mode: Mode | None = None):
    return scan(db, probe_id, day, mode)


@router.post("/readings", status_code=201)
def add_patrol(data: PatrolReadingEntry, db: Db, operator: CanCapture):
    return record_patrol(db, data, operator.username)


@router.post("/confirmations", status_code=201)
def add_confirmation(data: DriftConfirmationEntry, db: Db, operator: Supervisor):
    return confirm(db, data, operator.username)
