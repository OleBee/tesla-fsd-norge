#!/usr/bin/env python3
"""Daglig, deterministisk modell for Norge-kortet på tadnorge.no.

Leser stegstatus og tidsfordelinger fra data/norge-modell.json, beregner
sannsynligheten for at norske Tesla-eiere kan bruke TAD før utgangen av
inneværende måned (Europe/Oslo) ved eksakt diskret konvolusjon, og skriver:
  - data/status.json     (norge_denne_maneden + norge_daglig for 60 dager)
  - data/en/status.json  (engelsk tekst + norsk_sha for begge)
  - index.html, en/index.html, test/index.html (statisk fallback for Norge-kortet)

Bruk (fra repo-roten):
  python3 scripts/modell_norge.py [--today YYYY-MM-DD]
  python3 scripts/modell_norge.py --check
"""
from __future__ import annotations

import html
import json
import math
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MODELL_PATH = DATA / "norge-modell.json"
STATUS_PATH = DATA / "status.json"
EN_STATUS_PATH = DATA / "en" / "status.json"
OSLO = ZoneInfo("Europe/Oslo")

BASE_DATE = date(2026, 12, 22)
MAX_DAYS = 1600

MAANEDER_NB = [
    "januar", "februar", "mars", "april", "mai", "juni",
    "juli", "august", "september", "oktober", "november", "desember",
]
MONTHS_EN = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def oslo_today() -> date:
    return datetime.now(timezone.utc).astimezone(OSLO).date()


def month_end(d: date) -> date:
    nxt = date(d.year + (1 if d.month == 12 else 0), (d.month % 12) + 1, 1)
    return nxt - timedelta(days=1)


def nb_dato(d: date) -> str:
    return f"{d.day}. {MAANEDER_NB[d.month - 1]} {d.year}"


def en_dato(d: date) -> str:
    return f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}"


def nb_mnd_aar(d: date) -> str:
    return f"{MAANEDER_NB[d.month - 1]} {d.year}"


def en_mnd_aar(d: date) -> str:
    return f"{MONTHS_EN[d.month - 1]} {d.year}"


def _idx(d: date) -> int:
    return (d - BASE_DATE).days


def _lognorm_pmf(median: float, sigma: float, min_day: int = 0, max_days: int = MAX_DAYS) -> list[float]:
    mu = math.log(median)
    denom = sigma * math.sqrt(2.0)

    def cdf(x: float) -> float:
        if x <= 0.0:
            return 0.0
        return 0.5 * (1.0 + math.erf((math.log(x) - mu) / denom))

    pmf = [0.0] * (max_days + 1)
    for k in range(max(0, min_day), max_days + 1):
        x0 = k - min_day
        pmf[k] = cdf(x0 + 1.0) - cdf(x0)
    return pmf


def _build_step_pmf(spec: dict, max_days: int = MAX_DAYS) -> list[float]:
    t = spec["type"]
    if t == "lognormal_dato":
        anker = date.fromisoformat(spec["anker_dato"])
        return _lognorm_pmf(float(spec["median_dager"]), float(spec["sigma"]), _idx(anker), max_days)
    if t == "lognormal_varighet":
        return _lognorm_pmf(
            float(spec["median_dager"]),
            float(spec["sigma"]),
            int(spec.get("min_dager", 0)),
            max_days,
        )
    if t == "blanding_lognormal_varighet":
        w = float(spec["rask_andel"])
        r = spec["rask"]
        tr = spec["treg"]
        a = _lognorm_pmf(float(r["median_dager"]), float(r["sigma"]), int(r.get("min_dager", 0)), max_days)
        b = _lognorm_pmf(float(tr["median_dager"]), float(tr["sigma"]), int(tr.get("min_dager", 0)), max_days)
        return [w * x + (1.0 - w) * y for x, y in zip(a, b)]
    raise ValueError(f"Ukjent fordelingstype: {t!r}")


def _convolve(a: list[float], b: list[float], max_len: int = MAX_DAYS) -> list[float]:
    res = [0.0] * (max_len + 1)
    lb = len(b)
    for i, pa in enumerate(a):
        if pa == 0.0:
            continue
        lim = min(lb, max_len + 1 - i)
        for j in range(lim):
            pb = b[j]
            if pb:
                res[i + j] += pa * pb
    return res


