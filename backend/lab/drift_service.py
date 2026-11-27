from datetime import date, datetime
from hashlib import sha256
import json

from fastapi import HTTPException
from sqlalchemy import select

from .audit import record
from .calibration_models import Calibration
from .constants import DriftDirection, DriftState, PairStatus
from .drift_models import DriftConfirmation, PatrolReading
from .installation import require_probe
from .readings_models import ConversionReceipt
from .settings import DRIFT_MARGIN_LUX, DRIFT_RUN_MIN


def _stamp(value):
    return value.isoformat() if value else None


def map_patrol(row):
    return {"id": row.id, "probe_id": row.probe_id, "day": row.day.isoformat(), "mode": row.mode,
            "minute": row.minute, "reference_lux": row.reference_lux, "note": row.note,
            "entered_by": row.entered_by, "recorded_at": _stamp(row.recorded_at)}


def map_confirmation(row):
    return {"id": row.id, "probe_id": row.probe_id, "day": row.day.isoformat(), "mode": row.mode,
            "calibration_id": row.calibration_id, "version": row.version, "direction": row.direction,
            "first_minute": row.first_minute, "last_minute": row.last_minute,
            "pair_count": row.pair_count, "max_abs_deviation": row.max_abs_deviation,
            "evidence_digest": row.evidence_digest,
            "state": DriftState.ARCHIVED if row.invalidated_at else DriftState.CONFIRMED,
            "note": row.note, "confirmed_by": row.confirmed_by,
            "confirmed_at": _stamp(row.confirmed_at),
            "invalidated_at": _stamp(row.invalidated_at),
            "invalidated_reason": row.invalidated_reason}


def _pair(receipt, version, patrol):
    deviation = round(float(receipt.adjusted_lux) - float(patrol.reference_lux), 3)
    flagged = abs(deviation) > DRIFT_MARGIN_LUX
    return {"receipt_id": receipt.id, "probe_id": receipt.probe_id, "day": receipt.day.isoformat(),
            "mode": receipt.mode, "minute": receipt.minute, "calibration_id": receipt.calibration_id,
            "version": version, "raw_lux": receipt.raw_lux, "adjusted_lux": receipt.adjusted_lux,
            "receipt_entered_by": receipt.entered_by, "patrol_id": patrol.id,
            "reference_lux": patrol.reference_lux, "patrol_note": patrol.note,
            "patrol_entered_by": patrol.entered_by, "deviation": deviation,
            "direction": (DriftDirection.OVER if deviation > 0 else DriftDirection.UNDER) if flagged else None,
            "status": PairStatus.FLAGGED if flagged else PairStatus.WITHIN_MARGIN,
            "evidence_digest": None}


def _missing(receipt, version):
    return {"receipt_id": receipt.id, "probe_id": receipt.probe_id, "day": receipt.day.isoformat(),
            "mode": receipt.mode, "minute": receipt.minute, "version": version,
            "adjusted_lux": receipt.adjusted_lux, "reason": "缺基准读数，配对断链。"}


def _member_sequence(members, missing):
    """按测量分钟把凭证与基准读数配对；晚到的补录按原分钟插回，缺基准处留空断开。

    仅报告已巡检区间内部的缺口；尚未巡检的边缘分钟按“未覆盖”处理，不计为断链。
    """
    ordered = sorted(members, key=lambda item: item[0].minute)
    patrolled = [receipt.minute for receipt, _version, patrol in ordered if patrol is not None]
    low, high = (min(patrolled), max(patrolled)) if patrolled else (0, -1)
    sequence = []
    for receipt, version, patrol in ordered:
        if patrol is None:
            if low <= receipt.minute <= high:
                missing.append(_missing(receipt, version))
            sequence.append(None)
        else:
            sequence.append(_pair(receipt, version, patrol))
    return sequence


