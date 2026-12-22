# Hometable (tidligere Tidsplan) – Homey-style schedule view for Home Assistant

> Omdøbt til **Hometable** den 15. dec. 2026, så projektet kan bruges internationalt. Domænet er `hometable`, repoet hedder `ha-hometable`, og nye tidsplaner får id-præfikset `hometable_`.

## Mål

En custom integration til Home Assistant, der tilføjer et **Tidsplan**-panel i sidemenuen. Panelet viser alle tidsstyrede automationer og schedule-hjælpere på en 24-timers tidslinje (dag) og en ugeoversigt, ligesom Homey Schedules. Så kan man på ét blik se, hvad huset gør hvornår.

**Færdig for v1:** Den kan installeres via HACS som custom repository. Panelet viser Freds egne automationer korrekt, også solopgang/solnedgang med offset og ugedage. Man kan slå en automation til og fra, hoppe direkte til editoren og **oprette og redigere tidsplaner i Homey-stil** direkte fra tidslinjen.

## Validering (kort)

Det her er ikke en SaaS. HACS-integrationer er gratis, så der er ingen betalende bruger. Første bruger er Fred selv, og gevinsten er dit eget overblik plus synlighed: et HACS-projekt og en video på BruunIT-kanalen.

Det, der minder mest om idéen, er **Automations Overview Card** (aug. 2026). Det viser i går/i dag/i morgen, forudsiger tid-, sol- og mønster-triggere og viser tidligere kørsler fra traces. Det har ikke ugevisning, schedule-hjælpere eller til/fra. Tidsplan skiller sig ud med Homeys **ugerutine**, så schedule-hjælpere står som blokke ved siden af automationerne, og man kan slå til/fra direkte.

Det mindste, der kan vises frem: et skærmbillede af din egen uge i panelet, lagt i HA Community-forummet. Alt, der ikke skal bruges til det, er skåret fra v1 (se "Ude").

## MVP-omfang

### Inde (v1)
- Sidepanel `/tidsplan` (kun admin, fordi det læser automation-config)
- **Dagvisning:** 24 t-akse (00–06–12–18–24) og én række pr. automation/schedule, med markører på tidspunkter, en "nu"-linje og ugedagschips Man–Søn
- **Ugevisning:** 7 kolonner og alle hændelser pr. dag (kompakt)
- **Detaljeark:** tryk på en række/markør og se triggere i klar tekst ("Kl. 06:30 på hverdage", "10 min før solnedgang (15:42)"), betingelser, handlinger (kort), sidst kørt, til/fra-knap og "Åbn i editor"
- **Reagerer på hændelser:** en sammenklappet liste over automationer uden tidstrigger (state, event, zone osv.)
- Filtre: søg, område, vis deaktiverede
- Gruppering: efter område (standard) eller ingen
- Følger HA-tema (lys/mørk) via HA's CSS-variabler; mobilvenlig fra 360 px
- UI-tekst på dansk og engelsk efter `hass.language`
- **Tidsplan-editor** (Homey-stil): opret med "+" eller ved at trykke på tidslinjen, og rediger eller slet egne tidsplaner (se nedenfor)

### Ude (v2+)
- Træk-og-slip af blokke på tidslinjen
- Redigering af HA's egne schedule-hjælpere og af håndskrevne automationer i Tidsplan-editoren (de åbnes i HA's editor)
- Dashboard-kort (Lovelace-card)
- Kalender-triggere
- Understøttelse af nielsfaber Scheduler-component (`switch.schedule_*`)
- Historik fra traces (hvad *faktisk* kørte)

## Hvad tolkes, og hvordan

| Kilde | Vises som |
|---|---|
| `time`-trigger, fast tid / liste af tider / `weekday` | Prik på tidspunktet |
| `time`-trigger med `input_datetime` eller timestamp-`sensor` (+ offset) | Prik på aktuel værdi, mærket "dynamisk" |
| `sun`-trigger (sunrise/sunset + offset) | Prik med sol-ikon, beregnet pr. dag via HA's astral-helper og HA's lokation |
| `time_pattern` | Gentagne prikker, eller stribet bånd ved mere end 48/døgn ("hvert 5. min") |
| `schedule`-hjælper (`schedule.*`) | Blokke fra–til pr. ugedag via den offentlige `Schedule.get_schedule()` |
| `time`-betingelse (`weekday`, `after`, `before`) | Afgrænser dage og tidsvindue |
| `sun`-betingelse, andre betingelser | "Betinget"-mærke og tekst i detaljearket |
| `template`-trigger og alt uden fast tid | Listen "Reagerer på hændelser" ("kan ikke forudsiges") |

Både gammel (`trigger`/`platform`) og ny (`triggers`/`trigger`) syntaks håndteres. Blueprint-automationer læses fra den substituerede `raw_config`.

## Tidsplan-editor

