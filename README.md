<!-- Full addresses, because HACS shows this file inside Home Assistant. -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/frederikbruun/ha-hometable/main/custom_components/hometable/brand/dark_logo@2x.png">
  <img alt="Hometable" src="https://raw.githubusercontent.com/frederikbruun/ha-hometable/main/custom_components/hometable/brand/logo@2x.png" height="72">
</picture>

# Hometable for Home Assistant

**Your home's timetable.** Hometable adds a sidebar panel that shows every timed automation and schedule helper on one 24-hour timeline and in a week view, so you can see at a glance what your home does and when. Its layout is inspired by Homey's *Schedules*. You can also create and edit schedules right in the panel. Everything runs in your own Home Assistant; Hometable never connects to the internet.

*Dansk version længere nede.*

![Day view](docs/day.png)

![Drag on the timeline to create a schedule](docs/drag.png)

## What it does

- **Day view.** Shows one row per automation or schedule helper, grouped by area. Each row has a round icon in the device type's color: lights are amber, climate orange, covers green, plugs magenta and moods purple. The row's thin grey track shows the events in color, and a grey marker shows the current time. Sunrise and sunset come from your location.
- **Week view.** The whole week as a calendar, so the routine stands out. On a phone it becomes a list per day.
- **Understands** fixed times, sunrise, sunset, dawn, dusk and golden hour with offsets, times from `input_datetime` and timestamp sensors, `time_pattern`, weekdays (on the trigger or as a condition), time windows and schedule helpers (`schedule.*`). It reads automations from Home Assistant's editor, YAML and blueprints, also when they act on a whole area, a device or a label.
- **Plain-language details.** Each automation's detail view shows what the devices do during the schedule, the default state they return to, the conditions, the last run and an on/off switch. It also links to Home Assistant's own editor.
- **Reacts to events.** Automations without a fixed time are listed separately.
- **Drag to create.** Press and drag on the timeline to draw a block; the editor opens with the times filled in. On a phone, hold your finger down for a moment first. Dragging on a schedule's row also fills in its devices.
- **Conflict warnings.** When two schedules set the same device at the same time, both rows get a warning, the details say which and when, and the editor warns before you save.
- **Duplicate** a schedule from its detail view.
- **Steps.** A schedule can change things along the way: on at 07:00, dim to 30% at 09:00, off at 23:00. Steps show as small marks on the timeline.
- **Pause and vacation.** Pause one automation for a few days, or every timed automation for a range of dates. Hometable switches them off and turns exactly those back on afterwards, also across restarts. Switch one on yourself, and it is out of the pause. A *Vacation mode* switch does the same until you turn it off, so you can use it on dashboards and in automations. Running schedules can be set to their default state first, so nothing stays on all vacation.
- **Scheduler-component.** Schedules from [nielsfaber's Scheduler](https://github.com/nielsfaber/scheduler-component) are shown on the timeline, and you can convert them to Hometable schedules, including programmes with several slots, which become steps. Hometable explains what it can't carry over, and offers to turn the old schedule off.
- **Homey-style schedule editor.** You pick days, a start and an optional end (clock time or sun ± minutes), and one or more devices. Each device gets one action for during the schedule and one for the default state: brightness, color, cover position, temperature, scenes or scripts. Conditions such as "only if someone is home" are optional. They decide whether the schedule starts, and you can choose to check them at the end too. You can also tap the timeline to start a schedule at that time.
- **Dashboard card.** Add *Hometable* from any dashboard (Edit dashboard → Add card → By card). It shows how far into the day you are, what is running, and what happens next with a countdown, for every user, admin or not. By default people who aren't admins see only names and times; under *Settings* in the panel an admin can let the card show what each event does.
- **Planned and ran.** For today and earlier days, every planned time on the timeline gets a dot from the logbook: green when the automation ran, hollow red when it didn't. There is no dot where the logbook can't tell, such as before the automation was made. The details list the day's times and link to the automation's traces.
- **Danish and English**, following Home Assistant's language, and a 24-hour or AM/PM clock as in your profile. Light and dark theme. Works on phones.

### How schedules are stored

A schedule you create in Hometable is saved as an **ordinary automation** in `automations.yaml` (id `hometable_…`), through Home Assistant's own config API. It keeps working if you uninstall Hometable, and you can always open it in Home Assistant's editor. The only thing Hometable stores itself is your pauses.

The Hometable editor only edits schedules it created itself, and only while they keep the shape it wrote. If you change one by hand in Home Assistant's editor, Hometable sends you to Home Assistant's editor instead, so your changes are never overwritten. The same goes for a schedule that was changed somewhere else after you opened it.

If you change, switch off or delete a schedule while it is running, its end would never fire, so Hometable offers to set the devices to their default state right away.

| Phone | Week on a phone | Details | Editor |
|---|---|---|---|
| ![Phone](docs/day-mobile.png) | ![Week on a phone](docs/week-mobile.png) | ![Details](docs/detail-mobile.png) | ![Editor](docs/editor-mobile.png) |

| Steps | Pause and vacation | Dashboard card | Planned and ran |
|---|---|---|---|
| ![A schedule with a step](docs/steps-mobile.png) | ![Pause and vacation](docs/pause-mobile.png) | ![The dashboard card](docs/card-mobile.png) | ![Planned and ran](docs/runs-mobile.png) |

## Installation

**HACS (custom repository)**

1. Add this repository to HACS and download **Hometable**:

   [![Open Hometable in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=frederikbruun&repository=ha-hometable&category=integration)

   Or by hand: HACS → ⋮ → *Custom repositories*, add `https://github.com/frederikbruun/ha-hometable` with type *Integration*, and search for **Hometable**.
2. Restart Home Assistant.
3. Set it up:

   [![Add the Hometable integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hometable)

   Or by hand: *Settings → Devices & services → Add integration → Hometable*.
4. Open **Hometable** in the sidebar. If you can't find the dashboard card afterwards, reload the page, or close and open the app.

**Manual:** copy `custom_components/hometable` into `config/custom_components/`, restart and add the integration.

The panel requires an admin user, because it reads and writes automations; the dashboard card works for everyone. Hometable needs Home Assistant 2024.10 or newer (2026.3 or newer to show its icon). *Planned and ran* needs the recorder and logbook, which are on by default.

### Removing it

Delete Hometable under *Settings → Devices & services* first, and then in HACS. Deleting the integration ends its pauses, so no automation is left switched off. The schedules you made stay as ordinary automations. Remove the card from your dashboards yourself.

## Something not right?

[Open an issue](https://github.com/frederikbruun/ha-hometable/issues/new/choose), in English or Danish. If one automation is shown wrong, include its YAML (⋮ → *Edit in YAML* in Home Assistant's editor).

## Development

```bash
python3.14 -m venv venv && . venv/bin/activate
pip install -r requirements_test.txt
# Then the versions Home Assistant itself ships with, or its test helpers may not work.
pip install -r requirements_test.txt -c "$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/homeassistant/package_constraints.txt"
pytest
```

The frontend is Lit with no build step: the files in `custom_components/hometable/frontend/` are served as they are, from a folder named after their contents. Restart Home Assistant after changing them, or turn off the browser's cache in its developer tools. `lit.js` is a vendored bundle (see `THIRD_PARTY_NOTICES.md`).

Hometable is not affiliated with Homey or Athom.

---

## Dansk

**Dit hjems køreplan.** Hometable tilføjer et panel i sidemenuen, der viser alle tidsstyrede automationer og planlægger-hjælpere på én 24-timers tidslinje og i en ugeoversigt. Opbygningen er inspireret af Homeys *Schedules*. Alt kører i din egen Home Assistant, og Hometable går aldrig på internettet.

- **Dagvisning:** én række pr. automation med et rundt ikon i enhedstypens farve og en tynd grå tidsbane. Hændelser står i farve, og en grå markør viser, hvad klokken er.
- **Ugevisning:** hele ugen som en kalender. På mobil bliver den til en liste pr. dag.
- **Træk for at oprette:** tryk og træk på tidslinjen, så åbner editoren med tiderne udfyldt. På mobil holder du fingeren nede et øjeblik først.
- **Advarsel om konflikter:** styrer to tidsplaner samme enhed på samme tid, får begge en advarsel, og editoren advarer, før du gemmer.
- **Duplikér** en tidsplan fra detaljevisningen.
- **Trin:** en tidsplan kan ændre noget undervejs, fx tænd kl. 7, dæmp til 30 % kl. 9 og sluk kl. 23.
- **Pause og ferie:** sæt én automation på pause i nogle dage, eller alle tidsstyrede automationer i en periode. Hometable slår dem fra og tænder præcis de samme igen bagefter, også efter en genstart. Tænder du selv en af dem, er den ude af pausen. Kontakten *Ferietilstand* gør det samme, indtil du slår den fra.
- **Scheduler-component:** tidsplaner fra nielsfabers Scheduler vises på tidslinjen og kan konverteres til Hometable. Det, der ikke kan overføres, bliver forklaret.
- **Forstår** tid, solopgang, solnedgang, daggry, skumring og den gyldne time med forskydning, `input_datetime`, `time_pattern`, ugedage, tidsvinduer og planlægger-hjælpere. Automationer må gerne være lavet i Home Assistants editor, i YAML eller fra en blueprint, og de må gerne styre et helt område, en enhed eller en label.
- **Detaljer i klart sprog:** hvad enhederne gør under tidsplanen, den standardtilstand de vender tilbage til, betingelser, sidst kørt og til/fra-knap.
- **Editor i Homey-stil:** vælg dage, start og slut (klokkeslæt eller sol ± minutter) og enheder. Hver enhed får en handling under tidsplanen og en til standardtilstanden. Betingelser afgør, om tidsplanen starter, og du kan vælge, at de også skal tjekkes ved slut.
- **Dashboard-kort:** tilføj *Hometable* fra et dashboard (Rediger dashboard → Tilføj kort → Efter kort). Det viser, hvor langt dagen er, hvad der kører, og hvad der sker om lidt, for alle brugere. Som standard ser brugere, der ikke er admin, kun navne og tidspunkter; under *Indstillinger* i panelet kan en admin vælge, at de også ser, hvad der sker.
- **Planlagt og kørt:** for i dag og tidligere dage viser tidslinjen ud fra logbogen, om hvert planlagt tidspunkt blev kørt, og detaljerne linker til automationens forløb. Kan logbogen ikke vide det, fx fordi automationen er nyere, er der ingen prik.
- Dansk og engelsk efter sproget i Home Assistant, og tider med 24 timer eller AM/PM som i din profil. Lyst og mørkt tema, og det virker på mobil.

En tidsplan, du laver i Hometable, gemmes som en **helt almindelig automation** (id `hometable_…`). Den virker derfor også uden integrationen. Hometable retter aldrig i automationer, du selv har skrevet. De åbnes i Home Assistants editor i stedet. Er en tidsplan blevet ændret et andet sted, efter du åbnede den, gemmer Hometable ikke ovenpå.

Ændrer, slukker eller sletter du en tidsplan, mens den kører, ville dens slut aldrig komme. Hometable tilbyder derfor at sætte enhederne til standardtilstanden med det samme.

### Installation

1. Åbn Hometable i HACS med den øverste blå knap under [Installation](#installation), og download den. Du kan også selv vælge ⋮ → *Custom repositories* i HACS, tilføje `https://github.com/frederikbruun/ha-hometable` med typen *Integration* og søge efter **Hometable**.
2. Genstart Home Assistant.
3. Tryk på den nederste blå knap, eller gå til *Indstillinger → Enheder & tjenester → Tilføj integration → Hometable*.
4. Åbn **Hometable** i sidemenuen. Kan du ikke finde dashboard-kortet bagefter, så genindlæs siden, eller luk og åbn appen.

Hometable kræver en administrator og Home Assistant 2024.10 eller nyere.

Vil du af med Hometable igen, så slet den først under *Indstillinger → Enheder & tjenester* og derefter i HACS. Så slutter dens pauser, og ingen automation bliver ved med at være slået fra. Dine tidsplaner bliver liggende som almindelige automationer.

Virker noget ikke, må du gerne [oprette et issue](https://github.com/frederikbruun/ha-hometable/issues/new/choose) på dansk.