def _seal(run, meta):
    evidence = [{"minute": pair["minute"], "raw_lux": round(pair["raw_lux"], 3),
                 "adjusted_lux": round(pair["adjusted_lux"], 3),
                 "reference_lux": round(pair["reference_lux"], 3),
                 "deviation": pair["deviation"]} for pair in run]
    canonical = {"probe_id": meta["probe_id"], "day": meta["day"].isoformat(), "mode": meta["mode"],
                 "calibration_id": meta["calibration_id"], "version": meta["version"],
                 "direction": run[0]["direction"], "pairs": evidence}
    digest = sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"probe_id": meta["probe_id"], "day": meta["day"].isoformat(), "mode": meta["mode"],
            "calibration_id": meta["calibration_id"], "version": meta["version"],
            "direction": run[0]["direction"], "first_minute": run[0]["minute"],
            "last_minute": run[-1]["minute"], "pair_count": len(run),
            "max_abs_deviation": max(abs(pair["deviation"]) for pair in run),
            "evidence_digest": digest, "status": DriftState.PENDING, "confirmation": None,
            "evidence": evidence}


def _close(run, alerts, meta):
    if len(run) >= DRIFT_RUN_MIN:
        alerts.append(_seal(run, meta))
    del run[:]


def _alerts(sequence, meta):
    """同日同版本连续同向超限三笔才报；断链、回到误差内或转方向都重新计数。"""
    alerts, run = [], []
    for pair in sequence:
        if pair is None or pair["status"] != PairStatus.FLAGGED:
            _close(run, alerts, meta)
            continue
        if run and run[-1]["direction"] != pair["direction"]:
            _close(run, alerts, meta)
        run.append(pair)
    _close(run, alerts, meta)
    return alerts


def _collect(db, probe_id=None, day=None, mode=None):
    receipt_query = select(ConversionReceipt, Calibration.version).join(
        Calibration, Calibration.id == ConversionReceipt.calibration_id)
    patrol_query = select(PatrolReading)
    if probe_id is not None:
        receipt_query = receipt_query.where(ConversionReceipt.probe_id == probe_id)
        patrol_query = patrol_query.where(PatrolReading.probe_id == probe_id)
    if day is not None:
        receipt_query = receipt_query.where(ConversionReceipt.day == day)
        patrol_query = patrol_query.where(PatrolReading.day == day)
    if mode is not None:
        receipt_query = receipt_query.where(ConversionReceipt.mode == mode)
        patrol_query = patrol_query.where(PatrolReading.mode == mode)

    patrols = list(db.scalars(patrol_query))
    lookup = {(row.probe_id, row.day, row.mode, row.minute): row for row in patrols}
    groups = {}
    for receipt, version in db.execute(receipt_query).all():
        key = (receipt.probe_id, receipt.day, receipt.mode, receipt.calibration_id)
        groups.setdefault(key, {"version": version, "members": []})["members"].append(
            (receipt, version, lookup.get((receipt.probe_id, receipt.day, receipt.mode, receipt.minute))))
    return groups, patrols


def scan(db, probe_id=None, day=None, mode=None):
    groups, patrols = _collect(db, probe_id, day, mode)
    pairs, missing, alerts = [], [], []
    for (group_probe, group_day, group_mode, group_cal), group in groups.items():
        meta = {"probe_id": group_probe, "day": group_day, "mode": group_mode,
                "calibration_id": group_cal, "version": group["version"]}
        group_missing = []
        sequence = _member_sequence(group["members"], group_missing)
        missing.extend(group_missing)
        for alert in _alerts(sequence, meta):
            for pair in sequence:
                if pair is not None and alert["first_minute"] <= pair["minute"] <= alert["last_minute"]:
                    pair["evidence_digest"] = alert["evidence_digest"]
            alerts.append(alert)
        pairs.extend(pair for pair in sequence if pair is not None)

    paired = {(pair["probe_id"], pair["day"], pair["mode"], pair["minute"]) for pair in pairs}
    unpaired = [map_patrol(row) for row in patrols
                if (row.probe_id, row.day.isoformat(), row.mode, row.minute) not in paired]
    unpaired.sort(key=lambda row: (row["day"], row["minute"]), reverse=True)

    confirmations = list(db.scalars(select(DriftConfirmation).order_by(DriftConfirmation.id.desc())))
    active = {row.evidence_digest: row for row in confirmations if row.invalidated_at is None}
    for alert in alerts:
        confirmation = active.get(alert["evidence_digest"])
        alert["status"] = DriftState.CONFIRMED if confirmation else DriftState.PENDING
        alert["confirmation"] = map_confirmation(confirmation) if confirmation else None

    pairs.sort(key=lambda pair: (pair["day"], pair["minute"], pair["probe_id"]), reverse=True)
    missing.sort(key=lambda row: (row["day"], row["minute"]), reverse=True)
    alerts.sort(key=lambda alert: (alert["day"], alert["first_minute"]), reverse=True)
    return {"pairs": pairs, "missing": missing, "unpaired_references": unpaired,
            "alerts": alerts, "confirmations": [map_confirmation(row) for row in confirmations]}


