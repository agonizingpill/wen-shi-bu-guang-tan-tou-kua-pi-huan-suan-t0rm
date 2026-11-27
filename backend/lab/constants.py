from enum import StrEnum


class Role(StrEnum):
    TECHNICIAN = "technician"
    SUPERVISOR = "supervisor"
    VIEWER = "viewer"


class Mode(StrEnum):
    LOW = "low"
    HIGH = "high"


class SegmentState(StrEnum):
    DRAFT = "draft"
    WITNESSED = "witnessed"
    DISCARDED = "discarded"


class CalibrationState(StrEnum):
    QUEUED = "queued"
    READY = "ready"
    REJECTED = "rejected"
    ACTIVE = "active"
    RETIRED = "retired"


class DriftDirection(StrEnum):
    OVER = "over"  # 换算值高于基准
    UNDER = "under"  # 换算值低于基准


class DriftState(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    ARCHIVED = "archived"


class PairStatus(StrEnum):
    WITHIN_MARGIN = "within_margin"
    FLAGGED = "flagged"