En tidsplan i Tidsplan gemmes som en **almindelig HA-automation** (id `tidsplan_<hex>`). Det betyder, at den virker, selv hvis integrationen afinstalleres, at den kan ses i HA's egen editor, og at der ikke er nogen separat database, der kan løbe ud af sync.

Editoren har disse felter:
- **Navn** og **Aktiv**
- **Gentag:** chips for Man–Søn og forudindstillingerne Hverdage, Weekend og Hele ugen
- **Start:** et klokkeslæt, eller solopgang/solnedgang med en forskydning i minutter (±)
- **Slut (valgfri):** samme valg. Uden slut er det en enkelt hændelse. En slut-tid før starten betyder, at tidsplanen løber over midnat
- **Enheder:** pr. enhed er der en handling "Ved start" og en "Ved slut" (standardtilstand). Lys kan tændes/slukkes med lysstyrke og farve. Kontakt, ventilator og input_boolean kan tændes/slukkes. Gardiner kan åbnes/lukkes eller sættes til en position. Termostater kan få en temperatur. Scener og scripts kan aktiveres. Slut-handlingen forudfyldes efter typen: lys/kontakter slukkes, og gardiner åbnes
- **Betingelser (valgfri):** kun hvis nogen er hjemme, kun hvis ingen er hjemme, kun hvis en entitet har en bestemt tilstand, og kun hvis en sensor er under/over en værdi

Den genererede automation har en fast form: én trigger for start og én for slut (trigger-id `tidsplan_start`/`tidsplan_end`), et `choose` med ugedage og betingelser i hver gren, og `mode: restart`. Backend kan **oversætte begge veje** mellem model og automation, og det testes med roundtrip-tests. Hvis nogen har ændret automationen i HA's editor, så den ikke længere har den faste form, åbnes den i HA's editor i stedet, så intet bliver overskrevet.

Gem og slet sker via HA's officielle config-API (`config/automation/config/<id>`), ligesom i HA's egen editor. Det kræver admin og den almindelige `automations.yaml`, som er standard.

## Datamodel (ingen database)

Integrationen gemmer intet. Den læser live fra `hass.data[automation]` (offentlig `raw_config`) og schedule-komponenten.

Svar fra websocket `tidsplan/overview`:

```
{
  generated_at, timezone,
  sun: { "2026-12-15": { sunrise, sunset } , ... },
  items: [{
    id, entity_id, name, kind: "automation" | "schedule",
    enabled, area_id, area_name, icon, edit_url, source: "ui" | "yaml",
    last_triggered,
    rules: [{ type: "time"|"sun"|"pattern"|"block", label, days: [0..6], dynamic }],
    occurrences: [{ date, start, end|null, type, label }],
    conditions: [label], actions: [label],
    conditional: bool,
    managed: bool,            // oprettet af Tidsplan
    model: {...} | null       // editor-model, hvis managed og i fast form
  }],
  event_driven: [{ id, entity_id, name, enabled, area_name, triggers: [label] }]
}
```

