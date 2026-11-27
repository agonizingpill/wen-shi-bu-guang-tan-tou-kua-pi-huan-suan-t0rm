from datetime import date

from pydantic import BaseModel, Field

from .constants import Mode


class PatrolReadingEntry(BaseModel):
    probe_id: int = Field(gt=0)
    day: date
    mode: Mode
    minute: int = Field(ge=0, le=1439)
    reference_lux: float = Field(ge=0, le=100000, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=180)


class DriftConfirmationEntry(BaseModel):
    probe_id: int = Field(gt=0)
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    note: str | None = Field(default=None, max_length=180)