def _condition_from(pmf: list[float], start_idx: int) -> list[float]:
    n = len(pmf)
    if start_idx < 0:
        start_idx = 0
    if start_idx >= n:
        return [0.0] * n
    tail = max(0.0, 1.0 - sum(pmf))
    denom = sum(pmf[start_idx:]) + tail
    if denom <= 0.0:
        return [0.0] * n
    out = [0.0] * n
    for i in range(start_idx, n):
        out[i] = pmf[i] / denom
    return out


def valider_modell(modell: dict) -> list[str]:
    feil: list[str] = []
    steg = modell.get("steg")
    if not isinstance(steg, list) or len(steg) != 4:
        return ["norge-modell.json må ha nøyaktig 4 steg"]
    forventet = ["eu_publisert", "rettslig_grunnlag", "svv_gront_lys", "tesla_utrulling"]
    if [s.get("id") for s in steg] != forventet:
        feil.append(f"steg-id-er må være {forventet}")
    sett_ikke_fullfort = False
    forrige_dato: date | None = None
    for s in steg:
        sid = s.get("id", "?")
        if not s.get("kilder") or not all(str(k).startswith("https://") for k in s["kilder"]):
            feil.append(f"steg {sid}: må ha minst én https-kilde")
        fd = s.get("fullfort_dato")
        if fd is not None:
            if sett_ikke_fullfort:
                feil.append(f"steg {sid}: kan ikke være fullført før tidligere steg er fullført")
            try:
                d = date.fromisoformat(fd)
            except ValueError:
                feil.append(f"steg {sid}: ugyldig fullfort_dato {fd!r}")
                d = None
            if d and forrige_dato and d < forrige_dato:
                feil.append(f"steg {sid}: fullfort_dato {fd} er før forrige steg ({forrige_dato})")
            if d:
                forrige_dato = d
            if not str(s.get("fullfort_kilde") or "").startswith("https://"):
                feil.append(f"steg {sid}: fullført steg må ha fullfort_kilde (https://...)")
        else:
            sett_ikke_fullfort = True
    return feil


def _avstem_prosenter(raw_c: list[float | None], target_pct: int) -> list[int | None]:
    """Runder betingede stegprosenter til heltall og justerer eventuelt ett steg
    med ±1 prosentpoeng nærmest en 0,5-grense slik at round(prod) == target_pct."""
    rounded: list[int | None] = []
    for c in raw_c:
        if c is None:
            rounded.append(None)
        else:
            rounded.append(max(0, min(99, int(round(100.0 * c)))))

    active = [i for i, r in enumerate(rounded) if r is not None]
    if not active:
        return rounded

    def prod_pct(vals: list[int | None]) -> int:
        p = 1.0
        for i in active:
            p *= (vals[i] or 0) / 100.0
        return min(99, int(round(100.0 * p)))

    if prod_pct(rounded) == target_pct:
        return rounded

    best: tuple[float, list[int | None]] | None = None
    for i in active:
        assert raw_c[i] is not None and rounded[i] is not None
        for delta in (-1, 1):
            cand = rounded[i] + delta
            if not (0 <= cand <= 99):
                continue
            trial = list(rounded)
            trial[i] = cand
            if prod_pct(trial) == target_pct:
                err = abs(cand - 100.0 * raw_c[i])
                if best is None or err < best[0]:
                    best = (err, trial)
    if best is not None:
        return best[1]
    return rounded


