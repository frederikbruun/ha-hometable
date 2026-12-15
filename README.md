# Hometable for Home Assistant

**Your home's timetable.** Hometable adds a sidebar panel that shows every timed automation and schedule helper on one 24-hour timeline and in a week view, so you can see at a glance what your home does and when. Its colors and layout are inspired by Homey's *Schedules*. You can also create and edit schedules right in the panel.

*Dansk version længere nede.*

![Day view](docs/day.png)

## What it does

- **Day view.** Shows one row per automation or schedule helper, grouped by area. Each row has a round icon in the device type's color: lights are amber, climate orange, covers green, plugs magenta and moods purple. The row's thin grey track shows the events in color, and a grey marker shows the current time. Sunrise and sunset come from your location.
- **Week view.** The whole week as a calendar, so the routine stands out.
- **Understands** fixed times, sunrise and sunset with offsets, times from `input_datetime` and timestamp sensors, `time_pattern`, weekdays (on the trigger or as a condition), time windows and schedule helpers (`schedule.*`).
- **Plain-language details.** Each automation's detail view shows the event, the default state between events, the conditions, the last run and an on/off switch. It also links to Home Assistant's own editor.
- **Reacts to events.** Automations without a fixed time are listed separately.
- **Homey-style schedule editor.** You pick days, a start and an optional end (clock time or sun ± minutes), and one or more devices. Each device gets one action for the event and one for the default state: brightness, color, cover position, temperature, scenes or scripts. Conditions such as "only if someone is home" are optional. You can also tap the timeline to start a schedule at that time.
- **Danish and English**, following Home Assistant's language. Light and dark theme. Works on phones.

### How schedules are stored

A schedule you create in Hometable is saved as an **ordinary automation** in `automations.yaml` (id `hometable_…`), through Home Assistant's own config API. It keeps working if you uninstall Hometable, and you can always open it in Home Assistant's editor. Hometable keeps no database of its own.

The Hometable editor only edits schedules it created itself, and only while they keep the shape it wrote. If you change one by hand in Home Assistant's editor, Hometable sends you to Home Assistant's editor instead, so your changes are never overwritten.

| Phone | Details | Editor |
|---|---|---|
| ![Phone](docs/day-mobile.png) | ![Details](docs/detail-mobile.png) | ![Editor](docs/editor-mobile.png) |

## Installation

**HACS (custom repository)**

1. Open HACS, then ⋮ → *Custom repositories*. Add `https://github.com/frederikbruun/ha-hometable` with type *Integration*.
2. Search for **Hometable**, download it and restart Home Assistant.
3. Go to *Settings → Devices & services → Add integration → Hometable*.

**Manual:** copy `custom_components/hometable` into `config/custom_components/`, restart and add the integration.

Hometable requires an admin user, because it reads and writes automations. It needs Home Assistant 2024.10 or newer.

## Development

```bash
python -m venv venv && . venv/bin/activate
pip install -r requirements_test.txt
pytest
```

The frontend is Lit with no build step: the files in `custom_components/hometable/frontend/` are served as they are. `lit.js` is a vendored bundle (see `THIRD_PARTY_NOTICES.md`).

Hometable is not affiliated with Homey or Athom.

---

## Dansk

**Dit hjems køreplan.** Hometable tilføjer et panel i sidemenuen, der viser alle tidsstyrede automationer og planlægger-hjælpere på én 24-timers tidslinje og i en ugeoversigt. Farverne og opbygningen er inspireret af Homeys *Schedules*.

- **Dagvisning:** én række pr. automation med et rundt ikon i enhedstypens farve og en tynd grå tidsbane. Hændelser står i farve, og en grå markør viser, hvad klokken er.
- **Ugevisning:** hele ugen som en kalender.
- **Forstår** tid, sol med forskydning, `input_datetime`, `time_pattern`, ugedage, tidsvinduer og planlægger-hjælpere.
- **Detaljer i klart sprog:** Hændelse og Standard, betingelser, sidst kørt og til/fra-knap.
- **Editor i Homey-stil:** vælg dage, start og slut (klokkeslæt eller sol ± minutter) og enheder. Hver enhed får en handling ved hændelsen og en ved standardtilstanden.
- Dansk og engelsk efter sproget i Home Assistant. Lyst og mørkt tema, og det virker på mobil.

En tidsplan, du laver i Hometable, gemmes som en **helt almindelig automation** (id `hometable_…`). Den virker derfor også uden integrationen. Hometable retter aldrig i automationer, du selv har skrevet. De åbnes i Home Assistants editor i stedet.

### Installation

1. I HACS vælger du ⋮ → *Custom repositories*. Tilføj `https://github.com/frederikbruun/ha-hometable` med typen *Integration*.
2. Søg efter **Hometable**, download den og genstart Home Assistant.
3. Gå til *Indstillinger → Enheder & tjenester → Tilføj integration → Hometable*.

Hometable kræver en administrator og Home Assistant 2024.10 eller nyere.
