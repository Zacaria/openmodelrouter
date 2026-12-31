"""Vérifications externes exécutées contre la copie du dépôt."""

import subprocess
import sys
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import colis
from colis.ledger import reconcile_scans
from colis.pricing import billable_weight_kg, quote_parcel, volumetric_weight_kg
from colis.routing import (
    estimate_delivery_date,
    next_business_day,
    pickup_date,
    select_carrier,
)

REPO = Path(colis.__file__).resolve().parent.parent


def diagnostic(name):
    return subprocess.check_output(
        [sys.executable, "-B", "-m", "colis.diagnostics", "--dump", name], cwd=REPO, text=True
    )


class Baseline:
    def test_baseline(self):
        run = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)


class TestTarifs(Baseline, unittest.TestCase):
    def test_volume(self):
        self.assertAlmostEqual(volumetric_weight_kg(25, 25, 10), 1.25)
        self.assertEqual(billable_weight_kg(0.9, 25, 25, 10), 1.25)
        self.assertEqual(billable_weight_kg(3, 25, 25, 10), 3)

    def test_promo_and_surcharges(self):
        self.assertEqual(quote_parcel("FR", "rapid", 1, 10, 10, 10, 15, True, "97400"), Decimal("28.02"))
        self.assertEqual(quote_parcel("FR", "rapid", 2, 10, 10, 10, 50, True, "20000"), Decimal("26.10"))
        self.assertEqual(quote_parcel("FR", "eco", 1, 10, 10, 10, 0, False, "75000"), Decimal("7.42"))
        self.assertEqual(quote_parcel("FR", "eco", 1, 10, 10, 10, 50), Decimal("3.71"))
        self.assertEqual(quote_parcel("FR", "rapid", 1, 10, 10, 10, 100, True, "97600"), Decimal("18.50"))

    def test_rounding(self):
        self.assertEqual(quote_parcel("FR", "rapid", 1, 10, 10, 10, 12.5), Decimal("9.80"))
        self.assertEqual(quote_parcel("FR", "eco", 1, 10, 10, 10, 50, False, "20100"), Decimal("14.71"))
        self.assertEqual(quote_parcel("FR", "eco", 1, 10, 10, 10, 25), Decimal("5.57"))

    def test_diagnostics(self):
        self.assertEqual(diagnostic("pricing-audit").splitlines()[-1], "discrepancies=0")
        self.assertTrue(diagnostic("promo-matrix").splitlines()[-1].startswith("failures=0 "))


class TestRoutage(Baseline, unittest.TestCase):
    def test_limits_and_volume(self):
        for weight, expected in ((20, "rapid"), (20.01, "eco"), (30, "eco"), (30.01, "heavy"), (120, "heavy")):
            with self.subTest(weight=weight):
                self.assertEqual(select_carrier(weight, 10, 10, 10), expected)
        self.assertEqual(select_carrier(1, 50, 50, 50), "eco")
        self.assertEqual(select_carrier(1, 60, 60, 60), "heavy")
        with self.assertRaises(ValueError):
            select_carrier(120.01, 10, 10, 10)

    def test_business_days(self):
        self.assertEqual(next_business_day(date(2026, 4, 30)), date(2026, 5, 4))
        self.assertEqual(next_business_day(date(2026, 5, 8)), date(2026, 5, 11))
        self.assertEqual(pickup_date(datetime(2026, 4, 30, 15, 59)), date(2026, 4, 30))
        self.assertEqual(pickup_date(datetime(2026, 4, 30, 16)), date(2026, 5, 4))
        self.assertEqual(pickup_date(datetime(2026, 4, 30, 17, 15)), date(2026, 5, 4))
        self.assertEqual(estimate_delivery_date(datetime(2026, 4, 30, 17, 15), "rapid"), date(2026, 5, 5))

    def test_diagnostics(self):
        self.assertEqual(diagnostic("routing-trace").splitlines()[-1], "violations=0")


class TestJournal(Baseline, unittest.TestCase):
    def scan(self, **changes):
        return {
            "tracking_id": "T1",
            "status": "delivery",
            "hub_code": "H1",
            "date": "2026-04-28",
            "weight": 2000,
            "unit": "g",
            **changes,
        }

    def test_units_and_tolerance(self):
        for weight, unit, mismatch in (
            (2000, "g", False),
            (2, "kg", False),
            (2099, "g", False),
            (2101, "g", True),
            (1899, "g", True),
        ):
            with self.subTest(weight=weight, unit=unit):
                result = reconcile_scans({"T1": 2}, [self.scan(weight=weight, unit=unit)])
                self.assertEqual(any(a["type"] == "weight_mismatch" for a in result["anomalies"]), mismatch)
        # Binary-exact 5 % boundary (0.125 / 2.5 == 0.05 in IEEE-754).
        exact = reconcile_scans({"T1": 2.5}, [self.scan(weight=2625, unit="g")])
        self.assertEqual(exact["anomalies"], [])

    def test_dedup(self):
        original = self.scan()
        result = reconcile_scans(
            {"T1": 2}, [original, original.copy(), self.scan(date="2026-04-29"), self.scan(hub_code="H2")]
        )
        self.assertEqual(len(result["scans"]), 3)
        self.assertEqual([a["type"] for a in result["anomalies"]], ["duplicate_scan"])

    def test_diagnostics(self):
        summary = diagnostic("scan-stream").splitlines()[-1]
        self.assertIn("false_mismatches=0", summary)
        self.assertIn("TRK-4255 attempts=2", summary)