def beregn_dag(modell: dict, today: date, pmfs: list[list[float]] | None = None) -> dict:
    """Beregner sannsynlighet, stegprosenter og tekst (NO + EN) for én dato."""
    steg = modell["steg"]
    if pmfs is None:
        pmfs = [_build_step_pmf(s["fordeling"]) for s in steg]

    eom = month_end(today)
    M = _idx(eom)
    td = _idx(today)
    if td < 0:
        raise ValueError(f"Dato {today} er før modellens startdato {BASE_DATE}")

    done_dates: list[date | None] = []
    for s in steg:
        fd = s.get("fullfort_dato")
        if fd is not None:
            d = date.fromisoformat(fd)
            done_dates.append(d if d <= today else None)
        else:
            done_dates.append(None)

    # Sekvensiell betinget konvolusjon av T1, T2, T3, T4 (trenger bare 0..M)
    T: list[list[float]] = []
    for k in range(4):
        if done_dates[k] is not None:
            dist = [0.0] * (M + 1)
            di = _idx(done_dates[k])
            if 0 <= di <= M:
                dist[di] = 1.0
            T.append(dist)
        elif k == 0:
            T.append(_condition_from(pmfs[0], td)[: M + 1])
        elif done_dates[k - 1] is not None:
            prev_i = _idx(done_dates[k - 1])
            elapsed = max(0, td - prev_i)
            cond_d = _condition_from(pmfs[k], elapsed)
            dist = [0.0] * (M + 1)
            for j, pj in enumerate(cond_d):
                if prev_i + j > M:
                    break
                if pj and prev_i + j >= 0:
                    dist[prev_i + j] = pj
            T.append(dist)
        else:
            T.append(_convolve(T[k - 1], pmfs[k], M))

    P = [sum(T[k][: M + 1]) for k in range(4)]

    if done_dates[3] is not None:
        prosent = 100
        raw_c: list[float | None] = [None, None, None, None]
    else:
        prosent = min(99, int(round(100.0 * P[3])))
        raw_c = []
        for k in range(4):
            if done_dates[k] is not None:
                raw_c.append(None)
            elif k == 0:
                raw_c.append(P[0])
            else:
                raw_c.append(P[k] / P[k - 1] if P[k - 1] > 1e-12 else 0.0)

    steg_pct = _avstem_prosenter(raw_c, prosent)

    # Bygg kort, naturlig tekst på norsk og engelsk uten statiske fraser som utdateres
    dager_igjen = (eom - today).days + 1
    dager_nb = "1 dag" if dager_igjen == 1 else f"{dager_igjen} dager"
    days_en = "1 day remains" if dager_igjen == 1 else f"{dager_igjen} days remain"

    intro_nb = [
        "Vår egen vurdering – ikke fra Statens vegvesen.",
        f"Det er {dager_nb} igjen av {nb_mnd_aar(today)}.",
    ]
    intro_en = [
        "Our own assessment – not from Statens vegvesen.",
        f"{days_en} in {en_mnd_aar(today)}.",
    ]

    if done_dates[0] is None:
        if today <= date(2027, 1, 15):
            intro_nb.append("EU-dokumentene ventes i midten av januar 2027.")
            intro_en.append("The EU documents are expected in mid-January 2027.")
        else:
            intro_nb.append("EU-beslutningen er ennå ikke publisert.")
            intro_en.append("The EU decision has not yet been published.")
    if done_dates[1] is None:
        intro_nb.append("Med Fords BlueCruise tok den norske avklaringen 470 dager, men Sveriges ja 28. desember 2026 øker presset.")
        intro_en.append("For Ford’s BlueCruise, the Norwegian decision took 470 days, but Sweden’s approval on 28 December 2026 increases the pressure.")
    if done_dates[2] is None:
        intro_nb.append("Vegvesenet vil fortsatt ha hendene på rattet i tettbygd strøk og er imot fart over fartsgrensen, men har sagt at etaten kan gi samlet godkjenning for rundt 80 000 biler.")
        intro_en.append("Statens vegvesen still wants hands on the wheel in built-up areas and opposes exceeding the speed limit, but has said it could grant collective approval for around 80,000 cars.")

    gjenstaar = sum(1 for d in done_dates if d is None)
    overskrift_nb = {
        4: f"Fire steg må på plass innen {nb_dato(eom)}:",
        3: f"Tre steg gjenstår innen {nb_dato(eom)}:",
        2: f"To steg gjenstår innen {nb_dato(eom)}:",
        1: f"Ett steg gjenstår innen {nb_dato(eom)}:",
        0: "Alle fire steg er fullført:",
    }[gjenstaar]
    overskrift_en = {
        4: f"Four steps must be completed by {en_dato(eom)}:",
        3: f"Three steps remain by {en_dato(eom)}:",
        2: f"Two steps remain by {en_dato(eom)}:",
        1: f"One step remains by {en_dato(eom)}:",
        0: "All four steps are completed:",
    }[gjenstaar]

    linjer_nb = [" ".join(intro_nb), overskrift_nb]
    linjer_en = [" ".join(intro_en), overskrift_en]
    faktorer_nb: list[str] = []
    faktorer_en: list[str] = []
    for k, s in enumerate(steg):
        if done_dates[k] is not None:
            linjer_nb.append(f"– {s['navn_nb']}: fullført {nb_dato(done_dates[k])}")
            linjer_en.append(f"– {s['navn_en']}: completed {en_dato(done_dates[k])}")
        else:
            pct = steg_pct[k]
            assert pct is not None
            linjer_nb.append(f"– {s['navn_nb']}: {pct} %")
            linjer_en.append(f"– {s['navn_en']}: {pct} per cent")
            faktorer_nb.append(f"{pct / 100:.2f}".replace(".", ","))
            faktorer_en.append(f"{pct / 100:.2f}")

    if len(faktorer_nb) >= 2:
        linjer_nb.append(f"Samlet: {' × '.join(faktorer_nb)} = {prosent} %.")
        linjer_en.append(f"Combined: {' × '.join(faktorer_en)} = {prosent} per cent.")
    else:
        linjer_nb.append(f"Samlet: {prosent} %.")
        linjer_en.append(f"Combined: {prosent} per cent.")

    return {
        "dato": today.isoformat(),
        "prosent": prosent,
        "eksakt": P[3],
        "steg_prosent": steg_pct,
        "kommentar_nb": "\n".join(linjer_nb),
        "kommentar_en": "\n".join(linjer_en),
    }