def record_patrol(db, data, actor):
    probe = require_probe(db, data.probe_id, lock=True)
    if not probe.enabled:
        raise HTTPException(409, "该探头已停用，不能补录巡检基准读数。")
    existing = db.scalar(select(PatrolReading).where(
        PatrolReading.probe_id == data.probe_id, PatrolReading.day == data.day,
        PatrolReading.mode == data.mode, PatrolReading.minute == data.minute))
    if existing is not None:
        raise HTTPException(409, "该测量分钟已有巡检基准读数，请勿重复补录。")
    row = PatrolReading(**data.model_dump(), entered_by=actor)
    db.add(row)
    db.flush()
    recheck(db, data.probe_id, data.day, data.mode, actor)
    record(db, actor, "record_patrol_reading", f"{probe.code}/{data.day}/{data.minute}")
    db.commit()
    db.refresh(row)
    return map_patrol(row)


def recheck(db, probe_id, day, mode, actor):
    """补录或新凭证后重排配对；证据变了的旧确认留档，窗口回到待确认。"""
    alerts = scan(db, probe_id=probe_id, day=day, mode=mode)["alerts"]
    digests = {alert["evidence_digest"] for alert in alerts}
    windows = [(alert["first_minute"], alert["last_minute"]) for alert in alerts]
    stale = list(db.scalars(select(DriftConfirmation).where(
        DriftConfirmation.probe_id == probe_id, DriftConfirmation.day == day,
        DriftConfirmation.mode == mode, DriftConfirmation.invalidated_at.is_(None))))
    for confirmation in stale:
        if confirmation.evidence_digest in digests:
            continue
        merged = any(first <= confirmation.last_minute and confirmation.first_minute <= last
                     for first, last in windows)
        confirmation.invalidated_at = datetime.now()
        confirmation.invalidated_reason = (
            "晚到补录使异常窗口合并或延长，原确认转为留档，请班长重新核对。"
            if merged else "晚到补录后不再满足连续同向超限偏差，原确认转为留档。"
        )
        record(db, actor, "invalidate_drift_confirmation", str(confirmation.id))
    return alerts


def confirm(db, data, actor):
    """班长确认与补录都锁同一安装点：先提交的一方成立，后提交者按最新证据复核。"""
    probe = require_probe(db, data.probe_id, lock=True)
    alerts = scan(db, probe_id=data.probe_id)["alerts"]
    target = next((alert for alert in alerts if alert["evidence_digest"] == data.evidence_digest), None)
    if target is None:
        raise HTTPException(409, "证据已变化，请刷新后重新核对异常窗口。")
    existing = db.scalar(select(DriftConfirmation).where(
        DriftConfirmation.evidence_digest == data.evidence_digest))
    if existing is not None:
        raise HTTPException(409, "该证据已有确认或留档记录，请刷新后重新核对。")
    row = DriftConfirmation(
        probe_id=target["probe_id"], day=date.fromisoformat(target["day"]), mode=target["mode"],
        calibration_id=target["calibration_id"], version=target["version"],
        direction=target["direction"], first_minute=target["first_minute"],
        last_minute=target["last_minute"], pair_count=target["pair_count"],
        max_abs_deviation=target["max_abs_deviation"], evidence_digest=target["evidence_digest"],
        snapshot={"direction": target["direction"], "version": target["version"],
                  "first_minute": target["first_minute"], "last_minute": target["last_minute"],
                  "pairs": target["evidence"]},
        note=data.note, confirmed_by=actor,
    )
    db.add(row)
    record(db, actor, "confirm_drift", f"{probe.code}/{target['day']}/{target['direction']}")
    db.commit()
    db.refresh(row)
    return map_confirmation(row)
