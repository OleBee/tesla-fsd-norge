#!/usr/bin/env python3
"""Automatiske tester for daglig Norge-modell v2 (scripts/modell_norge.py)."""
from __future__ import annotations

import copy
import re
import shutil
import subprocess
import tempfile
from unittest import mock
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
        self.assertIn("Så stor er sjansen for at dette skjer i løpet av i dag, 31. desember:", dec31["kommentar_nb"])
        self.assertIn("Here is the chance of each happening today, 31 December:", dec31["kommentar_en"])
        self.assertIn("Så stor er sjansen for at dette skjer innen 31. januar:", jan1["kommentar_nb"])
        self.assertIn("Here is the chance of each happening by 31 January:", jan1["kommentar_en"])
        self.assertIn("i løpet av i dag, 31. januar:", jan31["kommentar_nb"])
        self.assertIn("innen 28. februar:", feb1["kommentar_nb"])
        self.assertNotIn("januar", feb1["kommentar_nb"].splitlines()[1])
        self.assertNotIn("dager igjen", jan1["kommentar_nb"])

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
        self.assertIn("Norge avklarte godkjenningen eller ga unntak 10. januar 2027", nat_res["kommentar_nb"])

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
        # Uten den redaksjonelle grensen senker tilbakeslaget sjansen.
        self.assertLess(mn.beregn_dag(m_neg, d, juster=False)["eksakt"], base)
        # Med grensen holdes medianen før 31. mars, og den blir ikke senere enn uten justering.
        held = mn.beregn_nedtelling_no(m_neg, d)
        raw = mn.beregn_nedtelling_no(m_neg, d, juster=False)
        self.assertLess(held["estimert_dato"], "2027-03-31")
        self.assertLessEqual(held["estimert_dato"], raw["estimert_dato"])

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
        self.assertIn("Så stor er sjansen for at dette skjer innen", r["kommentar_nb"])
        nt = mn.beregn_nedtelling_no(self.modell, date(2026, 12, 30))
        for bad in ("Norge-modellen (samme som på forsiden)", "mediananslag", "utfallene i modellen", "SVV", ";", "korteste"):
            self.assertNotIn(bad, nt["begrunnelse_nb"])
        self.assertIn("Datoen er vår egen vurdering.", nt["begrunnelse_nb"])
        self.assertNotIn("BlueCruise", nt["begrunnelse_nb"])

        m = copy.deepcopy(self.modell)
        m["steg"][0]["fullfort_dato"] = "2027-01-16"
        m["steg"][0]["fullfort_kilde"] = "https://eur-lex.europa.eu/example"
        eu = mn.beregn_dag(m, date(2027, 1, 16))
        self.assertIn("EU publiserte den endelige beslutningen 16. januar 2027", eu["kommentar_nb"])
        self.assertNotIn("ventes i midten av januar", eu["kommentar_nb"])

        m["steg"][1]["fullfort_dato"] = "2027-01-20"
        m["steg"][1]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        rett = mn.beregn_dag(m, date(2027, 1, 20))
        self.assertIn("Norge avklarte godkjenningen eller ga unntak 20. januar 2027", rett["kommentar_nb"])

        m["steg"][2]["fullfort_dato"] = "2027-01-22"
        m["steg"][2]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        svv = mn.beregn_dag(m, date(2027, 1, 22))
        self.assertIn("Statens vegvesen ga grønt lys 22. januar 2027", svv["kommentar_nb"])
        nt2 = mn.beregn_nedtelling_no(m, date(2027, 1, 22))
        self.assertIn("Statens vegvesen ga grønt lys 22. januar 2027", nt2["begrunnelse_nb"])

        m["steg"][3]["fullfort_dato"] = "2027-01-24"
        m["steg"][3]["fullfort_kilde"] = "https://x.com/teslaeurope/status/1"
        done = mn.beregn_dag(m, date(2027, 1, 24))
        self.assertEqual(done["prosent"], 100)
        self.assertIn("Tesla rullet ut TAD til norske biler 24. januar 2027", done["kommentar_nb"])
        nt3 = mn.beregn_nedtelling_no(m, date(2027, 1, 24))
        self.assertTrue(nt3["utrulling_registrert"])
        self.assertEqual(nt3["estimert_dato"], "2027-01-24")
        self.assertIn("rullet ut", nt3["begrunnelse_nb"])



    def _variant(self, d, mask):
        m = copy.deepcopy(self.modell)
        for i, s in enumerate(m["steg"]):
            if mask & (1 << i):
                s["fullfort_dato"] = d.isoformat()
                s["fullfort_kilde"] = "https://www.vegvesen.no/example"
        return m

    def _ui(self):
        d = date(2026, 12, 31)
        variants = []
        for day in (d, date(2027, 1, 16), date(2027, 1, 31)):
            for mask in range(16):
                if mask & 8 and not mask & 4:
                    continue
                nt = mn.beregn_nedtelling_no(self._variant(day, mask), day)
                c = {
                    "iso": "NO", "land": "Norge", "status": "venter på EU-vedtak",
                    "metode": "modell", "modell_type": "norge_modell",
                    "estimert_dato": nt["estimert_dato"],
                    "estimert_tidligst": nt["estimert_tidligst"],
                    "estimert_senest": nt["estimert_senest"],
                    "utrulling_registrert": nt["utrulling_registrert"],
                    "norge_gront_lys": bool(mask & 4),
                    "begrunnelse": nt["begrunnelse_nb"],
                    "sist_oppdatert": day.isoformat(), "kilder": [],
                }
                variants.append({"nb": c, "en": nt["begrunnelse_en"]})
        pending = mn.beregn_nedtelling_no(self.modell, d)
        base = dict(variants[0]["nb"])
        base.update(estimert_dato="2027-04-03", estimert_tidligst="2027-02-23", estimert_senest="2027-07-11")
        payload = {
            "variants": variants, "base": base, "base_en": variants[0]["en"],
            "pending_nb": pending["begrunnelse_nb"], "pending_en": pending["begrunnelse_en"],
        }
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node trengs for å teste Norge-boksen")
        import os
        run = subprocess.run(
            [node, str(ROOT / "scripts" / "test_norge_ui.js")],
            input=json.dumps(payload, ensure_ascii=False), text=True, capture_output=True,
            env=dict(os.environ, TZ="America/Los_Angeles"), timeout=60,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_norwegian_and_english_reader_text_has_no_statistics_jargon(self) -> None:
        forbidden = re.compile(
            r"halvparten av sjansen|half the chance|\bmedian\w*|\banslag\w*|"
            r"modellert estimat|modelled estimate|modeled estimate|"
            r"50\s*%.?\s*(?:vindu|window)|\bintervall\w*|\binterval\w*|"
            r"\bpersentil\w*|\bpercentile\w*|steg er nådd|\bmarginal\w*|\butfall\w*",
            re.I,
        )

        def check(text, where):
            # Ole har selv bedt om formuleringen «Vårt anslag: rundt …».
            cleaned = text.replace("Vårt anslag: rundt ", "")
            match = forbidden.search(cleaned)
            self.assertIsNone(match, f"{where}: {match.group(0) if match else ''}\n{text}")

        for day in (date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 15),
                    date(2027, 1, 16), date(2027, 1, 31), date(2028, 2, 29)):
            for mask in range(16):
                if mask & 8 and not mask & 4:
                    continue
                m = self._variant(day, mask)
                r = mn.beregn_dag(m, day)
                nt = mn.beregn_nedtelling_no(m, day)
                for key, value in (("dag", r), ("nedtelling", nt)):
                    for field in ("kommentar_nb", "kommentar_en", "fakta_nb", "fakta_en",
                                  "begrunnelse_nb", "begrunnelse_en"):
                        if field in value:
                            check(value[field], f"{key} {day} {mask} {field}")

        for file, key in (("data/status.json", "nb"), ("data/en/status.json", "en")):
            data = json.loads((ROOT / file).read_text(encoding="utf-8"))
            check(data["norge_denne_maneden"]["kommentar"], file)
            for day, row in data["norge_daglig"]["dager"].items():
                check(row["kommentar"], f"{file} {day}")
        nb = json.loads((ROOT / "data/nedtelling.json").read_text(encoding="utf-8"))
        no = next(c for c in nb["land"] if c["iso"] == "NO")
        check(no["begrunnelse"], "data/nedtelling.json")
        en = json.loads((ROOT / "data/en/nedtelling.json").read_text(encoding="utf-8"))
        check(en["land"]["NO"]["begrunnelse"], "data/en/nedtelling.json")

        for page in ("index.html", "en/index.html", "test/index.html"):
            content = (ROOT / page).read_text(encoding="utf-8")
            note = re.search(r'<p class="cd-note" id="norge-note">(.*?)</p>', content, re.S)
            self.assertIsNotNone(note)
            check(note.group(1), page)
            start = content.index('id="kort-norge-spenn"')
            end = content.index("</p>", start)
            check(content[start:end], page + " skjult Norge-kort")

        for row in self._ui():
            check(row["text"], row["file"])

    def test_badge_and_countdown_use_same_norwegian_calendar_days(self) -> None:
        self.assertTrue(self._ui())

    def test_text_changes_with_time_and_country_data(self) -> None:
        before = mn.beregn_nedtelling_no(self.modell, date(2027, 1, 15))
        after = mn.beregn_nedtelling_no(self.modell, date(2027, 1, 16))
        self.assertIn("EU-dokumentene ventes i midten av januar.", before["begrunnelse_nb"])
        self.assertIn("EU-dokumentene er ennå ikke publisert.", after["begrunnelse_nb"])
        self.assertNotIn("ventes i midten av januar", after["begrunnelse_nb"])
        self.assertIn("The EU documents have not yet been published.", after["begrunnelse_en"])

        for mask, expected in (
            (1, "EU publiserte den endelige beslutningen 20. januar 2027"),
            (2, "20. januar 2027"),
            (4, "Statens vegvesen ga grønt lys 20. januar 2027"),
            (12, "Tesla rullet ut TAD til norske biler 20. januar 2027"),
        ):
            day = date(2027, 1, 20)
            m = self._variant(day, mask)
            self.assertIn(expected, mn.beregn_nedtelling_no(m, day)["begrunnelse_nb"])
            self.assertIn(expected, mn.beregn_dag(m, day)["kommentar_nb"])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nedtelling.json"
            path.write_text(json.dumps({"land": [
                {"iso": "SE", "status": "lansert"},
                {"iso": "DK", "status": "venter på EU-vedtak"},
                {"iso": "FI", "status": "lansert"},
            ]}), encoding="utf-8")
            with mock.patch.object(mn, "NEDT_PATH", path):
                self.assertEqual(mn._nordiske_med_tad(),
                                 ("Sverige og Finland har allerede TAD.", "Sweden and Finland already have TAD."))
                path.write_text(json.dumps({"land": [{"iso": "SE", "status": "lansert"}]}), encoding="utf-8")
                self.assertEqual(mn._nordiske_med_tad()[1], "Sweden already has TAD.")



    def test_hold_median_before_31_march(self) -> None:
        for ds in ("2027-01-23", "2027-02-15", "2027-03-01"):
            d = date.fromisoformat(ds)
            nt = mn.beregn_nedtelling_no(self.modell, d)
            self.assertLess(nt["estimert_dato"], "2027-03-31", ds)
            base = mn.beregn_nedtelling_no(self.modell, d, juster=False)
            self.assertGreaterEqual(base["estimert_dato"], "2027-03-31", ds)
            self.assertLessEqual(nt["estimert_dato"], base["estimert_dato"], ds)

    def test_news_that_moves_earlier_is_kept(self) -> None:
        d = date(2027, 2, 15)
        m = copy.deepcopy(self.modell)
        m["steg"][0]["fullfort_dato"] = "2027-01-20"
        m["steg"][0]["fullfort_kilde"] = "https://eur-lex.europa.eu/example"
        m["steg"][1]["fullfort_dato"] = "2027-01-25"
        m["steg"][1]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        m["steg"][2]["fullfort_dato"] = "2027-02-01"
        m["steg"][2]["fullfort_kilde"] = "https://www.vegvesen.no/example"
        held = mn.beregn_nedtelling_no(m, d)
        raw = mn.beregn_nedtelling_no(m, d, juster=False)
        self.assertEqual(held["estimert_dato"], raw["estimert_dato"])
        self.assertLess(held["estimert_dato"], "2027-03-31")

    def test_rule_never_moves_median_later(self) -> None:
        d = date(2027, 1, 10)
        held = mn.beregn_nedtelling_no(self.modell, d)
        raw = mn.beregn_nedtelling_no(self.modell, d, juster=False)
        self.assertEqual(held["estimert_dato"], raw["estimert_dato"])
        self.assertEqual(held["estimert_dato"], "2027-03-19")

    def test_limits_warning_without_absurd_values(self) -> None:
        d = date(2027, 3, 20)
        valg = mn.velg_justering(self.modell, d)
        self.assertTrue(valg["grenser_holder_ikke"])
        self.assertGreaterEqual(valg["median"], "2027-03-31")
        g = self.modell["redaksjonelt_mal"]["grenser"]
        self.assertLessEqual(valg["verdier"]["nasjonalt_for_eu_basis_andel"], g["nasjonalt_for_eu_basis_andel_maks"])
        self.assertLessEqual(valg["verdier"]["rask_avklaring_basis_andel"], g["rask_avklaring_basis_andel_maks"])
        self.assertGreaterEqual(valg["verdier"]["rask_median_dager"], g["rask_median_dager_min"])
        self.assertGreaterEqual(valg["verdier"]["svv_median_dager"], g["svv_median_dager_min"])
        self.assertLessEqual(valg["median"], valg["median_basis"])

    def test_rule_off_after_31_march(self) -> None:
        d = date(2027, 4, 1)
        valg = mn.velg_justering(self.modell, d)
        self.assertFalse(valg["aktiv"])
        self.assertFalse(valg["justert"])
        self.assertFalse(valg["grenser_holder_ikke"])
        held = mn.beregn_nedtelling_no(self.modell, d)
        raw = mn.beregn_nedtelling_no(self.modell, d, juster=False)
        self.assertEqual(held["estimert_dato"], raw["estimert_dato"])

    def test_log_only_when_assumptions_change(self) -> None:
        import tempfile
        modell = copy.deepcopy(self.modell)
        modell["redaksjonelt_mal"]["logg"] = []
        with tempfile.TemporaryDirectory() as tmp:
            mp = Path(tmp) / "norge-modell.json"
            dp = Path(tmp) / "norge-modell.md"
            mp.write_text(json.dumps(modell, ensure_ascii=False), encoding="utf-8")
            dp.write_text("# test" + chr(10) + chr(10) + "<!-- norge-justering-logg -->" + chr(10) + "<!-- /norge-justering-logg -->" + chr(10), encoding="utf-8")
            with mock.patch.object(mn, "MODELL_PATH", mp), mock.patch.object(mn, "DOCS_PATH", dp):
                v1 = mn.velg_justering(modell, date(2027, 1, 23))
                self.assertTrue(mn.oppdater_justeringslogg(modell, date(2027, 1, 23), v1))
                self.assertEqual(len(modell["redaksjonelt_mal"]["logg"]), 1)
                v2 = mn.velg_justering(modell, date(2027, 1, 23))
                self.assertFalse(mn.oppdater_justeringslogg(modell, date(2027, 1, 24), v2))
                self.assertEqual(len(modell["redaksjonelt_mal"]["logg"]), 1)
                v3 = mn.velg_justering(modell, date(2027, 2, 15))
                self.assertTrue(mn.oppdater_justeringslogg(modell, date(2027, 2, 15), v3))
                self.assertEqual(len(modell["redaksjonelt_mal"]["logg"]), 2)


if __name__ == "__main__":
    unittest.main()
