# Daglig modell for Norge-kortet og Norges nedtelling (v3)

Denne dokumentasjonen beskriver hvordan den daglige Norge-modellen i `scripts/modell_norge.py` og `data/norge-modell.json` beregner både:
- **Norge-kortet** på `/`, `/en/` og `/test/` (sjansen for at vanlige norske Tesla-eiere kan bruke TAD før utgangen av inneværende måned i `Europe/Oslo`), og
- **Norges rad i nedtellingen** (`data/nedtelling.json` og `data/en/nedtelling.json`, vist på `/nedtelling/`, `/en/countdown/` og i mobilfanen): **mediananslag** og **midtre 50 %-intervall (25.–75. persentil)**.

Andre land i nedtellingen (inkludert Island og Liechtenstein) håndteres fortsatt av `scripts/modell_nedtelling.py` og røres ikke av `modell_norge.py`.

## Rettslig og historisk grunnlag (primærkilder)

- **Bilforskriften (FOR-2022-06-28-1233), gjeldende tekst** ([Lovdata](https://lovdata.no/dokument/SF/forskrift/2022-06-28-1233)): § 1-3 gjelder forholdet til tidligere forskrifter. § 1-4 sier at forordning (EU) 2018/858 gjelder som norsk rett. § 3-1 sier at forordning (EU) 2018/858 gjelder som norsk forskrift for EU-typegodkjenning.
- **EØS-komiteens beslutning nr. 49/2022** av 18. mars 2022 ([EFTA EEA-Lex](https://www.efta.int/eea-lex/32018r0858), [EØS-notat](https://www.regjeringen.no/no/sub/eos-notatbasen/notatene/2016/feb/rammerforordning-kjoretoy/id2501297/)): forordning 2018/858 er innlemmet i EØS-avtalen. Tilpasningene nevner ikke artikkel 39. Kildene svarer ikke på om en senere gjennomføringsbeslutning etter artikkel 39 nr. 3 må innlemmes særskilt.
- **Artikkel 39** i forordning (EU) 2018/858: Kommisjonen gir tillatelse ved gjennomføringsrettsakt (nr. 3). Nr. 5 sier at godkjenningsmyndigheter i andre medlemsstater kan godta en foreløpig EU-typegodkjenning. Teksten sier medlemsstater. Det er ikke funnet en norsk eller EØS-rettslig kilde som sier at Norge kan godta Nederlands foreløpige godkjenning slik Sverige gjorde.
- **Kommisjonsbeslutningene for Ford og BMW:** Komitologiregisteret har utkastene D095864/01 (BlueCruise) og D095872/01 (Highway Assistant), begge gjennomføringsbeslutninger som gir Tyskland tillatelse etter artikkel 39. Det vedtatte nummeret og den vedtatte datoen er ikke funnet på EUR-Lex.
- **Ford BlueCruise:** Fords europeiske pressemelding er datert 31. juli 2024 ([Ford Europa](https://media.ford.com/content/fordmedia/feu/en/news/2024/07/31/ford-bluecruise-hands-free-driving-technology-approved-for-custo.html)). En dato 30. juli er ikke bekreftet. Ford Motor Norge meldte 12. november 2025 at Statens vegvesen og Samferdselsdepartementet hadde konkludert med at EUs godkjenning også gjaldt i Norge ([Ford Norge](https://ford-no.mynewsdesk.com/pressreleases/ford-bluecruise-godkjent-for-bruk-paa-norske-motorveier-3415374)). Det er 469 dager. Kildene sier ikke hvor mye som var norsk saksbehandling.
- **TAD og EØS-sporet:** Statens vegvesen sier at etaten vil avklare prosessen med Samferdselsdepartementet og Tesla når EU-dokumentene er klare ([vegvesen.no](https://www.vegvesen.no/fag/trafikk/its-portalen/its-i-statens-vegvesen/metr/forerstottesystemer/)). NTB gjenga 19. desember 2026 at Statens vegvesen hadde opplyst til Finansavisen at etaten gjør EØS-rettslige vurderinger ([NTB hos Dagen](https://idag.no/nyhetsstudio/vis/krf-politiker-ber-norge-folge-eu-og-godkjenne-teslas-selvkjoring/3f.3847)). ITavisen skrev 15. desember 2026 at beslutningen normalt må innlemmes i EØS-avtalen. Det er avisens formulering, ikke et vedtak.

## Slik virker modellen (v3)

Modellen er helt deterministisk (eksakt diskret dag-for-dag-konvolusjon, ingen tilfeldig Monte Carlo-støy) med to spor som tillater **overlapp** og **annen rekkefølge**:

1. **Nasjonalt spor før EU-publisering** (basisandel **12 %**, skjønn; justert til **16 %** med aktivt Sverige-signal): Norge aksepterer Nederlands foreløpige godkjenning før EU-dokumentene publiseres.
2. **Hovedspor etter EU-publisering** (basisandel **88 %**; **84 %** per 1.1.2027):
   - **Rask norsk avklaring** (basis **72 %** av hovedsporet, skjønn; **69 %** etter aktive signaler): SVV og departementet legger til grunn at EU-godkjenningen gjelder via bilforskriften § 3-1 uten egen EØS-komitébehandling (median **24 dager**, `min_dager = 0`, skjønn).
   - **Treg norsk avklaring** (**31 %** av hovedsporet per 1.1.2027): EØS-innlemmelse, forskriftsendring eller vilkårsstrid (median **165 dager**, `min_dager = 20`, skjønn).
3. **SVV grønt lys** (`svv_gront_lys`): basismedian **14 dager** (`min_dager = 0`, så den kan skje samme dag som rettslig avklaring; skjønn).
4. **Tesla-utrulling** (`tesla_utrulling`): median **2,0 dager** (`min_dager = 0`), kalibrert mot observert EU-median på 2 dager i `data/nedtelling.json`.

Taket er **99 %** til redaksjonen registrerer `fullfort_dato` på `tesla_utrulling`. Fordi stegene kan overlappe eller skje i ulik rekkefølge, viser Norge-kortet marginalsjansen per steg uten en falsk multiplikasjonslinje.

## Teksten for Norge

Norge-boksen viser «Vårt anslag: rundt …» (medianen), «Mest sannsynlig mellom … og …» (midtre 50 %-intervall, 25.–75. persentil) og nedtellingen én gang. Nedtellingen bruker hele kalenderdager i norsk tid (Europe/Oslo) på alle sidene. Den viser én dag i entall og har egne tekster for selve dagen og for en dato som er passert.

Brødteksten endres automatisk etter 15. januar 2027, når EU har publisert beslutningen, når et norsk steg er fullført og når Tesla har rullet ut TAD. Setningen om Sverige, Danmark og Finland tar bare med land som står som lansert i data/nedtelling.json. Hvis den daglige kjøringen er forsinket, bytter nettleseren selv ut setningen om midten av januar.

Tallene og datoene for Norge er vår egen vurdering, ikke tall eller vedtak fra Statens vegvesen eller Tesla. Datoene er usikre, og sikkerheten står fortsatt som «lav». Utrullingen kan komme både før og etter perioden som vises.

For Fords BlueCruise gikk det 469 dager fra Fords EU-kunngjøring 31. juli 2024 ([Ford Europa](https://media.ford.com/content/fordmedia/feu/en/news/2024/07/31/ford-bluecruise-hands-free-driving-technology-approved-for-custo.html)) til den norske pressemeldingen 12. november 2025 ([Ford Norge](https://ford-no.mynewsdesk.com/pressreleases/ford-bluecruise-godkjent-for-bruk-paa-norske-motorveier-3415374)). Vi vet ikke hvor mye av tiden som gikk til norsk saksbehandling, og hvor mye som gjaldt Fords egen utrulling. Statens vegvesen og Samferdselsdepartementet konkluderte til slutt med at EUs godkjenning gjaldt i Norge. Den eldre beregningen for Island og Liechtenstein bruker 470 dager fra 30. juli 2024.

## Redaksjonell endring 1.1.2027

Endringen 1.1.2027 er redaksjonens vurdering, ikke et resultat av nye kilder eller nye signaler.

| Parameter | Før | Etter |
|---|---|---|
| spor.nasjonalt_for_eu_basis_andel | 8 % | 12 % |
| spor.rask_avklaring_basis_andel | 58 % | 72 % |

Redaksjonen vurderer det som noe mer sannsynlig at Norge følger Sverige raskere, og at Norge etter EU-publiseringen legger til grunn at godkjenningen gjelder gjennom bilforskriften § 3-1. Det finnes fortsatt ingen kilde som sier at Norge kan godta Nederlands foreløpige godkjenning slik Sverige gjorde, og Statens vegvesen og departementet har forbehold. Det trege sporet er derfor beholdt. Tidsfordelingene, alle signaler og Teslas utrulling (2 dager, kalibrert mot andre land) er uendret. Per 1.1.2027 flyttet dette medianen fra 3. april 2027 til 16. mars 2027.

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

## Redaksjonelt mål: anslaget holdes før 31. mars 2027

Ole svarte «Hold anslaget» 1.1.2027. Det er en stående regel. Medianen for Norge («Vårt anslag») skal ligge før 31. mars 2027.

Den daglige beregningen tar først med fullførte steg og signaler med kilde, slik som før. Gir det en median 30. mars 2027 eller tidligere, endres ingenting. Gir det 31. mars eller senere, og dagen er 31. mars 2027 eller tidligere, justerer skriptet de redaksjonelle antakelsene og regner alt på nytt. Regelen er bare en øvre grense. Den flytter aldri datoen senere.

Justeringen starter alltid fra de dokumenterte basisverdiene, så den hoper seg ikke opp fra dag til dag. Først økes andelen for nasjonalt spor og andelen for raskt spor sammen, med minst mulig steg, mot 27. mars 2027. Holder ikke det, kortes varigheten for raskt spor og for Statens vegvesen sammen, ned til 3 dager. Nås ikke 27. mars, prøves 30. mars på samme måte. Grensene er nasjonalt spor høyst 50 %, raskt spor høyst 95 %, og begge varighetene minst 3 dager.

Holder ikke grensene, brukes det beste resultatet innenfor grensene. Da skrives en advarsel i data/norge-modell-varsel.json og i workflowens oppsummering. Uten nye fakta skjer dette trolig fra 7. mars 2027. Da er medianen 31. mars 2027 selv med full justering. Fra 1. april 2027 gjelder regelen ikke. Modellen regnes da fritt fra basisverdiene, og varslet slås av.

Forhåndsberegningen for 60 dager bruker justeringen som gjelder startdatoen, for alle dagene i serien. Sjansekortet henger da sammen med anslaget som ble skrevet samme dag. Norges median i nedtellingen er lagret. Uteblir workflowen noen dager, står den lagrede medianen. Den flyttes ikke frem av kalenderen alene. Så lenge grensene holder, viser nettleseren derfor ikke en median 31. mars eller senere før 31. mars.

Når en justering endrer antakelsene, logges dato, fra–til-verdier og median i redaksjonelt_mal.logg og i loggen under. Samme verdier logges ikke på nytt neste dag.

## Logg for automatisk justering

Den daglige beregningen logger her bare når de justerte antakelsene faktisk endrer seg. Grunnlaget er Oles regel 1.1.2027: «Hold anslaget».

<!-- norge-justering-logg -->
<!-- /norge-justering-logg -->