def beregn_serie(modell: dict, start: date, dager: int | None = None) -> tuple[dict, dict]:
    """Returnerer (norge_daglig_nb, norge_daglig_en) for start .. start + dager - 1."""
    n = int(dager if dager is not None else modell.get("horisont_dager", 60))
    pmfs = [_build_step_pmf(s["fordeling"]) for s in modell["steg"]]
    dager_nb: dict[str, dict] = {}
    dager_en: dict[str, dict] = {}
    for offset in range(n):
        d = start + timedelta(days=offset)
        r = beregn_dag(modell, d, pmfs)
        dager_nb[d.isoformat()] = {"prosent": r["prosent"], "kommentar": r["kommentar_nb"]}
        dager_en[d.isoformat()] = {"kommentar": r["kommentar_en"]}
    return (
        {"generert_dato": start.isoformat(), "dager": dager_nb},
        {"dager": dager_en},
    )


def _sett_statisk_kort(path: Path, prosent: int, etikett: str, kommentar: str) -> bool:
    if not path.exists():
        return False
    orig = path.read_text(encoding="utf-8")
    text = re.sub(
        r'(<div class="stat-card" id="kort-norge" data-prosent=")[^"]*(")',
        lambda m: m.group(1) + str(prosent) + m.group(2),
        orig,
        count=1,
    )
    text = re.sub(
        r'(<span id="norge-tall">)[^<]*(</span>)',
        lambda m: m.group(1) + str(prosent) + m.group(2),
        text,
        count=1,
    )
    text = re.sub(
        r'(<p class="stat-label" id="norge-etikett">).*?(</p>)',
        lambda m: m.group(1) + html.escape(etikett, quote=False) + m.group(2),
        text,
        count=1,
        flags=re.S,
    )
    text = re.sub(
        r'(<p class="cd-note" id="norge-note">).*?(</p>)',
        lambda m: m.group(1) + html.escape(kommentar, quote=False) + m.group(2),
        text,
        count=1,
        flags=re.S,
    )
    if text != orig:
        path.write_text(text, encoding="utf-8")
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    check = "--check" in args
    today = oslo_today()
    if "--today" in args:
        today = date.fromisoformat(args[args.index("--today") + 1])

    modell = json.loads(MODELL_PATH.read_text(encoding="utf-8"))
    feil = valider_modell(modell)
    if feil:
        for m in feil:
            print("FEIL:", m)
        return 1

    status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    en_status = json.loads(EN_STATUS_PATH.read_text(encoding="utf-8"))

    sys.path.insert(0, str(ROOT / "scripts"))
    import validate_engelsk as ve

    if check:
        nd = status.get("norge_daglig")
        if not isinstance(nd, dict) or not nd.get("generert_dato"):
            print("FEIL: data/status.json mangler norge_daglig.generert_dato – kjør python3 scripts/modell_norge.py")
            return 1
        gen_dato = date.fromisoformat(nd["generert_dato"])
        forventet_nb, forventet_en = beregn_serie(modell, gen_dato)
        idag_nb = forventet_nb["dager"][gen_dato.isoformat()]
        idag_en = forventet_en["dager"][gen_dato.isoformat()]
        avvik: list[str] = []
        if status.get("norge_denne_maneden") != {
            "prosent": idag_nb["prosent"],
            "etikett": modell["etikett_nb"],
            "kommentar": idag_nb["kommentar"],
        }:
            avvik.append("data/status.json norge_denne_maneden avviker fra modellen")
        if status.get("norge_daglig") != forventet_nb:
            avvik.append("data/status.json norge_daglig avviker fra modellen")
        if "norge_fra_januar" in status or "norge_fra_januar" in en_status:
            avvik.append("gammel norge_fra_januar-blokk finnes fortsatt")
        if en_status.get("norge_denne_maneden") != {
            "etikett": modell["etikett_en"],
            "kommentar": idag_en["kommentar"],
        }:
            avvik.append("data/en/status.json norge_denne_maneden avviker fra modellen")
        if (en_status.get("norge_daglig") or {}).get("dager") != forventet_en["dager"]:
            avvik.append("data/en/status.json norge_daglig.dager avviker fra modellen")
        if avvik:
            for a in avvik:
                print("FEIL:", a)
            return 1
        print(f"Norge-modell: 0 avvik ({len(forventet_nb['dager'])} dager fra {gen_dato.isoformat()})")
        return 0

    daglig_nb, daglig_en = beregn_serie(modell, today)
    idag_nb = daglig_nb["dager"][today.isoformat()]
    idag_en = daglig_en["dager"][today.isoformat()]

    status["norge_denne_maneden"] = {
        "prosent": idag_nb["prosent"],
        "etikett": modell["etikett_nb"],
        "kommentar": idag_nb["kommentar"],
    }
    status["norge_daglig"] = daglig_nb
    status.pop("norge_fra_januar", None)
    STATUS_PATH.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    en_status["norge_denne_maneden"] = {
        "etikett": modell["etikett_en"],
        "kommentar": idag_en["kommentar"],
    }
    en_status["norge_daglig"] = {
        "norsk_sha": ve.sha(daglig_nb),
        "dager": daglig_en["dager"],
    }
    en_status.pop("norge_fra_januar", None)
    en_status.setdefault("norsk_sha", {})["norge_denne_maneden"] = ve.sha(
        ve.kilde_status(status, "norge_denne_maneden")
    )
    EN_STATUS_PATH.write_text(json.dumps(en_status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    etikett_nb = modell["etikett_nb"].replace("{maaned_aar}", nb_mnd_aar(today))
    etikett_en = modell["etikett_en"].replace("{month_year}", en_mnd_aar(today))
    _sett_statisk_kort(ROOT / "index.html", idag_nb["prosent"], etikett_nb, idag_nb["kommentar"])
    _sett_statisk_kort(ROOT / "test" / "index.html", idag_nb["prosent"], etikett_nb, idag_nb["kommentar"])
    _sett_statisk_kort(ROOT / "en" / "index.html", idag_nb["prosent"], etikett_en, idag_en["kommentar"])

    print(
        f"Norge-modell oppdatert for {today.isoformat()}: {idag_nb['prosent']} % "
        f"({len(daglig_nb['dager'])} dager forhåndsberegnet)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
