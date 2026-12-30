#!/usr/bin/env python3
"""Automatiske tester for daglig Norge-modell v2 (scripts/modell_norge.py)."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import modell_norge as mn
import modell_nedtelling as mnt


class TestModellNorge(unittest.TestCase):
    def setUp(self) -> None:
        self.modell = json.loads((ROOT / "data" / "norge-modell.json").read_text(encoding="utf-8"))
        # Enhetstestene skal gjelde selv om redaksjonen har registrert fullførte steg i datafilen.
        for s in self.modell["steg"]:
            s["fullfort_dato"] = None
            s["fullfort_kilde"] = None

    def test_valid_config(self) -> None:
        self.assertEqual(mn.valider_modell(self.modell), [])

    def test_december_zero_and_plausible_jan_feb(self) -> None:
        self.assertEqual(mn.beregn_dag(self.modell, date(2026, 12, 30))["prosent"], 0)
        self.assertEqual(mn.beregn_dag(self.modell, date(2026, 12, 31))["prosent"], 0)
        jan1 = mn.beregn_dag(self.modell, date(2027, 1, 1))
        jan15 = mn.beregn_dag(self.modell, date(2027, 1, 15))
        jan31 = mn.beregn_dag(self.modell, date(2027, 1, 31))
        feb1 = mn.beregn_dag(self.modell, date(2027, 2, 1))
        self.assertGreater(jan1["prosent"], 0)
        self.assertLessEqual(jan15["prosent"], jan1["prosent"])
        self.assertLessEqual(jan31["prosent"], jan15["prosent"])
        self.assertGreater(feb1["prosent"], jan31["prosent"])

    def test_monotonicity_within_each_month(self) -> None:
        for year, month in [(2027, 1), (2027, 2), (2027, 3), (2027, 4), (2027, 5)]:
            d = date(year, month, 1)
            prev = 100
            while d.month == month:
                cur = mn.beregn_dag(self.modell, d)["prosent"]
                self.assertLessEqual(cur, prev, f"Steg fra {prev}% til {cur}% på {d}")
                prev = cur
                d += timedelta(days=1)

    def test_month_boundary_and_singular_plural(self) -> None:
        dec31 = mn.beregn_dag(self.modell, date(2026, 12, 31))
        jan1 = mn.beregn_dag(self.modell, date(2027, 1, 1))
        jan31 = mn.beregn_dag(self.modell, date(2027, 1, 31))
        feb1 = mn.beregn_dag(self.modell, date(2027, 2, 1))
        self.assertIn("1 dag igjen av desember 2026", dec31["kommentar_nb"])
        self.assertIn("1 day remains in December 2026", dec31["kommentar_en"])
        self.assertIn("31 dager igjen av januar 2027", jan1["kommentar_nb"])
        self.assertIn("31 days remain in January 2027", jan1["kommentar_en"])
        self.assertIn("1 dag igjen av januar 2027", jan31["kommentar_nb"])
        self.assertIn("28 dager igjen av februar 2027", feb1["kommentar_nb"])
        self.assertNotIn("januar 2027", feb1["kommentar_nb"])

    def test_completed_step_increases_chance(self) -> None:
        d = date(2027, 1, 15)
        before = mn.beregn_dag(self.modell, d)["prosent"]
        m2 = copy.deepcopy(self.modell)
        m2["steg"][0]["fullfort_dato"] = "2027-01-15"
        m2["steg"][0]["fullfort_kilde"] = "https://eur-lex.europa.eu/example"
        self.assertEqual(mn.valider_modell(m2), [])
        after = mn.beregn_dag(m2, d)["prosent"]
        self.assertGreater(after, before)

    def test_out_of_order_and_overlap_before_eu(self) -> None:
        """Norsk rettslig avklaring eller SVV-ja før EU-publisering skal være gyldig og øke sjansen."""
        d = date(2027, 1, 10)
        base = mn.beregn_dag(self.modell, d)["prosent"]
        m_nat = copy.deepcopy(self.modell)
        m_nat["steg"][1]["fullfort_dato"] = "2027-01-10"
        m_nat["steg"][1]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        self.assertEqual(mn.valider_modell(m_nat), [])
        nat_res = mn.beregn_dag(m_nat, d)
        self.assertGreater(nat_res["prosent"], base)
        self.assertIn("fullført 10. januar 2027", nat_res["kommentar_nb"])

        # Same-day overlap: rettslig_grunnlag og svv_gront_lys fullført samme dag
        m_ov = copy.deepcopy(m_nat)
        m_ov["steg"][2]["fullfort_dato"] = "2027-01-10"
        m_ov["steg"][2]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        self.assertEqual(mn.valider_modell(m_ov), [])
        ov_res = mn.beregn_dag(m_ov, d)
        self.assertGreater(ov_res["prosent"], nat_res["prosent"])
        self.assertLessEqual(ov_res["prosent"], 99)

    def test_signals_effect_and_no_double_counting(self) -> None:
        d = date(2027, 1, 1)
        base = mn.beregn_dag(self.modell, d)["eksakt"]

        # Fremdriftssignal (raskt EØS-spor) øker sjansen
        m_pos = copy.deepcopy(self.modell)
        for s in m_pos["signaler"]:
            if s["id"] == "eos_avklaring_raskt_spor":
                s["aktiv"] = True
                s["dato"] = "2027-01-01"
                s["kilde"] = "https://www.regjeringen.no/example"
        self.assertEqual(mn.valider_modell(m_pos), [])
        self.assertGreater(mn.beregn_dag(m_pos, d)["eksakt"], base)

        # Tilbakeslagssignal (krever innlemmelse) senker sjansen
        m_neg = copy.deepcopy(self.modell)
        for s in m_neg["signaler"]:
            if s["id"] == "eos_krever_innlemmelse":
                s["aktiv"] = True
                s["dato"] = "2027-01-01"
                s["kilde"] = "https://www.regjeringen.no/example"
        self.assertEqual(mn.valider_modell(m_neg), [])
        self.assertLess(mn.beregn_dag(m_neg, d)["eksakt"], base)

        # Motstridende gruppe skal avvises av valider_modell
        m_bad = copy.deepcopy(m_pos)
        for s in m_bad["signaler"]:
            if s["id"] == "eos_krever_innlemmelse":
                s["aktiv"] = True
                s["dato"] = "2027-01-01"
                s["kilde"] = "https://www.regjeringen.no/example"
        self.assertTrue(len(mn.valider_modell(m_bad)) > 0)

        # Anti-dobbelttelling: når rettslig_grunnlag er fullført, skal signaler på det steget ignoreres
        m_done = copy.deepcopy(m_pos)
        m_done["steg"][1]["fullfort_dato"] = "2027-01-01"
        m_done["steg"][1]["fullfort_kilde"] = "https://www.regjeringen.no/example"
        res_done = mn.beregn_dag(m_done, d)
        self.assertNotIn("eos_avklaring_raskt_spor", res_done["aktive_signaler"])

    def test_cap_under_100_until_rollout_registered(self) -> None:
        m = copy.deepcopy(self.modell)
        for i in range(3):
            m["steg"][i]["fullfort_dato"] = "2027-01-01"
            m["steg"][i]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        self.assertLessEqual(mn.beregn_dag(m, date(2027, 1, 1))["prosent"], 99)
        m["steg"][3]["fullfort_dato"] = "2027-01-02"
        m["steg"][3]["fullfort_kilde"] = "https://x.com/teslaeurope/status/1"
        self.assertEqual(mn.beregn_dag(m, date(2027, 1, 2))["prosent"], 100)

    def test_no_fake_multiplication_and_overall_matches_last_step(self) -> None:
        r = mn.beregn_dag(self.modell, date(2027, 1, 1))
        self.assertNotIn("×", r["kommentar_nb"])
        self.assertIn(f"til norske biler: {r['prosent']} %", r["kommentar_nb"])
        self.assertIn(f"to Norwegian cars: {r['prosent']} per cent", r["kommentar_en"])

    def test_nedtelling_median_and_interval_and_modell_nedtelling_leaves_no(self) -> None:
        nt = mn.beregn_nedtelling_no(self.modell, date(2026, 12, 30))
        self.assertLessEqual(nt["estimert_tidligst"], nt["estimert_dato"])
        self.assertLessEqual(nt["estimert_dato"], nt["estimert_senest"])
        # Sjekk at modell_nedtelling.beregn() lar NO (modell_type=norge_modell) stå urørt
        data = json.loads((ROOT / "data" / "nedtelling.json").read_text(encoding="utf-8"))
        for c in data["land"]:
            if c["iso"] == "NO":
                c["modell_type"] = "norge_modell"
        _, ut = mnt.beregn(data, date(2026, 12, 30))
        self.assertNotIn("NO", ut)

    def test_deterministic(self) -> None:
        self.assertEqual(
            mn.beregn_serie(self.modell, date(2026, 12, 30), 60),
            mn.beregn_serie(self.modell, date(2026, 12, 30), 60),
        )


    def test_language_and_completed_steps_follow(self) -> None:
        r = mn.beregn_dag(self.modell, date(2026, 12, 30))
        for bad in ("Norge-modellen", "mediananslag", "utfallene i modellen", "SVV", ";", "før EU-publisering", "per steg", "(samlet)", "i prinsippet"):
            self.assertNotIn(bad, r["kommentar_nb"])
        self.assertIn("Hvert tall er sjansen for at det steget er nådd innen", r["kommentar_nb"])
        nt = mn.beregn_nedtelling_no(self.modell, date(2026, 12, 30))
        for bad in ("Norge-modellen (samme som på forsiden)", "mediananslag", "utfallene i modellen", "SVV", ";", "korteste"):
            self.assertNotIn(bad, nt["begrunnelse_nb"])
        self.assertIn("Halvparten av sjansen ligger før", nt["begrunnelse_nb"])
        self.assertIn("Det er 50 % sjanse for at utrullingen skjer mellom", nt["begrunnelse_nb"])

        m = copy.deepcopy(self.modell)
        m["steg"][0]["fullfort_dato"] = "2027-01-16"
        m["steg"][0]["fullfort_kilde"] = "https://eur-lex.europa.eu/example"
        eu = mn.beregn_dag(m, date(2027, 1, 16))
        self.assertIn("EU-beslutningen er publisert", eu["kommentar_nb"])
        self.assertIn("fullført 16. januar 2027", eu["kommentar_nb"])
        self.assertNotIn("ventes i midten av januar", eu["kommentar_nb"])

        m["steg"][1]["fullfort_dato"] = "2027-01-20"
        m["steg"][1]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        rett = mn.beregn_dag(m, date(2027, 1, 20))
        self.assertIn("Norge har avklart det rettslige grunnlaget", rett["kommentar_nb"])

        m["steg"][2]["fullfort_dato"] = "2027-01-22"
        m["steg"][2]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        svv = mn.beregn_dag(m, date(2027, 1, 22))
        self.assertIn("Statens vegvesen har gitt grønt lys", svv["kommentar_nb"])
        nt2 = mn.beregn_nedtelling_no(m, date(2027, 1, 22))
        self.assertIn("Statens vegvesen har gitt grønt lys", nt2["begrunnelse_nb"])

        m["steg"][3]["fullfort_dato"] = "2027-01-24"
        m["steg"][3]["fullfort_kilde"] = "https://x.com/teslaeurope/status/1"
        done = mn.beregn_dag(m, date(2027, 1, 24))
        self.assertEqual(done["prosent"], 100)
        self.assertIn("Tesla har rullet ut oppdateringen til norske biler", done["kommentar_nb"])
        nt3 = mn.beregn_nedtelling_no(m, date(2027, 1, 24))
        self.assertTrue(nt3["utrulling_registrert"])
        self.assertEqual(nt3["estimert_dato"], "2027-01-24")
        self.assertIn("rullet ut", nt3["begrunnelse_nb"])



if __name__ == "__main__":
    unittest.main()
