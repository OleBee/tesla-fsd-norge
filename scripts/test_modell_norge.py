#!/usr/bin/env python3
"""Automatiske tester for scripts/modell_norge.py."""
from __future__ import annotations

import copy
import json
import re
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import modell_norge as mn  # noqa: E402


class TestModellNorge(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.modell = json.loads((ROOT / "data" / "norge-modell.json").read_text(encoding="utf-8"))
        cls.pmfs = [mn._build_step_pmf(s["fordeling"]) for s in cls.modell["steg"]]

    def test_valid_config(self) -> None:
        self.assertEqual(mn.valider_modell(self.modell), [])

    def test_calibration_december_and_january(self) -> None:
        self.assertEqual(mn.beregn_dag(self.modell, date(2026, 12, 30), self.pmfs)["prosent"], 0)
        self.assertEqual(mn.beregn_dag(self.modell, date(2026, 12, 31), self.pmfs)["prosent"], 0)
        jan1 = mn.beregn_dag(self.modell, date(2027, 1, 1), self.pmfs)
        self.assertEqual(jan1["prosent"], 10)
        # Omtrent i tråd med 80 / 25 / 50 (der steg 3 * steg 4 ~ 50)
        c1, c2, c3, c4 = jan1["steg_prosent"]
        self.assertTrue(75 <= c1 <= 85, f"c1={c1}")
        self.assertTrue(22 <= c2 <= 30, f"c2={c2}")
        self.assertTrue(44 <= (c3 * c4) / 100.0 <= 55, f"c3*c4={c3*c4/100}")

    def test_monotonicity_within_each_month(self) -> None:
        for year, month in [(2027, 1), (2027, 2), (2027, 3), (2027, 4), (2027, 5)]:
            d = date(year, month, 1)
            prev = 101
            while d.month == month:
                r = mn.beregn_dag(self.modell, d, self.pmfs)
                self.assertLessEqual(r["prosent"], prev, f"Steg opp på {d}: {prev} -> {r['prosent']}")
                self.assertTrue(0 <= r["prosent"] <= 99)
                prev = r["prosent"]
                d += timedelta(days=1)

    def test_month_boundary_and_singular_plural(self) -> None:
        dec31 = mn.beregn_dag(self.modell, date(2026, 12, 31), self.pmfs)
        jan1 = mn.beregn_dag(self.modell, date(2027, 1, 1), self.pmfs)
        jan31 = mn.beregn_dag(self.modell, date(2027, 1, 31), self.pmfs)
        feb1 = mn.beregn_dag(self.modell, date(2027, 2, 1), self.pmfs)

        self.assertIn("1 dag igjen av desember 2026", dec31["kommentar_nb"])
        self.assertIn("1 day remains in December 2026", dec31["kommentar_en"])
        self.assertIn("31 dager igjen av januar 2027", jan1["kommentar_nb"])
        self.assertIn("31 days remain in January 2027", jan1["kommentar_en"])
        self.assertIn("1 dag igjen av januar 2027", jan31["kommentar_nb"])
        self.assertIn("1 day remains in January 2027", jan31["kommentar_en"])
        self.assertEqual(jan31["prosent"], 0)
        self.assertIn("28 dager igjen av februar 2027", feb1["kommentar_nb"])
        self.assertIn("28 days remain in February 2027", feb1["kommentar_en"])
        self.assertGreater(feb1["prosent"], jan31["prosent"])

    def test_completed_step_increases_chance(self) -> None:
        d = date(2027, 1, 15)
        base = mn.beregn_dag(self.modell, d, self.pmfs)["prosent"]

        m1 = copy.deepcopy(self.modell)
        m1["steg"][0]["fullfort_dato"] = "2027-01-15"
        m1["steg"][0]["fullfort_kilde"] = "https://eur-lex.europa.eu/"
        p1 = mn.beregn_dag(m1, d, self.pmfs)["prosent"]
        self.assertGreater(p1, base)

        m2 = copy.deepcopy(m1)
        m2["steg"][1]["fullfort_dato"] = "2027-01-15"
        m2["steg"][1]["fullfort_kilde"] = "https://www.regjeringen.no/"
        p2 = mn.beregn_dag(m2, d, self.pmfs)["prosent"]
        self.assertGreater(p2, p1)

        m3 = copy.deepcopy(m2)
        m3["steg"][2]["fullfort_dato"] = "2027-01-15"
        m3["steg"][2]["fullfort_kilde"] = "https://www.vegvesen.no/"
        p3 = mn.beregn_dag(m3, d, self.pmfs)["prosent"]
        self.assertGreater(p3, p2)
        self.assertLessEqual(p3, 99)

    def test_cap_under_100_until_rollout_registered(self) -> None:
        m = copy.deepcopy(self.modell)
        for i in range(3):
            m["steg"][i]["fullfort_dato"] = "2027-01-01"
            m["steg"][i]["fullfort_kilde"] = "https://example.com/"
        r = mn.beregn_dag(m, date(2027, 1, 1), self.pmfs)
        self.assertEqual(r["prosent"], 99)

        m["steg"][3]["fullfort_dato"] = "2027-01-01"
        m["steg"][3]["fullfort_kilde"] = "https://example.com/"
        r_done = mn.beregn_dag(m, date(2027, 1, 1), self.pmfs)
        self.assertEqual(r_done["prosent"], 100)

    def test_displayed_equation_reconciles(self) -> None:
        start = date(2026, 12, 30)
        for i in range(120):
            d = start + timedelta(days=i)
            r = mn.beregn_dag(self.modell, d, self.pmfs)
            m = re.search(r"Samlet: ([0-9, ×]+) = (\d+) %\.", r["kommentar_nb"])
            self.assertIsNotNone(m, f"Fant ikke regnestykke for {d}: {r['kommentar_nb']}")
            factors = [float(x.replace(",", ".")) for x in m.group(1).split(" × ")]
            prod = 1.0
            for f in factors:
                prod *= f
            self.assertEqual(min(99, round(100.0 * prod)), int(m.group(2)), f"Avvik på {d}: {m.group(0)}")
            self.assertEqual(int(m.group(2)), r["prosent"])

    def test_deterministic(self) -> None:
        a = mn.beregn_dag(self.modell, date(2027, 1, 12), self.pmfs)
        b = mn.beregn_dag(self.modell, date(2027, 1, 12), self.pmfs)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
