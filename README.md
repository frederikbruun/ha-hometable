# Tidsplan for Home Assistant

Se hele husets dag på én tidslinje. Tidsplan tilføjer et panel i sidemenuen, der viser alle tidsstyrede automationer og planlægger-hjælpere på en 24-timers tidslinje og i en ugeoversigt. Inspirationen er Homeys *Schedules*. Du kan også oprette og redigere tidsplaner direkte i panelet.

*English below.*

![Dagvisning](docs/day.png)

## Det kan Tidsplan

- **Dagvisning:** én række pr. automation eller hjælper, inddelt efter område. Tidslinjen er skygget med nat og dag ud fra dagens rigtige solopgang og solnedgang, og en rød linje viser, hvad klokken er nu
- **Ugevisning:** hele ugen som en kalender, så du kan se rutinen
- **Forstår** tidspunkter, solopgang og solnedgang med forskydning, tid fra `input_datetime` og tidsstempel-sensorer, `time_pattern`, ugedage (både `weekday` på triggeren og som betingelse), tidsvinduer og planlægger-hjælpere (`schedule.*`)
- **Detaljer i klar tekst:** hvornår den kører, betingelser, hvad den gør og hvornår den sidst kørte, samt til/fra-knap og genvej til Home Assistants editor
- **Reagerer på hændelser:** automationer uden fast tid står i en liste for sig
- **Tidsplan-editor i Homey-stil:** vælg dage, start og slut (klokkeslæt eller sol ± minutter), enheder med en handling ved start og ved slut (lysstyrke, farve, gardinposition, temperatur, scener og scripts), og betingelser som "kun hvis nogen er hjemme". Du kan oprette en tidsplan ved at trykke på tidslinjen
- **Farver efter enhedstype** ligesom i Homey: lys er gul, klima orange, gardiner grønne, stikkontakter magenta og stemninger lilla. Tidsplanen vises som en tynd grå bane, hvor hændelserne står i farve, og en grå markør viser, hvad klokken er nu
- Dansk og engelsk efter sproget i Home Assistant, lyst og mørkt tema, og det virker på mobil

### Sådan gemmes tidsplaner

En tidsplan, du laver i Tidsplan, gemmes som en **helt almindelig automation** i `automations.yaml` (id `tidsplan_…`) via Home Assistants eget config-API. Den virker derfor også, hvis du afinstallerer Tidsplan, og du kan altid åbne den i Home Assistants editor. Tidsplan opretter ingen database.

Tidsplan-editoren redigerer kun tidsplaner, den selv har lavet, og kun så længe de har den faste form. Retter du en tidsplan i Home Assistants editor, så formen ændrer sig, sender Tidsplan dig til Home Assistants editor i stedet, så dine ændringer aldrig bliver overskrevet.

| Mobil | Editor |
|---|---|
| ![Mobil](docs/day-mobile.png) | ![Editor](docs/editor-mobile.png) |

## Installation

**HACS (custom repository)**

1. HACS → ⋮ → *Custom repositories* → tilføj `https://github.com/frederikbruun/ha-tidsplan`, kategori *Integration*
2. Installer **Tidsplan** og genstart Home Assistant
3. *Indstillinger → Enheder & tjenester → Tilføj integration → Tidsplan*

**Manuelt:** kopier `custom_components/tidsplan` til `config/custom_components/`, genstart og tilføj integrationen.

Panelet kræver administrator, fordi det læser og skriver automationer. Det kræver Home Assistant 2024.10 eller nyere.

## Udvikling

```bash
python -m venv venv && . venv/bin/activate
pip install -r requirements_test.txt
pytest
```

Frontenden er Lit uden build-step: filerne i `custom_components/tidsplan/frontend/` serveres direkte. `lit.js` er et vendoret bundle (se `THIRD_PARTY_NOTICES.md`).

---

## English

Tidsplan adds a sidebar panel that shows every timed automation and schedule helper on a 24-hour day timeline and a week calendar, inspired by Homey's *Schedules*. Night and day are shaded from the real sunrise and sunset for each day. It understands fixed times, sun events with offsets, `input_datetime` and timestamp sensors, `time_pattern`, weekdays, time windows and `schedule.*` helpers. Automations without a fixed time are listed separately.

The built-in editor creates Homey-style schedules: pick days, a start and an optional end (clock time or sun ± minutes), devices with an action at start and at end, and conditions such as "only if someone is home". Schedules are saved as ordinary automations through Home Assistant's own config API, so they keep working without Tidsplan and stay visible in the standard editor. Tidsplan only edits schedules it created, and only while they still have the shape it wrote. Anything changed by hand opens in Home Assistant's editor instead, so your edits are never overwritten.

Install via HACS as a custom repository (category Integration), restart, then add the **Tidsplan** integration. Admin only. Requires Home Assistant 2024.10 or newer. The UI follows Home Assistant's language (Danish or English) and theme.

![Dark theme, English](docs/dark-en.png)
