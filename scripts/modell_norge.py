#!/usr/bin/env python3
"""Daglig, deterministisk modell (v2) for Norge-kortet og Norges nedtelling på tadnorge.no.

Leser stegstatus, tidsfordelinger og dokumenterte signaler fra data/norge-modell.json,
beregner sannsynligheten for at norske Tesla-eiere kan bruke TAD før utgangen av
inneværende måned (Europe/Oslo) samt median og korteste 50 %-intervall ved eksakt
diskret konvolusjon (ingen tilfeldig Monte Carlo-støy), og skriver:
  - data/status.json        (norge_denne_maneden + norge_daglig for 60 dager)
  - data/en/status.json     (engelsk tekst + norsk_sha for begge)
  - data/nedtelling.json    (kun NO-raden: median, korteste 50 %-intervall og begrunnelse)
  - data/en/nedtelling.json (kun NO-raden + norsk_sha)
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
NEDT_PATH = DATA / "nedtelling.json"
EN_NEDT_PATH = DATA / "en" / "nedtelling.json"
OSLO = ZoneInfo("Europe/Oslo")

BASE_DATE = date(2026, 12, 22)
MAX_DAYS = 1500

MAANEDER_NB = [
    "januar", "februar", "mars", "april", "mai", "juni",
    "juli", "august", "september", "oktober", "november", "desember",
]
MONTHS_EN = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

STEG_IDS = ["eu_publisert", "rettslig_grunnlag", "svv_gront_lys", "tesla_utrulling"]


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


def _from_idx(i: int) -> date:
    return BASE_DATE + timedelta(days=i)


def _lognorm_pmf(median: float, sigma: float, min_day: int = 0, max_days: int = MAX_DAYS) -> list[float]:
    mu = math.log(max(0.05, median))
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


def _build_pmf(spec: dict, median_scale: float = 1.0, max_days: int = MAX_DAYS) -> list[float]:
    t = spec["type"]
    med = float(spec["median_dager"]) * median_scale
    sig = float(spec["sigma"])
    if t == "lognormal_dato":
        anker = date.fromisoformat(spec["anker_dato"])
        return _lognorm_pmf(med, sig, _idx(anker), max_days)
    if t == "lognormal_varighet":
        return _lognorm_pmf(med, sig, int(spec.get("min_dager", 0)), max_days)
    raise ValueError(f"Ukjent fordelingstype: {t!r}")


def _convolve(a: list[float], b: list[float], max_len: int) -> list[float]:
    res = [0.0] * (max_len + 1)
    lb = len(b)
    for i, pa in enumerate(a):
        if i > max_len:
            break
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
    s = max(0, start_idx)
    if s >= n:
        return [0.0] * n
    tail = max(0.0, 1.0 - sum(pmf))
    denom = sum(pmf[s:]) + tail
    if denom <= 0.0:
        return [0.0] * n
    out = [0.0] * n
    for i in range(s, n):
        out[i] = pmf[i] / denom
    return out


def _shift_dist(pmf: list[float], offset: int, max_len: int) -> list[float]:
    out = [0.0] * (max_len + 1)
    for j, pj in enumerate(pmf):
        pos = offset + j
        if pos > max_len:
            break
        if pj and pos >= 0:
            out[pos] = pj
    return out


def _point_dist(idx_pos: int, max_len: int) -> list[float]:
    out = [0.0] * (max_len + 1)
    if 0 <= idx_pos <= max_len:
        out[idx_pos] = 1.0
    return out


def valider_modell(modell: dict) -> list[str]:
    feil: list[str] = []
    steg = modell.get("steg")
    if not isinstance(steg, list) or len(steg) != 4:
        return ["norge-modell.json må ha nøyaktig 4 steg"]
    if [s.get("id") for s in steg] != STEG_IDS:
        feil.append(f"steg-id-er må være {STEG_IDS}")

    spor = modell.get("spor") or {}
    for k in ("nasjonalt_for_eu_basis_andel", "rask_avklaring_basis_andel"):
        v = spor.get(k)
        if not isinstance(v, (int, float)) or not (0.0 <= float(v) <= 1.0):
            feil.append(f"spor.{k} må være tall mellom 0 og 1")

    datoer: dict[str, date | None] = {}
    for s in steg:
        sid = s.get("id", "?")
        if not s.get("kilder") or not all(str(k).startswith("https://") for k in s["kilder"]):
            feil.append(f"steg {sid}: må ha minst én https-kilde")
        fd = s.get("fullfort_dato")
        if fd is not None:
            try:
                datoer[sid] = date.fromisoformat(fd)
            except ValueError:
                feil.append(f"steg {sid}: ugyldig fullfort_dato {fd!r}")
                datoer[sid] = None
            if not str(s.get("fullfort_kilde") or "").startswith("https://"):
                feil.append(f"steg {sid}: fullført steg må ha fullfort_kilde (https://...)")
        else:
            datoer[sid] = None

    # Tillat overlapp og annen rekkefølge (f.eks. rettslig_grunnlag/svv_gront_lys før eu_publisert),
    # men utrulling kan ikke skje før grønt lys fra SVV hvis begge er registrert.
    if datoer.get("tesla_utrulling") and datoer.get("svv_gront_lys"):
        if datoer["tesla_utrulling"] < datoer["svv_gront_lys"]:
            feil.append("tesla_utrulling kan ikke være før svv_gront_lys")

    # Valider signaler (unike id-er, kilde og dato når aktiv, ingen motstridende aktiv gruppe)
    signaler = modell.get("signaler")
    if not isinstance(signaler, list):
        feil.append("norge-modell.json må ha en signaler-liste")
        return feil
    sett_id: set[str] = set()
    aktive_grupper: dict[str, str] = {}
    for sig in signaler:
        sid = sig.get("id")
        if not sid or sid in sett_id:
            feil.append(f"signal mangler unik id: {sid!r}")
            continue
        sett_id.add(sid)
        if sig.get("retning") not in ("fremdrift", "tilbakeslag"):
            feil.append(f"signal {sid}: retning må være fremdrift eller tilbakeslag")
        if sig.get("erstattes_av_steg") not in STEG_IDS:
            feil.append(f"signal {sid}: ugyldig erstattes_av_steg {sig.get('erstattes_av_steg')!r}")
        if not isinstance(sig.get("aktiv"), bool):
            feil.append(f"signal {sid}: aktiv må være bool")
        if sig.get("aktiv"):
            try:
                date.fromisoformat(str(sig.get("dato") or ""))
            except ValueError:
                feil.append(f"signal {sid}: aktivt signal må ha gyldig ISO-dato")
            if not str(sig.get("kilde") or "").startswith("https://"):
                feil.append(f"signal {sid}: aktivt signal må ha kilde (https://...)")
            grp = sig.get("gruppe")
            if grp:
                if grp in aktive_grupper:
                    feil.append(f"signal {sid}: gruppe {grp!r} er allerede aktivert av {aktive_grupper[grp]}")
                aktive_grupper[grp] = sid
    return feil


def effektive_parametre(modell: dict, done_dates: dict[str, date | None], today: date) -> dict:
    """Beregner vekter og mediangradering fra basisverdier + aktive, uerstattede signaler."""
    spor = modell["spor"]
    w_nat = float(spor["nasjonalt_for_eu_basis_andel"])
    w_rask = float(spor["rask_avklaring_basis_andel"])
    skala = {
        "eu": 1.0,
        "nasjonalt": 1.0,
        "rask": 1.0,
        "treg": 1.0,
        "svv": 1.0,
        "tesla": 1.0,
    }
    aktive_signaler: list[dict] = []
    for sig in modell.get("signaler") or []:
        if not sig.get("aktiv"):
            continue
        sd = date.fromisoformat(sig["dato"])
        if sd > today:
            continue
        # Anti-dobbelttelling: ignorer signalet når steget det peker mot er fullført
        if done_dates.get(sig["erstattes_av_steg"]) is not None:
            continue
        aktive_signaler.append(sig)
        eff = sig.get("effekt") or {}
        w_nat += float(eff.get("nasjonalt_andel_delta", 0.0))
        w_rask += float(eff.get("rask_andel_delta", 0.0))
        if "eu_median_faktor" in eff:
            skala["eu"] *= float(eff["eu_median_faktor"])
        if "nasjonalt_median_faktor" in eff:
            skala["nasjonalt"] *= float(eff["nasjonalt_median_faktor"])
        if "rask_median_faktor" in eff:
            skala["rask"] *= float(eff["rask_median_faktor"])
        if "treg_median_faktor" in eff:
            skala["treg"] *= float(eff["treg_median_faktor"])
        if "svv_median_faktor" in eff:
            skala["svv"] *= float(eff["svv_median_faktor"])
        if "tesla_median_faktor" in eff:
            skala["tesla"] *= float(eff["tesla_median_faktor"])

    return {
        "w_nat": max(0.01, min(0.90, w_nat)),
        "w_rask": max(0.05, min(0.95, w_rask)),
        "skala": skala,
        "aktive_signaler": aktive_signaler,
    }


def _done_dates(modell: dict, today: date) -> dict[str, date | None]:
    out: dict[str, date | None] = {}
    for s in modell["steg"]:
        fd = s.get("fullfort_dato")
        if fd is not None:
            d = date.fromisoformat(fd)
            out[s["id"]] = d if d <= today else None
        else:
            out[s["id"]] = None
    return out


def beregn_fordeling(modell: dict, today: date, max_len: int = MAX_DAYS) -> tuple[dict[str, list[float]], dict[str, date | None], dict]:
    """Eksakt diskret konvolusjon av stegfordelingene (T1..T4) over 0..max_len."""
    td = _idx(today)
    if td < 0:
        raise ValueError(f"Dato {today} er før modellens startdato {BASE_DATE}")

    steg_map = {s["id"]: s for s in modell["steg"]}
    done = _done_dates(modell, today)
    par = effektive_parametre(modell, done, today)
    sk = par["skala"]
    w_nat = par["w_nat"]
    w_rask = par["w_rask"]

    p_eu = _build_pmf(steg_map["eu_publisert"]["fordeling"], sk["eu"], MAX_DAYS)
    p_nat = _build_pmf(steg_map["rettslig_grunnlag"]["fordeling_nasjonalt"], sk["nasjonalt"], MAX_DAYS)
    p_b1 = _build_pmf(steg_map["rettslig_grunnlag"]["fordeling_rask"], sk["rask"], MAX_DAYS)
    p_b2 = _build_pmf(steg_map["rettslig_grunnlag"]["fordeling_treg"], sk["treg"], MAX_DAYS)
    p_b_mix = [w_rask * x + (1.0 - w_rask) * y for x, y in zip(p_b1, p_b2)]
    p_svv = _build_pmf(steg_map["svv_gront_lys"]["fordeling"], sk["svv"], MAX_DAYS)
    p_tes = _build_pmf(steg_map["tesla_utrulling"]["fordeling"], sk["tesla"], MAX_DAYS)

    # T1 (EU-publisering)
    if done["eu_publisert"] is not None:
        T1 = _point_dist(_idx(done["eu_publisert"]), max_len)
    else:
        T1 = _condition_from(p_eu, td)[: max_len + 1]

    # Case 1: Utrulling er allerede registrert
    if done["tesla_utrulling"] is not None:
        t4i = _idx(done["tesla_utrulling"])
        T4 = _point_dist(t4i, max_len)
        T3 = _point_dist(_idx(done["svv_gront_lys"]), max_len) if done["svv_gront_lys"] else T4
        T2 = _point_dist(_idx(done["rettslig_grunnlag"]), max_len) if done["rettslig_grunnlag"] else T3
        return {"eu_publisert": T1, "rettslig_grunnlag": T2, "svv_gront_lys": T3, "tesla_utrulling": T4}, done, par

    # Case 2: SVV har gitt grønt lys (uavhengig av om EU/rettslig er markert)
    if done["svv_gront_lys"] is not None:
        t3i = _idx(done["svv_gront_lys"])
        T3 = _point_dist(t3i, max_len)
        T2 = _point_dist(_idx(done["rettslig_grunnlag"]), max_len) if done["rettslig_grunnlag"] else T3
        cond_t = _condition_from(p_tes, max(0, td - t3i))
        T4 = _shift_dist(cond_t, t3i, max_len)
        return {"eu_publisert": T1, "rettslig_grunnlag": T2, "svv_gront_lys": T3, "tesla_utrulling": T4}, done, par

    # Case 3: Rettslig grunnlag / nasjonalt unntak er på plass (også hvis før EU-publisering!)
    if done["rettslig_grunnlag"] is not None:
        t2i = _idx(done["rettslig_grunnlag"])
        T2 = _point_dist(t2i, max_len)
        cond_s = _condition_from(p_svv, max(0, td - t2i))
        T3 = _shift_dist(cond_s, t2i, max_len)
        T4 = _convolve(T3, p_tes, max_len)
        return {"eu_publisert": T1, "rettslig_grunnlag": T2, "svv_gront_lys": T3, "tesla_utrulling": T4}, done, par

    # Case 4: EU-beslutningen er publisert, Norge gjenstår
    if done["eu_publisert"] is not None:
        t1i = _idx(done["eu_publisert"])
        cond_b = _condition_from(p_b_mix, max(0, td - t1i))
        T2 = _shift_dist(cond_b, t1i, max_len)
        T3 = _convolve(T2, p_svv, max_len)
        T4 = _convolve(T3, p_tes, max_len)
        return {"eu_publisert": T1, "rettslig_grunnlag": T2, "svv_gront_lys": T3, "tesla_utrulling": T4}, done, par

    # Case 5: Ingen steg fullført – blanding av nasjonalt spor før EU (A) og hovedspor etter EU (B)
    T2_a = _condition_from(p_nat, td)[: max_len + 1]
    T3_a = _convolve(T2_a, p_svv, max_len)
    T4_a = _convolve(T3_a, p_tes, max_len)

    T2_b = _convolve(T1, p_b_mix, max_len)
    T3_b = _convolve(T2_b, p_svv, max_len)
    T4_b = _convolve(T3_b, p_tes, max_len)

    T2 = [w_nat * a + (1.0 - w_nat) * b for a, b in zip(T2_a, T2_b)]
    T3 = [w_nat * a + (1.0 - w_nat) * b for a, b in zip(T3_a, T3_b)]
    T4 = [w_nat * a + (1.0 - w_nat) * b for a, b in zip(T4_a, T4_b)]
    return {"eu_publisert": T1, "rettslig_grunnlag": T2, "svv_gront_lys": T3, "tesla_utrulling": T4}, done, par


def korteste_intervall(pmf: list[float], masse: float = 0.50) -> tuple[date, date, float]:
    """Finner det korteste sammenhengende datointervallet med samlet sannsynlighet >= masse."""
    n = len(pmf)
    best: tuple[int, int, int, float] | None = None
    cur = 0.0
    left = 0
    for right in range(n):
        cur += pmf[right]
        while left <= right and cur - pmf[left] >= masse:
            cur -= pmf[left]
            left += 1
        if cur >= masse:
            width = right - left
            if best is None or width < best[0]:
                best = (width, left, right, cur)
    if best is None:
        return _from_idx(0), _from_idx(n - 1), sum(pmf)
    return _from_idx(best[1]), _from_idx(best[2]), best[3]


def median_dato(pmf: list[float]) -> date:
    cum = 0.0
    for i, p in enumerate(pmf):
        cum += p
        if cum >= 0.50:
            return _from_idx(i)
    return _from_idx(len(pmf) - 1)


def beregn_nedtelling_no(modell: dict, today: date) -> dict:
    """Beregner median, korteste 50 %-intervall og lesertekst (NO + EN) for Norges nedtelling."""
    dists, done, _ = beregn_fordeling(modell, today, MAX_DAYS)
    T4 = dists["tesla_utrulling"]
    med = median_dato(T4)
    tidl, sen, masse = korteste_intervall(T4, 0.50)
    # Sørg for at median ligger innenfor [tidl, sen] også i randtilfeller
    if med < tidl:
        tidl = med
    if med > sen:
        sen = med

    fakta_nb = (
        "Statens vegvesen har ikke godkjent TAD for vanlige eiere. "
        "Etaten venter på de endelige dokumentene fra EU og vil deretter avklare prosessen "
        "med Samferdselsdepartementet og Tesla."
    )
    fakta_en = (
        "Statens vegvesen, the Norwegian Public Roads Administration, has not approved TAD for ordinary owners. "
        "The agency is awaiting the final EU documents and will then clarify the process "
        "with the Ministry of Transport and Tesla."
    )
    begr_nb = (
        f"{fakta_nb} "
        f"Den daglige Norge-modellen (samme som på forsiden) gir et mediananslag på {nb_dato(med)} "
        f"– halvparten av utfallene i modellen faller før denne datoen, og halvparten etter. "
        f"Det korteste 50 %-intervallet er {nb_dato(tidl)} – {nb_dato(sen)}. "
        "For Fords BlueCruise gikk det 470 dager fra Fords EU-kunngjøring 30. juli 2024 til norsk pressemelding "
        "12. november 2025, men vi vet ikke hvor mye som skyldtes norsk saksbehandling og hvor mye som gjaldt "
        "Fords egen utrulling; SVV og departementet konkluderte til slutt at EUs godkjenning gjaldt i Norge."
    )
    begr_en = (
        f"{fakta_en} "
        f"The daily Norway model (the same model as on the front page) gives a median estimate of {en_dato(med)} "
        f"– half of the modelled outcomes fall before this date, and half after. "
        f"The shortest 50 per cent interval is {en_dato(tidl)} – {en_dato(sen)}. "
        "For Ford’s BlueCruise, 470 days elapsed between Ford’s EU announcement on 30 July 2024 and its Norwegian "
        "press release on 12 November 2025, but it is not publicly documented how much was Norwegian processing "
        "versus Ford’s own rollout; Statens vegvesen and the ministry ultimately concluded that the EU approval applied in Norway."
    )
    return {
        "generert_dato": today.isoformat(),
        "estimert_dato": med.isoformat(),
        "estimert_tidligst": tidl.isoformat(),
        "estimert_senest": sen.isoformat(),
        "masse_50": round(masse, 4),
        "fakta_nb": fakta_nb,
        "fakta_en": fakta_en,
        "begrunnelse_nb": begr_nb,
        "begrunnelse_en": begr_en,
    }


def beregn_dag(modell: dict, today: date) -> dict:
    """Beregner sannsynlighet, marginale stegprosenter og tekst (NO + EN) for én dato."""
    eom = month_end(today)
    M = _idx(eom)
    dists, done, par = beregn_fordeling(modell, today, M)

    P = {sid: sum(dists[sid][: M + 1]) for sid in STEG_IDS}

    if done["tesla_utrulling"] is not None:
        prosent = 100
    else:
        prosent = min(99, int(round(100.0 * P["tesla_utrulling"])))

    steg_pct: dict[str, int | None] = {}
    for sid in STEG_IDS:
        if done[sid] is not None:
            steg_pct[sid] = None
        elif sid == "tesla_utrulling":
            steg_pct[sid] = prosent
        else:
            steg_pct[sid] = min(99, int(round(100.0 * P[sid])))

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

    if done["eu_publisert"] is None:
        if today <= date(2027, 1, 15):
            intro_nb.append("EU-dokumentene ventes i midten av januar 2027, og Statens vegvesen vil først deretter avklare prosessen med Samferdselsdepartementet og Tesla.")
            intro_en.append("The EU documents are expected in mid-January 2027, and Statens vegvesen will only then clarify the process with the Ministry of Transport and Tesla.")
        else:
            intro_nb.append("EU-beslutningen er ennå ikke publisert, og Statens vegvesen vil først etter publisering avklare prosessen med Samferdselsdepartementet og Tesla.")
            intro_en.append("The EU decision has not yet been published, and Statens vegvesen will clarify the process with the Ministry of Transport and Tesla once it is published.")
    if done["rettslig_grunnlag"] is None and done["eu_publisert"] is None:
        intro_nb.append("Samtidig kan Norge i prinsippet godta Nederlands foreløpige godkjenning før EU-publisering, slik Sverige gjorde 28. desember 2026.")
        intro_en.append("At the same time, Norway could in principle accept the Netherlands’ provisional approval ahead of EU publication, as Sweden did on 28 December 2026.")
    if done["svv_gront_lys"] is None:
        intro_nb.append("Stegene kan overlappe eller skje i ulik rekkefølge, så sjansen for hvert steg kan ikke ganges rett sammen.")
        intro_en.append("The steps can overlap or happen in a different order, so the individual step chances cannot simply be multiplied together.")

    gjenstaar = sum(1 for sid in STEG_IDS if done[sid] is None)
    overskrift_nb = (
        "Alle fire steg er fullført:"
        if gjenstaar == 0
        else f"Sjanse innen {nb_dato(eom)} per steg:"
    )
    overskrift_en = (
        "All four steps are completed:"
        if gjenstaar == 0
        else f"Chance by {en_dato(eom)} per step:"
    )

    linjer_nb = [" ".join(intro_nb), overskrift_nb]
    linjer_en = [" ".join(intro_en), overskrift_en]
    for s in modell["steg"]:
        sid = s["id"]
        if done[sid] is not None:
            linjer_nb.append(f"– {s['navn_nb']}: fullført {nb_dato(done[sid])}")
            linjer_en.append(f"– {s['navn_en']}: completed {en_dato(done[sid])}")
        else:
            pct = steg_pct[sid]
            assert pct is not None
            suffix_nb = " (samlet)" if sid == "tesla_utrulling" else ""
            suffix_en = " (overall)" if sid == "tesla_utrulling" else ""
            linjer_nb.append(f"– {s['navn_nb']}{suffix_nb}: {pct} %")
            linjer_en.append(f"– {s['navn_en']}{suffix_en}: {pct} per cent")

    return {
        "dato": today.isoformat(),
        "prosent": prosent,
        "eksakt": P["tesla_utrulling"],
        "steg_prosent": [steg_pct[sid] for sid in STEG_IDS],
        "aktive_signaler": [s["id"] for s in par["aktive_signaler"]],
        "kommentar_nb": "\n".join(linjer_nb),
        "kommentar_en": "\n".join(linjer_en),
    }


def beregn_serie(modell: dict, start: date, dager: int | None = None) -> tuple[dict, dict]:
    n = int(dager if dager is not None else modell.get("horisont_dager", 60))
    dager_nb: dict[str, dict] = {}
    dager_en: dict[str, dict] = {}
    for offset in range(n):
        d = start + timedelta(days=offset)
        r = beregn_dag(modell, d)
        key = d.isoformat()
        dager_nb[key] = {"prosent": r["prosent"], "kommentar": r["kommentar_nb"]}
        dager_en[key] = {"kommentar": r["kommentar_en"]}
    return (
        {
            "modell_versjon": modell.get("versjon", 2),
            "generert_dato": start.isoformat(),
            "dager": dager_nb,
        },
        {"dager": dager_en},
    )


def _fyll_maaned_aar(tekst: str, d: date, lang: str = "nb") -> str:
    v = en_mnd_aar(d) if lang == "en" else nb_mnd_aar(d)
    return tekst.replace("{maaned_aar}", v).replace("{month_year}", v)


def _oppdater_html_kort(path: Path, prosent: int, etikett: str, kommentar: str, d: date, lang: str = "nb") -> None:
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    et_fylt = html.escape(_fyll_maaned_aar(etikett, d, lang), quote=False)
    kom_esc = html.escape(kommentar, quote=False)
    text = re.sub(
        r'(<div class="stat-card" id="kort-norge" data-prosent=")[^"]*(")',
        lambda m: m.group(1) + str(prosent) + m.group(2),
        text,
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
        lambda m: m.group(1) + et_fylt + m.group(2),
        text,
        count=1,
        flags=re.S,
    )
    text = re.sub(
        r'(<p class="cd-note" id="norge-note">).*?(</p>)',
        lambda m: m.group(1) + kom_esc + m.group(2),
        text,
        count=1,
        flags=re.S,
    )
    path.write_text(text, encoding="utf-8")


def main() -> int:
    check = "--check" in sys.argv
    today = oslo_today()
    for i, a in enumerate(sys.argv[1:]):
        if a == "--today" and i + 2 < len(sys.argv):
            today = date.fromisoformat(sys.argv[i + 2])
        elif a.startswith("--today="):
            today = date.fromisoformat(a.split("=", 1)[1])

    modell = json.loads(MODELL_PATH.read_text(encoding="utf-8"))
    feil = valider_modell(modell)
    if feil:
        for f in feil:
            print(f"FEIL: {f}", file=sys.stderr)
        return 1

    status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    en_status = json.loads(EN_STATUS_PATH.read_text(encoding="utf-8"))
    nedt = json.loads(NEDT_PATH.read_text(encoding="utf-8"))
    en_nedt = json.loads(EN_NEDT_PATH.read_text(encoding="utf-8"))

    sys.path.insert(0, str(ROOT / "scripts"))
    import validate_engelsk as ve

    if check:
        nd = status.get("norge_daglig")
        if not isinstance(nd, dict) or not nd.get("generert_dato"):
            print("FEIL: data/status.json mangler norge_daglig.generert_dato", file=sys.stderr)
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

        # Sjekk NO-raden i data/nedtelling.json mot samme generert_dato
        no_rad = next((c for c in nedt.get("land") or [] if c.get("iso") == "NO"), None)
        if not no_rad:
            avvik.append("data/nedtelling.json mangler NO")
        else:
            nt_gen = date.fromisoformat(no_rad.get("modell_generert_dato") or gen_dato.isoformat())
            forv_nt = beregn_nedtelling_no(modell, nt_gen)
            if no_rad.get("modell_type") != "norge_modell":
                avvik.append("data/nedtelling.json NO har ikke modell_type=norge_modell")
            for k in ("estimert_dato", "estimert_tidligst", "estimert_senest"):
                if no_rad.get(k) != forv_nt[k]:
                    avvik.append(f"data/nedtelling.json NO.{k} avviker ({no_rad.get(k)} != {forv_nt[k]})")
            if no_rad.get("begrunnelse") != forv_nt["begrunnelse_nb"]:
                avvik.append("data/nedtelling.json NO.begrunnelse avviker fra modellen")
            en_no = (en_nedt.get("land") or {}).get("NO") or {}
            if en_no.get("begrunnelse") != forv_nt["begrunnelse_en"]:
                avvik.append("data/en/nedtelling.json NO.begrunnelse avviker fra modellen")

        if avvik:
            for a in avvik:
                print(f"FEIL: {a}", file=sys.stderr)
            return 1
        print(f"Norge-modell: 0 avvik ({len(forventet_nb['dager'])} dager fra {gen_dato}, nedtelling NO synkronisert)")
        return 0

    # Skriv status.json + en/status.json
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

    # Skriv NO-raden i data/nedtelling.json + data/en/nedtelling.json (rører ikke andre land)
    nt_no = beregn_nedtelling_no(modell, today)
    for c in nedt.get("land") or []:
        if c.get("iso") == "NO":
            c["modell_type"] = "norge_modell"
            c["modell_steg"] = "Norge-modell"
            c["modell_generert_dato"] = nt_no["generert_dato"]
            c["estimert_dato"] = nt_no["estimert_dato"]
            c["estimert_tidligst"] = nt_no["estimert_tidligst"]
            c["estimert_senest"] = nt_no["estimert_senest"]
            c["fakta"] = nt_no["fakta_nb"]
            c["begrunnelse"] = nt_no["begrunnelse_nb"]
            c["sist_oppdatert"] = today.isoformat()
            c["kilder"] = [
                "https://www.vegvesen.no/fag/trafikk/its-portalen/its-i-statens-vegvesen/metr/forerstottesystemer/",
                "https://lovdata.no/LTI/forskrift/2022-06-28-1233",
                "https://ford-no.mynewsdesk.com/pressreleases/ford-bluecruise-godkjent-for-bruk-paa-norske-motorveier-3415374",
                "https://www.vg.no/nyheter/i/GPQxjV/tesla-kan-faa-groent-lys-i-norge-bekymret",
            ]
            en_nedt.setdefault("land", {})["NO"] = {
                "norsk_sha": ve.sha(ve.kilde_land(c)),
                "fakta": nt_no["fakta_en"],
                "begrunnelse": nt_no["begrunnelse_en"],
            }
            break
    NEDT_PATH.write_text(json.dumps(nedt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    EN_NEDT_PATH.write_text(json.dumps(en_nedt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Oppdater statisk HTML-fallback på forsiden, /en/ og /test/
    _oppdater_html_kort(ROOT / "index.html", idag_nb["prosent"], modell["etikett_nb"], idag_nb["kommentar"], today, "nb")
    _oppdater_html_kort(ROOT / "en" / "index.html", idag_nb["prosent"], modell["etikett_en"], idag_en["kommentar"], today, "en")
    _oppdater_html_kort(ROOT / "test" / "index.html", idag_nb["prosent"], modell["etikett_nb"], idag_nb["kommentar"], today, "nb")

    print(
        f"Norge-modell oppdatert for {today}: {idag_nb['prosent']} % "
        f"(median {nt_no['estimert_dato']}, 50 %-intervall {nt_no['estimert_tidligst']}..{nt_no['estimert_senest']}, "
        f"{len(daglig_nb['dager'])} dager)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
