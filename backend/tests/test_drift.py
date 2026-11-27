import os
import unittest
from datetime import date

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:1/0")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import lab.identity_models  # noqa: F401  保证 Base.metadata 含审计表
import lab.segment_models  # noqa: F401  保证 calibrations 外键可解析
from lab.calibration_models import Calibration
from lab.constants import CalibrationState
from lab.database import Base
from lab.drift_models import PatrolReading
from lab.drift_schema import DriftConfirmationEntry, PatrolReadingEntry
from lab.drift_service import confirm, record_patrol, scan
from lab.installation_models import Probe
from lab.readings_models import ConversionReceipt

DAY = date(2026, 11, 24)


class DriftCase(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine, expire_on_commit=False)()

    def tearDown(self):
        self.db.close()

    def fixture(self, minutes, adjusted, version="Q-TEST", refs=None):
        probe = Probe(code=f"EQ-{version}", bay="东棚", batch="LX-26B",
                      reference_serial="REF-072", mount_cm=85, enabled=True)
        self.db.add(probe)
        self.db.flush()
        calibration = Calibration(
            probe_id=probe.id, mode="high", reference_day=DAY, release_day=DAY,
            start_minute=360, end_minute=400, version=version,
            state=CalibrationState.ACTIVE, submitted_by="yu", model={"raw_knots": [0, 1000]})
        self.db.add(calibration)
        self.db.flush()
        for minute, lux in zip(minutes, adjusted):
            self.db.add(ConversionReceipt(
                probe_id=probe.id, calibration_id=calibration.id, day=DAY, mode="high",
                minute=minute, raw_lux=lux, adjusted_lux=lux, entered_by="yu"))
        self.db.commit()
        return probe.id

    def patrol(self, probe_id, minute, reference_lux):
        record_patrol(self.db, PatrolReadingEntry(
            probe_id=probe_id, day=DAY, mode="high", minute=minute,
            reference_lux=reference_lux), "yu")

    def test_three_same_direction_over_margin_report(self):
        probe_id = self.fixture([10, 20, 30, 40], [500, 501, 502, 503])
        for minute in (10, 20, 30):
            self.patrol(probe_id, minute, 100)
        alerts = scan(self.db)["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual((alerts[0]["first_minute"], alerts[0]["last_minute"]), (10, 30))
        self.assertEqual(alerts[0]["direction"], "over")

    def test_two_pairs_do_not_report(self):
        probe_id = self.fixture([10, 20, 30], [500, 501, 502])
        for minute in (10, 20):
            self.patrol(probe_id, minute, 100)
        self.assertEqual(scan(self.db)["alerts"], [])

    def test_within_margin_breaks_run(self):
        probe_id = self.fixture([10, 20, 30, 40], [500, 501, 502, 503])
        for minute, reference in ((10, 100), (20, 100), (30, 500), (40, 900)):
            self.patrol(probe_id, minute, reference)
        self.assertEqual(scan(self.db)["alerts"], [])

    def test_direction_change_breaks_run(self):
        probe_id = self.fixture([10, 20, 30, 40], [500, 501, 502, 503])
        for minute, reference in ((10, 100), (20, 100), (30, 900), (40, 900)):
            self.patrol(probe_id, minute, reference)
        self.assertEqual(scan(self.db)["alerts"], [])

    def test_missing_reference_breaks_run(self):
        probe_id = self.fixture([10, 20, 30, 40], [500, 501, 502, 503])
        for minute in (10, 20, 40):
            self.patrol(probe_id, minute, 100)
        result = scan(self.db)
        self.assertEqual(result["alerts"], [])
        self.assertEqual([row["minute"] for row in result["missing"]], [30])

    def test_late_backfill_extends_window_and_archives_confirmation(self):
        probe_id = self.fixture([10, 20, 30, 40], [500, 501, 502, 503])
        for minute in (10, 20, 30):
            self.patrol(probe_id, minute, 100)
        digest = scan(self.db)["alerts"][0]["evidence_digest"]
        confirm(self.db, DriftConfirmationEntry(
            probe_id=probe_id, evidence_digest=digest, note="核对架位"), "tang")
        self.assertEqual(scan(self.db)["alerts"][0]["status"], "confirmed")

        self.patrol(probe_id, 40, 100)
        result = scan(self.db)
        alert = result["alerts"][0]
        self.assertEqual((alert["first_minute"], alert["last_minute"]), (10, 40))
        self.assertEqual(alert["status"], "pending")
        self.assertEqual(result["confirmations"][0]["state"], "archived")

    def test_backfill_inside_gap_merges_windows(self):
        probe_id = self.fixture([10, 20, 30, 40, 50], [500, 501, 502, 503, 504])
        for minute in (10, 20, 40, 50):
            self.patrol(probe_id, minute, 100)
        self.assertEqual(scan(self.db)["alerts"], [])
        self.patrol(probe_id, 30, 100)
        alerts = scan(self.db)["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual((alerts[0]["first_minute"], alerts[0]["last_minute"]), (10, 50))

    def test_confirmation_rejected_after_evidence_changed(self):
        probe_id = self.fixture([10, 20, 30, 40], [500, 501, 502, 503])
        for minute in (10, 20, 30):
            self.patrol(probe_id, minute, 100)
        stale = scan(self.db)["alerts"][0]["evidence_digest"]
        self.patrol(probe_id, 40, 100)
        with self.assertRaises(Exception) as expired:
            confirm(self.db, DriftConfirmationEntry(
                probe_id=probe_id, evidence_digest=stale), "tang")
        self.assertEqual(getattr(expired.exception, "status_code", None), 409)

    def test_versions_are_isolated(self):
        first = self.fixture([10, 20, 30], [500, 501, 502], version="Q-A")
        second = self.fixture([40, 50, 60], [500, 501, 502], version="Q-B")
        for minute in (10, 20, 30, 40, 50, 60):
            probe_id = first if minute < 40 else second
            self.patrol(probe_id, minute, 100)
        self.assertEqual(len(scan(self.db)["alerts"]), 2)


if __name__ == "__main__":
    unittest.main()
