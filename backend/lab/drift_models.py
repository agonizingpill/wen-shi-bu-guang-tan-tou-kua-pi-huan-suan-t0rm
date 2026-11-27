from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, JSON, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class PatrolReading(Base):
    """巡检时用基准表复核同一测量分钟得到的基准亮度，允许晚几班补录。"""

    __tablename__ = "patrol_readings"
    __table_args__ = (
        UniqueConstraint("probe_id", "day", "mode", "minute", name="unique_patrol_minute"),
        CheckConstraint("minute BETWEEN 0 AND 1439", name="valid_patrol_minute"),
        CheckConstraint("reference_lux >= 0", name="valid_patrol_lux"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    probe_id: Mapped[int] = mapped_column(ForeignKey("probes.id"))
    day: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(8))
    minute: Mapped[int] = mapped_column(Integer)
    reference_lux: Mapped[float] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(180))
    entered_by: Mapped[str] = mapped_column(String(32))
    recorded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DriftConfirmation(Base):
    """班长对一次漂移窗口的确认留档；补录合并或延长后旧确认保留为失效档案。"""

    __tablename__ = "drift_confirmations"
    __table_args__ = (
        # 同一份证据只能确认一次；证据变化后是新的摘要，旧行保留为留档。
        UniqueConstraint("evidence_digest", name="one_confirmation_per_evidence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    probe_id: Mapped[int] = mapped_column(ForeignKey("probes.id"))
    day: Mapped[date] = mapped_column(Date)
    mode: Mapped[str] = mapped_column(String(8))
    calibration_id: Mapped[int] = mapped_column(ForeignKey("calibrations.id"))
    version: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str] = mapped_column(String(8))
    first_minute: Mapped[int] = mapped_column(Integer)
    last_minute: Mapped[int] = mapped_column(Integer)
    pair_count: Mapped[int] = mapped_column(Integer)
    max_abs_deviation: Mapped[float] = mapped_column(Float)
    evidence_digest: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(String(180))
    confirmed_by: Mapped[str] = mapped_column(String(32))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime)
    invalidated_reason: Mapped[str | None] = mapped_column(String(250))