## Routes / sider
- Sidepanel: `/tidsplan` (web component `tidsplan-panel`)
- Statisk JS: `/tidsplan_static/…`
- Websocket: `tidsplan/overview` `{ start: "YYYY-MM-DD", days: 1..14 }`
- Websocket: `tidsplan/build` `{ model }` returnerer `{ id, config }` (valideret automation-config)
- REST (HA's egen): `POST/DELETE /api/config/automation/config/<id>` til gem og slet
- Til/fra bruger HA's egne `automation.turn_on/turn_off`; "Åbn i editor" går til `/config/automation/edit/<id>`

## Stack
- **Backend: Python, HA custom integration.** Det er den eneste måde at få adgang til automation-config og registrere et panel på.
- **Frontend: Lit web component, vendoret som én fil, uden build-step.** HA bruger selv Lit, og så er der ingen npm-pipeline at vedligeholde.
- **Distribution: GitHub-repo som HACS custom repository** med `hacs.json`, og senere en ansøgning til HACS default.
- **Tests: pytest + `pytest-homeassistant-custom-component`** til parser/udregning/websocket, og **Playwright** til skærmbilleder af en preview-side med mock-data.
- **CI: GitHub Actions med hassfest og HACS-validering.**
- Ingen database, hosting, e-mail, analytics eller AI-udbyder. Ingen cookies, så der skal heller ikke være et cookiebanner.

## Eksterne services og hemmeligheder
Ingen.

## Risici og åbne spørgsmål
- **Uforudsigelige triggere** (template, komplekse betingelser) placeres i hændelseslisten frem for at blive gættet
- **YAML-automationer uden `id`** kan ikke åbnes i editoren. De får et "YAML"-mærke
- **Ændringer i HA's interne API'er:** kun offentlige attributter bruges (`raw_config`, `get_schedule`), og der testes mod nyeste HA-version
- **Tidszoner og sommertid:** alt regnes i HA's tidszone, og der er tests for skiftedagene (28/3 og 31/10 2027)
- **`time_pattern` hvert sekund:** antallet af forekomster har et loft, og de vises som bånd
- **Skrivning af automationer** kræver `automations.yaml` (standard). Ellers vises en klar fejl
- **Tidsplaner over midnat med sol-tider** vurderes ud fra dagens soltider
- **Minimum HA-version:** 2024.10 (ny trigger-syntaks og `async_register_static_paths`)

## Opgaveliste
1. [x] Repo-skelet: `manifest.json`, `hacs.json`, config flow (én instans), et tomt panel i sidemenuen
2. [x] `parser.py`: normalisér triggere, betingelser og handlinger til regler (rene funktioner) og ~20 YAML-fixtures med unit tests
3. [x] `occurrences.py`: udfold reglerne for et datointerval, med sol, ugedage og sommertid, og unit tests
4. [x] Websocket `tidsplan/overview` og en integrationstest med rigtig automation + schedule i test-hass
5. [x] Panel: dagvisning (rækker, markører, nu-linje, dagchips, tema)
6. [x] Ugevisning
7. [x] Detaljeark: tekst for trigger/betingelse/handling, sidst kørt, til/fra, åbn i editor
8. [x] Hændelsesliste, søg, områdefilter, vis deaktiverede
8a. [x] `schedule_model.py`: validering af model → automation-config og tilbage (roundtrip-tests, overnat, sol-offset)
8b. [x] Websocket `tidsplan/build` og overview, der markerer managed og viser blokke start→slut
8c. [x] Editor-UI: gentag, start/slut, enhedsvælger, handlinger, betingelser, gem/slet og opret ved tryk på tidslinjen
9. [x] Dansk og engelsk tekst
10. [x] Playwright-skærmbilleder (mobil 390 px og desktop, lys og mørk). Ændret: det kører direkte mod en rigtig HA i stedet for en preview-side med mock-data
11. [x] End-to-end: start en rigtig HA i workspace med eksempel-automationer og tag skærmbillede af panelet
12. [x] README (da/en), CI-workflow, v0.1.0 som zip
13. [x] Code review (separat agent) og sikkerheds-audit

## Review og audit (14. dec. 2026)

En separat agent har reviewet koden uden at have set opbygningen. Alle fund blev genskabt og er rettet med regressionstests (79 tests i alt):

- **Håndrettelser gik tabt ved gem.** Nøgler som `variables` og `max_exceeded`, der var tilføjet i hånden, blev slettet. Nu tæller enhver ekstra nøgle som "ændret uden for Tidsplan", og automationen åbnes i HA's editor
- **Sol-tidsplaner over midnat.** Om en tidsplan løber over midnat, blev afgjort ud fra dagens soltider. Nu tjekkes hele året, og en tidsplan, hvor svaret skifter med årstiden, afvises med en forklaring
- **"Før" blev gemt som "efter"**, når minutterne stod på 0. Retningen gemmes nu for sig
- **"Tænd" på kontakter m.m.** fik en lysstyrke med og kunne derfor ikke gemmes. Rettet
- **Planlægger-hjælpere på HA før 2025.3** manglede, fordi `get_schedule()` ikke fandtes. Der er nu en fallback
- Flere tidsbetingelser kombineres nu som HA gør det, og `after == before` behandles også som i HA
- Forekomster lige efter midnat fra dagen før vises, `/0` i `time_pattern` får ikke længere panelet til at crashe, og regex afviser linjeskift til sidst
- Temperaturer i °F virker, og "nu" og "i dag" følger HA's tidszone
- Fejlbeskeder: sletning og til/fra har egne beskeder. Efter gem tjekkes det, at HA faktisk har indlæst automationen. Escape og klik udenfor lukker ikke editoren, hvis der er ændringer, der ikke er gemt
- Panelet gentegnes kun, når en af dets egne entiteter ændrer sig, og entitetslister caches

Audit:
- Begge websocket-kommandoer og panelet kræver admin, og det er testet
- Al input valideres med voluptuous
- Der bruges ingen `unsafeHTML`, og den statiske route serverer kun `frontend/`
- Der er ingen hemmeligheder, cookies eller persondata. `localStorage` gemmer kun visningsvalg
- Afhængigheder er pinnet, og Lit er vendoret med licens

Stadig åbent:
- Et fast tidspunkt, der ikke findes på dagen, hvor uret stilles frem (fx 02:30 den 28/3), vises stadig, selvom HA springer det over
- Valideringsfejl fra backend er på engelsk. Almindelige fejl fanges på dansk i editoren først
- hassfest og HACS-validering kører først, når repoet ligger på GitHub (workflow er med)

## v0.2.0: design i Homey-stil (15. dec. 2026)

Farver og UI er hentet fra Homeys Schedules-side:
- **Farver og flader:** lysegrå baggrund (#F4F4FA) og hvide kort med bløde skygger. Hændelser farves efter enhedstype: lys #F0A913, klima #F37E00, gardiner #75B300, ventilator, stikkontakt og stemning. Daghjælperen er blå (#007FF7), og til/fra-knapperne er grønne (#3FC400)
- **Tidslinjen:** tynde, afrundede grå baner med farvede hændelser og en grå nu-markør. Solopgang og solnedgang har orange og lilla ikoner
- **Detaljer:** opdelt i "Hændelse" og "Standard" med farvet sidebjælke og enhedschips, og "Kun hvis"-betingelser har farvede ikoner
- **Editor:** forbundne dagknapper, en radioliste til Klokkeslæt, Solopgang og Solnedgang, og pr. enhed vælgere for Hændelse og Standard med lysstyrke-slider og farvevælger
- Mørkt tema følger stadig Home Assistants farver

## v0.2.1: anden review-runde (15. dec. 2026)

Fem agenter har reviewet projektet og én har set på sikkerheden. Rettet med regressionstests (110 tests i alt), én commit pr. rettelse:

Fejl:
- **Rækkefølgen af enheder** gik tabt, når en enhed ikke gjorde noget ved start. Den genskabes nu ud fra begge faser
- **Betingelser inde i handlinger** (choose-grene med trigger-id) blev ignoreret på tidslinjen. Ugedage fra grenene bruges nu, og andre betingelser markeres
- **Sol-forskydninger over midnat** og start = slut afvises nu med en forklaring, og hele året tjekkes dag for dag
- **En tidsplan, der kører lige nu,** efterlod enheder tændt, når den blev ændret, slået fra eller slettet. Hometable spørger nu, om enhederne skal sættes til standard (ny kommando `hometable/apply_end`)
- **X og Annuller** smed ændringer væk uden at spørge. Nu spørger editoren "Kassér ændringer?"
- **Standardtilstanden ignorerede betingelserne**, mens teksten påstod det modsatte. Det er nu sagt ærligt, og en ny indstilling tjekker betingelserne ved slut også

Sikkerhed:
- NaN og uendelig afvises, og startdatoen skal ligge inden for 10 år fra i dag
- Oversigten er begrænset: dubletter fjernes, og der er loft over regler og forekomster pr. automation og i alt
- Et fingeraftryk af automationen forhindrer, at Hometable gemmer oven i eller sletter en tidsplan, der er ændret et andet sted. Link til HA's editor URL-kodes
- CI har et skrivebeskyttet token, actions er låst til commit-SHA, og Dependabot holder dem opdaterede
- Lits licenstekst ligger nu ved siden af `lit.js`

UI:
- Kontrast efter WCAG AA: dæmpet tekst, accentfarve og fejlfarve. Kategori-ikoner får hvide eller mørke symboler efter kontrast
- Roligere farver til medie, stemning og planlægger, og "Andet" er grå med et tandhjul. Automationens eget ikon bruges, hvis den har et
- Ugevisning på mobil er en liste pr. dag, og "I dag" er en ikonknap på mobil
- "Gruppér efter område" er skjult i ugevisning, og nye tidsplaner starter på alle dage
- Tekster: "Hvert 15. minut", "Under tidsplanen" i stedet for "Hændelse", "Deaktiveret", sol-betingelser i klart sprog
- Tilgængelighed: labels på menu, filtre og +-knap, rækker læser deres resumé op, og fokus flyttes ind i og tilbage fra ark

Stadig åbent (forslag fra reviewet): import fra Scheduler-component, kopiér tidsplan, ferie-/fraværstilstand.

---

# Plan: nye funktioner (v0.3–v0.5)

Skrevet 15. dec. 2026, før der bygges. Godkendt af Fred samme dag: pause gælder alle tidsstyrede automationer, Scheduler-component både vises og kan konverteres, og der bygges i tre udgivelser. Nummereringen nedenfor følger Freds ønskeliste.

## Mål

Hometable går fra at være en oversigt med en simpel editor til at være det sted, man styrer sine tidsplaner fra. Man kan trække en blok ud på tidslinjen, give en tidsplan flere trin og sætte alt på pause, mens man er på ferie. Et kort på dashboardet giver resten af husstanden samme overblik, også dem, der ikke er admin. Det er færdigt, når alle ni punkter er udgivet, og Hometable er sendt til HACS default.

## Validering

Den første bruger er Fred selv. Derefter kommer HACS-brugere, der i dag bruger Scheduler-card eller skriver YAML. For dem er det vigtigste at kunne trække blokke, at kunne lave flere trin og kortet, og importen fra Scheduler-component sænker skiftet. "Planlagt vs. faktisk" er rart at have, men vigtigst for fejlfinding, så den kommer sidst. Derfor deles arbejdet i tre udgivelser, så hver af dem kan bruges med det samme.

## Udgivelser og omfang

**v0.3.0: hurtige gevinster og HACS**
1. Brand-ikon (`brand/icon.png`, `dark_icon.png`, `logo.png` og @2x i integrationsmappen; HA 2026.3+ viser dem)
2. Duplikér tidsplan
3. Advarsel, når to tidsplaner styrer samme enhed på samme tid
4. Træk og slip for at oprette en blok på tidslinjen, så editoren åbner med start og slut udfyldt
5. Scheduler-component: vis dens tidsplaner på tidslinjen, og konvertér dem til Hometable-tidsplaner
6. Ansøgning til HACS default (efter udgivelsen, når HACS-tjekket kører uden `ignore`)

**v0.4.0: flere trin og pause**
7. Flere hændelser pr. tidsplan (fx tænd 07, dæmp 08, sluk 23)
8. Pause og ferie: pause i et antal dage eller i bestemte perioder

**v0.5.0: dashboard og historik**
9. Lovelace-kort, også for brugere, der ikke er admin
10. Planlagt vs. faktisk kørt

**Ude:** at trække eksisterende blokke for at flytte dem (det kan komme senere ovenpå træk-og-slip), kortredigering på kortet og eksport til Scheduler-component.

## Design pr. funktion

### Brand-ikon
- Et firkantet ikon i Homey-blå med en tidslinje og en blok, og det skal kunne ses i 32 px. Der laves en lys og en mørk version samt et logo med ordet "Hometable".
- Mappen `custom_components/hometable/brand/` med `icon.png` (256×256), `icon@2x.png` (512×512), `dark_icon.png`, `logo.png` og `logo@2x.png`, med gennemsigtig baggrund.
- `ignore: brands` fjernes fra CI, så HACS-tjekket kører fuldt.

### Duplikér
- "Duplikér" i detaljearket for Hometable-tidsplaner åbner editoren med en kopi ("… (kopi)", nyt id). Der gemmes først, når man trykker Gem.

### Advarsel om konflikter
- Backend finder for hver automation, hvilke entiteter den styrer. For Hometable-tidsplaner bruges modellen. For andre automationer bruges `entity_id`/`target` i handlingerne og i `choose`/`if`-grene (best effort).
- Konflikt betyder samme entitet og overlappende blokke på samme dag, eller to tidspunkter samme minut med forskellige handlinger.
- Det vises som et advarselsikon på rækken, en forklaring i detaljearket ("Stue om aftenen styrer også Stuelampe kl. 18–23") og en ikke-blokerende advarsel i editoren før gem. Den nye ws-kommando `hometable/conflicts` bruges af editoren.

### Træk og slip
- Med mus: tryk og træk vandret på tidslinjen eller en række. Med finger: hold nede i ca. 350 ms og træk, så almindelig scroll stadig virker.
- En skyggeblok med tidspunkter følger med og snapper til 5 minutter. Når man slipper, åbner editoren med start og slut.
- Trækker man på rækken for en Hometable-tidsplan, er de samme enheder udfyldt. Ellers vælger man enheder i editoren.
- I ugevisningen på desktop trækker man lodret i en dagkolonne. Escape annullerer.

### Scheduler-component
- Læses fra `switch.schedule_*`-entiteterne (ugedage, tidsrum, handlinger). Formatet tjekkes mod komponentens kildekode under bygning. Der skrives aldrig i dens lager.
- Tidsplanerne vises på tidslinjen som deres egen kilde (ikon og "Scheduler" som undertitel) og indgår i konflikttjekket.
- "Konvertér til Hometable" i detaljearket åbner editoren med en udfyldt tidsplan. Når man gemmer, oprettes Hometable-automationen, og man bliver spurgt, om den gamle skal slås fra (ikke slettes).
- Det, der ikke kan oversættes (fx flere tidsrum med forskellige handlinger eller `repeat_type: single`), forklares og springes over i stedet for at blive gættet.

### Flere hændelser pr. tidsplan
- Modellen får `steps: [{at: punkt, actions: {entity_id: handling}}]` mellem start og slut. Uden steps er modellen og den gemte automation præcis som i dag, så eksisterende tidsplaner roundtripper uændret.
- Automationen får en trigger og en `choose`-gren pr. trin (`hometable_step_1` …). Trin efter midnat får ugedagene forskudt som slut.
- Trin skal ligge i rækkefølge mellem start og slut. Ved soltider tjekkes rækkefølgen for hver dag i året, og der afvises med en forklaring, ligesom i dag.
- I editoren har hver enhed en linje pr. hændelse ("07:00 Tænd · 08:00 Dæmp 30 % · 23:00 Standard: sluk"). "Tilføj trin" indsætter en tid med "Gør intet" som standard. Tidslinjen viser blokken med trinmarkører.

### Pause og ferie
- Hometable gemmer pauser i sit eget lager (`.storage/hometable`): `{id, automation_ids | "all", start, end, reason}`.
- Ved start slår Hometable de berørte automationer fra og husker hvilke. Ved slut slås kun dem, Hometable selv slog fra, til igen. Det gælder også efter en genstart (afstemning ved opstart).
- Hvis en tidsplan kører, når pausen starter, tilbydes "sæt til standard nu" (genbruger `apply_end`).
- UI: "Sæt på pause" i detaljearket (antal dage eller fra–til) og en "Ferie"-dialog for flere eller alle tidsplaner i bestemte perioder. Pausede dage vises skraveret på tidslinjen.
- En `switch.hometable_ferie` kan bruges fra dashboards og automationer.

### Lovelace-kort
- `hometable-card` følger med integrationen og indlæses automatisk for alle brugere (`frontend.add_extra_js_url`). Der er ingen ekstra HACS-installation.
- Den nye ws-kommando `hometable/card` kræver kun login, ikke admin. Den returnerer navn, ikon, kategori, tider og "næste" for i dag og i morgen. Handlinger, betingelser og konfiguration returneres ikke.
- Kortet viser en dagslinje med nu-markør og "om lidt": de næste 3–5 hændelser med nedtælling. Det kan filtreres på områder eller tidsplaner og har en kortredigeringsdialog. Det følger temaet og findes på dansk og engelsk.
- Valgt af Fred: som standard ser ikke-admins kun navn og tidspunkter. En admin kan slå "vis også hvad der sker" til under Indstillinger i panelet (gemt i integrationens options). Backend følger indstillingen, så handlinger aldrig sendes til ikke-admins, når den er slået fra.

### Planlagt vs. faktisk
- "Faktisk" er hvornår automationen kørte, hentet fra recorderen (`last_triggered`-historik, 10 dage som standard). "Hvorfor" kommer fra HA's traces, som standard de seneste 5 pr. automation: om en betingelse stoppede den, eller om den fejlede.
- Tidslinjen for tidligere tidspunkter viser kørt (✓), ikke kørt (○) og stoppet af betingelse (–). Detaljearket viser en liste med link til tracen i HA.
- Hometable-tidsplaner gemmer flere traces (`trace: stored_traces: 20`). Det er en del af den genererede config og indgår i roundtrip.

## Datamodel (ændringer)
- `model.steps` (v0.4). Tomt eller fraværende betyder samme format som i dag.
- `.storage/hometable` (v0.4): `{"pauses": [...], "paused_by_us": [...]}`, versioneret med `Store`.
- Overview-item får `targets` (entiteter den styrer), `conflicts`, `source` ("automation" | "schedule" | "scheduler"), `paused` og senere `runs`.

## Routes / websocket
- Nye kommandoer:
  - `hometable/conflicts` (admin)
  - `hometable/scheduler/convert` (admin; bygger en model fra en Scheduler-tidsplan)
  - `hometable/pause/list|set|delete` (admin)
  - `hometable/card` (alle brugere, begrænset svar)
  - `hometable/runs` (admin)
- Statiske filer: `hometable-card.js` indlæses for alle via extra JS URL.

## Eksterne services
- Ingen nye. Ansøgningen til HACS default er en PR til `hacs/default` fra Freds konto (fork → gren → linje i `integration`, alfabetisk → udfyldt skabelon). HACS skriver selv, at gennemgangen tager måneder.

## Risici og åbne spørgsmål
- **Flere trin** er den største ændring af modellen. Roundtrip-testene udvides, før UI'et bygges.
- **Pause** slår rigtige automationer fra. Afstemningen ved opstart og "kun dem vi selv slog fra" skal testes grundigt, også genstart midt i en pause.
- **Scheduler-component** har intet officielt API til andre integrationer. Formatet kan ændre sig, så der læses forsigtigt, og fejl springes over.
- **Kortet for ikke-admins** viser navne og tidspunkter for automationer, som de alligevel kan se som entiteter, men ikke deres indhold.
- **Træk på touch** må ikke ødelægge scroll. Derfor bruges hold nede, og det testes på mobil.
- **HACS default** kan afvises eller tage lang tid. Det er uden for vores kontrol.

## Opgaveliste

v0.3.0
1. [x] Brand-ikon: design, PNG'er, brand-mappe, fjern `ignore: brands`
2. [x] Duplikér
3. [x] Entiteter pr. automation + konfliktberegning (backend, tests)
4. [x] Konflikt-UI: række, detalje, editor
5. [x] Træk og slip i dagvisning (mus + touch) og ugevisning (desktop)
6. [x] Scheduler-component: læsning, tidslinje, konvertering (tests med eksempeldata)
7. [x] E2E i rigtig HA, skærmbilleder, README, release 0.3.0
8. [ ] HACS default: tjek kravene, PR fra Freds konto

v0.4.0
9. [x] Model + roundtrip med `steps` (tests først)
10. [x] Editor og tidslinje for trin
11. [x] Pause-lager, planlægning, afstemning ved opstart, ferie-switch (tests)
12. [x] Pause-UI og skravering
13. [x] E2E, release 0.4.0

v0.5.0
14. [x] `hometable/card` + kortet + kortredigering
15. [x] Kørsler fra logbogen, visning og link til traces
16. [x] E2E, review med en separat agent, release 0.5.0

## v0.3.0: bygget (15. dec. 2026)

- Brand-ikonet er et hus med en tidslinje i Homey-blå (kilder i `docs/brand`). HACS-tjekket kører nu uden `ignore`.
- Konflikter: kun enheder fra domæner, der har en tilstand (lys, kontakter, klima osv.), og kun aktive automationer. Overlap tælles pr. dag over det viste vindue, og editoren tjekker den kommende uge.
- Træk og slip: snapper til 5 min, mindst 15 min. Touch starter efter et langt tryk på 350 ms. Testet med mus og touch (CDP) i en rigtig HA.
- Scheduler-component: læst fra `hass.data["scheduler"]["schedules"][*].schedule` (formatet tjekket mod kildekoden i v3.3.9). Det er testet i en rigtig HA med komponenten installeret. Konvertering dækker ét tidspunkt, ét tidsrum og en dag delt i to. Resten forklares, og tre eller flere tidsrum venter på "flere trin" i v0.4.

## v0.4.0: bygget (15. dec. 2026)

- **Trin:** model `steps: [{at, actions: {entity_id: handling}}]` med op til 6 trin. Der kræves slut, trinene skal ligge i rækkefølge mellem start og slut, og de har startens betingelser. Trin efter midnat forskydes en ugedag. Uden trin er det gemte format uændret, og roundtrip er stadig strengt. Editoren har kun klokkeslæt til trin (modellen kan også sol), og nye trin lægges midt mellem sidste hændelse og slut.
- **Scheduler-konvertering:** programmer med flere tidsrum døgnet rundt bliver nu til start, trin og slut. Det længste tidsrum bliver standard.
- **Pause:** `.storage/hometable` gemmer pauser og hvilke automationer Hometable selv slog fra. Afstemningen kører, når HA er startet, og ved hver grænse. Det, der blev slået til i hånden, respekteres. "Alle" følger tidsstyrede automationer, ikke dem der reagerer på hændelser, og ikke Scheduler-component (den har sin egen til/fra). Kontakten `switch.hometable_*` (Ferietilstand) er en pause uden slut.
- Testet i en rigtig HA: pause 3 dage fra detaljearket og genoptag, ferie over datoer med banner og skravering, og ferie-kontakten.

## v0.5.0: bygget (15. dec. 2026)

- **Kort:** `hometable-card` indlæses for alle via `frontend.add_extra_js_url`. `hometable/card` kræver kun login og sender navn, ikon, enhedstype og tider for i dag og i morgen. Handlinger sendes kun, når en admin har slået `card_details` til (integrationens options, sat fra Indstillinger i panelet). Konfiguration og betingelser sendes aldrig. Testet med en rigtig bruger, der ikke er admin.
- **Planlagt vs. kørt:** ændret i forhold til planen. Det bygger på logbogen (`logbook/get_events`, hændelsen `automation_triggered`), ikke på `last_triggered`-historik, fordi HA ikke gemmer `last_triggered` i recorderen. En kørsel tæller, hvis den ligger inden for ±3 min af det planlagte tidspunkt. For Hometable-tidsplaner betyder "kørt", at automationen blev udløst; ugedage og betingelser afgøres inde i den, så detaljearket linker til traces. `stored_traces` blev ikke ændret, så det gemte format er det samme.
- Panelet slår markeringer fra for automationer, der er slået fra eller sat på pause, og når logbogen ikke findes.
- **Review (separat agent, v0.3–v0.5):** ingen sikkerhedsfund. Ti fejl er rettet:
  1. tider omkring sommertid regnes nu i lokal vægtid;
  2. håndredigerede forskydninger bliver ikke længere læst som Hometable-tidsplaner;
  3. Scheduler-konvertering beholder ugedagene;
  4. fjernelse af integrationen midt i en pause slår automationerne til igen;
  5. afstemningen af pauser kører under en lås;
  6. en automation, der var slået fra før pausen, bliver ikke slået til, når pausen slutter;
  7. kortet viser natlige tidsplaner som kørende;
  8. `script.turn_off` læses ikke som et script;
  9. afstemningen venter på `async_at_started`;
  10. sol-trin tjekkes mod rigtige soltider, når tidsplanen gemmes.
- **Mindre review-fund, også rettet:** for mange pauser afvises (de smides ikke væk); utilgængelige automationer ved pausens slut håndteres; mål, der ikke er automationer, afvises; kortets dobbelte løkke er fjernet; skabeloner og lysstyrke 0 håndteres i konverteringen; ferie-banneret bruger HA's tidszone; editorens konflikttjek springer pauserede automationer over.
- **Åbent:** editorens konflikttjek ser ikke på trin; Scheduler `end_conditions` konverteres ikke; ferietilstand kan ikke fravælges for enkelte automationer.
- Testet mod HA 2026.2 og 2026.10 (Python 3.14).

## v0.5.1: farver og ikon (15. dec. 2026)

- **Én palette** (`COLORS` i `format.js`): kategorierne ligger jævnt fordelt rundt i farvehjulet med samme lysstyrke og mætning (valgt i OKLCH), så de står klart uden at skrige. Lys er solgul (#F8CC2F), knapper og valg er indigoblå (#4061DB). Ikoner i cirklerne er hvide med mindst 3:1, undtagen på gul, hvor de får en dyb gul nuance.
- **Løft:** badges, prikker og blokke har en blød skygge i deres egen farve i lys tilstand. I mørk tilstand er den slået fra.
- **Baggrund:** lys gråhvid (#F4F6F8) med neutrale grå spor.
- **Ikon:** det polerede hus (hus-omrids med to spor og nu-markør) på indigoblå. Sidemenuen bruger `mdi:home-clock-outline`. Alternativerne ligger i `docs/brand/alternatives`, og `docs/brand/render.py` laver PNG'erne.
- Prøvet og fravalgt undervejs: egen identitet med ny skrift ("køreplan"), afdæmpede støvede farver og døgnur-ikon.

## v0.6.0: klar til launch (22. dec. 2026)

Hele projektet er gennemgået og prøvet i rigtige udgaver af Home Assistant: 2024.10 (den ældste, vi lover), 2026.10 og 2026.12.3. Hver fejl er genskabt først og derefter rettet.

**Ville have ramt nye brugere:**
- **Sol-automationer manglede på tidslinjen.** Home Assistants editor laver nu `sun.sunset` med venner i stedet for den gamle `sun`-trigger. De endte under "Reagerer på hændelser". Nu forstås solopgang, solnedgang, daggry, skumring, solmiddag, solmidnat, den blå og den gyldne time (tiderne er sammenlignet med HA's egne triggere fire steder i verden).
- **"Konfigurationsfejl" på kortet.** Årsagen var ikke, at kortet var langsomt, men at det kom *for tidligt*: før HA 2026.11 blev det hentet samtidig med HA's egen app, som sætter sit eget register over elementer op undervejs. Kom kortet først, kendte dashboardet det ikke. `card-loader.js` venter nu på appen.
- **Panel og kort kunne gå i stykker efter en opdatering.** Kun den første fil havde version i adressen, så browseren blandede nye og gamle filer. Nu ligger filerne i en mappe, der er navngivet efter deres indhold.
- **Kortet manglede i listen lige efter installationen.** En side, der allerede er åben, henter først kortet, når den genindlæses. Nu tager panelet kortet med, så det er klar, når man har kigget i Hometable.
- **"Kørte ikke" ved tidsplaner, der lige var lavet.** En rød prik kræver nu, at logbogen går så langt tilbage, og at automationen fandtes med de samme tider (`runs.py`).
- **CI på main var rød** fra 21. dec., fordi en ny `habluetooth` slap ind. Testene bruger nu HA's egen testpakke (`pytest-homeassistant`) med HA's egne versioner. Den gamle pakke er ikke opdateret siden HA 2026.10.

**Pause og ferie:**
- En automation med `initial_state: true` kørte igen efter en genstart midt i ferien. Nu slås den fra igen.
- En tidsplan, der blev lavet midt i ferien, stod som "På pause", men kørte indtil næste genstart. Nu er den på pause med det samme som resten, og man kan genoptage den.
- Tænder man selv en automation under en pause, er den ude af pausen. Før stod der "På pause", mens den kørte.
- Slår man Hometable fra under en pause, tændes automationerne igen.
- Én enhed, der ikke svarer, stopper ikke længere resten i at blive sat til standard, og den blokerer ikke for at gemme.

**Overblik:**
- Handlinger på områder, enheder, etager og labels vises med navn og tæller med i konflikttjekket (`targets.py`). "Enhed"-handlinger læses også. Nye triggere og betingelser vises med HA's egne navne.
- Kortet reagerer med det samme, når en automation slås til eller fra, er klar igen lige efter en genstart, viser kun næste gang for det, der kører hver time, og respekterer brugerens rettigheder.
- Tider skrives som i resten af Home Assistant: 17:00 eller 5:00 PM efter brugerens profil. Engelsk er AM/PM som standard, så det ville have ramt de fleste uden for Europa.
- Tastatur og skærmlæser: det bag et åbent ark kan ikke nås, og pause og indstillinger får fokus som de andre.
- README: knapper til HACS og opsætning, logoet virker i HACS, og der står, hvordan man fjerner Hometable igen. Billederne er taget om på engelsk fra et demohjem, for på de gamle stod der "kørte ikke" ved det meste (fejlen ovenfor). Der er skabeloner til issues.
- Når man scroller, ligger tidslinjens markør ikke længere oven på timeskalaen, og klokkeslættet i editoren bliver ikke klippet af med AM/PM.

**Åbent:**
- Automationer, der starter på en planlægger-hjælper (`schedule.block_started`), står under "Reagerer på hændelser", selv om tiden er kendt.
- Fra før: editorens konflikttjek ser ikke på trin; Scheduler `end_conditions` konverteres ikke; ferietilstand kan ikke fravælges for enkelte automationer på forhånd; HACS default er ikke søgt endnu.
