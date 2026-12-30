# Daglig modell for Norge-kortet

Denne dokumentasjonen beskriver hvordan Norge-kortet på forsiden (`/`, `/en/` og `/test/`) beregner sjansen for at vanlige norske Tesla-eiere kan bruke TAD (Tesla Assisted Driving / FSD Supervised) før utgangen av inneværende måned (norsk tid, `Europe/Oslo`).

## Slik virker modellen

Veien til kundegodkjenning i Norge er delt i fire steg som må skje i rekkefølge:

1. **EU-beslutning publisert** (`eu_publisert`): EU-beslutningen er formelt vedtatt og publisert i EUs tidende.
2. **Norsk rettslig grunnlag** (`rettslig_grunnlag`): Norge får på plass rettslig grunnlag, via EØS-avtalen eller et nasjonalt unntak.
3. **Grønt lys fra Statens vegvesen** (`svv_gront_lys`): Statens vegvesen gir grønt lys for norske biler.
4. **Utrulling fra Tesla** (`tesla_utrulling`): Tesla ruller ut oppdateringen til norske biler.

Hvert steg har en dokumentert tidsfordeling (lognormal eller tosporet blanding av lognormaler) i `data/norge-modell.json`, med kilder per steg.

For hver kalenderdag beregner `scripts/modell_norge.py` sannsynligheten helt deterministisk ved eksakt diskret dag-for-dag-konvolusjon (ingen tilfeldig Monte Carlo-støy):

- Steg som ikke er fullført ennå, betinges på at de ikke har skjedd før dagens dato.
- Uten ny fremdrift faller (eller holder seg flat) sjansen dag for dag innen samme måned.
- Når redaksjonen markerer et steg som fullført med dato og kilde, låses steget til den datoen, og sjansen for gjenstående steg stiger.
- Ved månedsskiftet nullstilles ikke stegene, men fristen flyttes til siste dag i den nye måneden.
- Modellen setter **aldri** utrulling eller godkjenning selv, og taket er **99 %** helt til redaksjonen registrerer `fullfort_dato` på `tesla_utrulling`.

### Forhåndsberegning og månedsskifte

`scripts/modell_norge.py` forhåndsberegner 60 dager fremover og lagrer dem i `norge_daglig.dager` i `data/status.json` (og engelsk tekst i `data/en/status.json`). Nettleseren (`forside.js` og `test/index.html`) slår opp dagens dato i `Europe/Oslo` og bytter automatisk ved midnatt. Dermed vises alltid riktig dato, måned, tall og begrunnelse – også mellom midnatt og neste GitHub-kjøring, og selv om en workflow-kjøring skulle bli forsinket.

## Redaksjonell bruk

All stegstatus, forutsetninger og kilder ligger i én datafil:

- **Datafil:** `data/norge-modell.json`
- **Kommando for å beregne på nytt:**

```bash
python3 scripts/modell_norge.py
python3 scripts/build_seo.py
```

### Eksempel: markere et steg som fullført

Når for eksempel EU-beslutningen er publisert i EUs tidende 14. januar 2027, åpner redaksjonen `data/norge-modell.json` og setter `fullfort_dato` og `fullfort_kilde` på steget `eu_publisert`:

```json
{
  "id": "eu_publisert",
  "navn_nb": "EU-beslutningen er formelt vedtatt og publisert i EUs tidende",
  "navn_en": "The EU decision is formally adopted and published in the Official Journal of the European Union",
  "fullfort_dato": "2027-01-14",
  "fullfort_kilde": "https://eur-lex.europa.eu/...",
  ...
}
```

Kjør deretter:

```bash
python3 scripts/modell_norge.py
python3 scripts/build_seo.py
python3 scripts/modell_norge.py --check
python3 scripts/validate_engelsk.py
python3 -m unittest scripts/test_modell_norge.py -v
```

`modell_norge.py` oppdaterer både `data/status.json`, `data/en/status.json` (inkl. `norsk_sha`) og statisk fallback i `index.html`, `en/index.html` og `test/index.html`.

## Daglig workflow

`.github/workflows/norge-modell.yml` kjører automatisk hver dag kl. 00:10 norsk vintertid (`10 23 * * *` UTC, tilsvarende kl. 01:10 sommertid), og kan også kjøres manuelt via `workflow_dispatch`. Workflowen kjører `modell_norge.py`, `build_seo.py`, tester og alle validatorer, committer endrede filer med rebase ved samtidige commits, og trigger GitHub Pages-bygging.

## Eksempeltall uten nye fakta (per 30.12.2026)

| Dato (Oslo) | Sjanse denne måneden | Stegprosenter (betinget) |
|---|---:|---|
| 30. desember 2026 | 0 % | 0 / 0 / 0 / 0 % |
| 1. januar 2027 | 10 % | 80 / 26 / 54 / 89 % |
| 15. januar 2027 | 5 % | 54 / 21 / 48 / 88 % |
| 31. januar 2027 | 0 % | 7 / 2 / 1 / 18 % |
| 1. februar 2027 | 13 % | 95 / 26 / 57 / 90 % |

Kumulativ sjanse fra 1. januar 2027 for utgangen av jan–mai 2027: **10 / 26 / 37 / 50 / 61 %**.
