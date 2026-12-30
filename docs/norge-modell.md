# Daglig modell for Norge-kortet og Norges nedtelling (v2)

Denne dokumentasjonen beskriver hvordan den daglige Norge-modellen i `scripts/modell_norge.py` og `data/norge-modell.json` beregner både:
- **Norge-kortet** på `/`, `/en/` og `/test/` (sjansen for at vanlige norske Tesla-eiere kan bruke TAD før utgangen av inneværende måned i `Europe/Oslo`), og
- **Norges rad i nedtellingen** (`data/nedtelling.json` og `data/en/nedtelling.json`, vist på `/nedtelling/`, `/en/countdown/` og i mobilfanen): **mediananslag** og **korteste 50 %-intervall**.

Andre land i nedtellingen (inkludert Island og Liechtenstein) håndteres fortsatt av `scripts/modell_nedtelling.py` og røres ikke av `modell_norge.py`.

## Rettslig og historisk grunnlag (primærkilder)

- **Bilforskriften (FOR-2022-06-28-1233) § 3-1** ([Lovdata](https://lovdata.no/LTI/forskrift/2022-06-28-1233)): Forordning (EU) 2018/858 gjelder allerede som norsk forskrift for EU-typegodkjenning.
- **Artikkel 39 i forordning (EU) 2018/858** ([EUR-Lex](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02018R0858-20240701)): EU-kommisjonen gir nasjonal myndighet tillatelse ved en gjennomføringsrettsakt (art. 39(3)), ikke en generell lovendring. Etter art. 39(5) kan andre land også godta en foreløpig nasjonal godkjenning før EU-vedtaket, slik Sverige gjorde 28. desember 2026 ([Transportstyrelsen](https://www.transportstyrelsen.se/sv/om-oss/det-har-ar-transportstyrelsen/forskning-och-innovation/automatiserade-vagtransporter/teslas-forarassistanssystem-tad/)).
- **Ford BlueCruise (470 dager – hva som er dokumentert og hva som er ukjent):** TCMV stemte ja i mars 2024 (Comitology D095864/01), Ford kunngjorde EU-kommisjonens godkjenning 30./31. juli 2024, og Ford Motor Norge sendte pressemelding om norsk godkjenning 12. november 2025 ([Ford Norge](https://ford-no.mynewsdesk.com/pressreleases/ford-bluecruise-godkjent-for-bruk-paa-norske-motorveier-3415374)). Det er **470 dager** mellom Fords EU-kunngjøring og norsk pressemelding, men primærkildene opplyser ikke når Ford søkte i Norge eller hvor mye som skyldtes norsk saksbehandling kontra Fords egen utrulling og kartlegging. I pressemeldingen heter det at SVV og Samferdselsdepartementet «har konkludert at EUs godkjenning av BlueCruise også er gjeldende i Norge»; vi har ikke funnet noe eget EØS-komitévedtak for BlueCruise. SVV opplyser også ([vegvesen.no](https://www.vegvesen.no/fag/trafikk/its-portalen/its-i-statens-vegvesen/metr/forerstottesystemer/)) at både Ford BlueCruise og BMW Highway Assistant nå oppfyller siste versjon av FN-regulativ 171 (DCAS).

## Slik virker modellen (v2)

Modellen er helt deterministisk (eksakt diskret dag-for-dag-konvolusjon, ingen tilfeldig Monte Carlo-støy) med to spor som tillater **overlapp** og **annen rekkefølge**:

1. **Nasjonalt spor før EU-publisering** (basisandel **8 %**, skjønn; justert til **12 %** med aktivt Sverige-signal): Norge aksepterer Nederlands foreløpige godkjenning før EU-dokumentene publiseres.
2. **Hovedspor etter EU-publisering** (basisandel **92 %**; **88 %** i dag):
   - **Rask norsk avklaring** (basis **58 %** av hovedsporet, skjønn; **55 %** etter aktive signaler): SVV og departementet legger til grunn at EU-godkjenningen gjelder via bilforskriften § 3-1 uten egen EØS-komitébehandling (median **24 dager**, `min_dager = 0`, skjønn).
   - **Treg norsk avklaring** (**45 %** av hovedsporet i dag): EØS-innlemmelse, forskriftsendring eller vilkårsstrid (median **165 dager**, `min_dager = 20`, skjønn).
3. **SVV grønt lys** (`svv_gront_lys`): basismedian **14 dager** (`min_dager = 0`, så den kan skje samme dag som rettslig avklaring; skjønn).
4. **Tesla-utrulling** (`tesla_utrulling`): median **2,0 dager** (`min_dager = 0`), kalibrert mot observert EU-median på 2 dager i `data/nedtelling.json`.

Taket er **99 %** til redaksjonen registrerer `fullfort_dato` på `tesla_utrulling`. Fordi stegene kan overlappe eller skje i ulik rekkefølge, viser Norge-kortet marginalsjansen per steg uten en falsk multiplikasjonslinje.

## Faste signaler og anti-dobbelttelling

`data/norge-modell.json` har en fast katalog under `signaler` for dokumenterte delfremskritt eller tilbakeslag:

| Signal-ID | Retning | Erstattes av steg | Gruppe | Aktiv per 30.12.2026 |
|---|---|---|---|---|
| `sverige_godkjent_forelopig` | fremdrift | `rettslig_grunnlag` | – | Ja (2026-12-28) |
| `svv_samlet_godkjenning_mulig` | fremdrift | `svv_gront_lys` | – | Ja (2026-12-21) |
| `svv_forbehold_by_og_fart` | tilbakeslag | `svv_gront_lys` | – | Ja (2026-12-16) |
| `tesla_dokumentasjon_levert` | fremdrift | `svv_gront_lys` | – | Nei |
| `eos_avklaring_raskt_spor` | fremdrift | `rettslig_grunnlag` | `eos_spor` | Nei |
| `eos_krever_innlemmelse` | tilbakeslag | `rettslig_grunnlag` | `eos_spor` | Nei |
| `norge_nasjonal_dialog_for_eu` | fremdrift | `rettslig_grunnlag` | – | Nei |
| `eu_utsettelse` | tilbakeslag | `eu_publisert` | – | Nei |

**Anti-dobbelttelling:**
- Så snart steget i `erstattes_av_steg` får en `fullfort_dato`, ignorerer modellen automatisk alle signaler som peker mot det steget.
- Signaler i samme `gruppe` (f.eks. `eos_spor`) kan ikke være aktive samtidig (`valider_modell` avviser det).
- Bare signaler med konkret `dato` og primærkilde (`https://...`) skal aktiveres.

## Redaksjonell bruk (og daglig nyhetsrutine)

Når en ny primærkilde dokumenterer et fullført steg eller et av signalene over:

1. Rediger `data/norge-modell.json`:
   - **Fullført steg:** sett `fullfort_dato` (`YYYY-MM-DD`) og `fullfort_kilde` (`https://...`). Det er tillatt å fullføre `rettslig_grunnlag` eller `svv_gront_lys` før `eu_publisert`.
   - **Signal:** sett `aktiv: true`, `dato: "YYYY-MM-DD"` og `kilde: "https://..."` (og sett eventuelt motstridende signal i samme `gruppe` til `aktiv: false`).
2. Kjør beregning, SEO-bygg, tester og validatorer:

```bash
python3 scripts/modell_norge.py
python3 scripts/build_seo.py
python3 -m unittest scripts/test_modell_norge.py -v
python3 scripts/modell_norge.py --check
python3 scripts/validate_engelsk.py
python3 scripts/validate_nedtelling.py
python3 scripts/modell_nedtelling.py --check
```

## Daglig workflow

`.github/workflows/norge-modell.yml` kjører daglig kl. 00:10 CET (`10 23 * * *` UTC, kl. 01:10 CEST sommertid) pluss `workflow_dispatch`, og committer `data/status.json`, `data/en/status.json`, `data/nedtelling.json`, `data/en/nedtelling.json`, HTML-sider og SEO-filer med rebase-håndtering og Pages-trigger.
