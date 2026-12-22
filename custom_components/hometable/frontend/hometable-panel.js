// Hometable panel: a day and week timeline of automations and schedules.
import { LitElement, html, css, nothing } from "./lit.js";
import { getStrings } from "./i18n.js";
import { tokens, daylight, sheet } from "./styles.js";
import {
  addDays,
  categoryForDomain,
  categoryOf,
  clock,
  clockAt,
  clockOf,
  dayAndTime,
  entityName,
  formatAction,
  formatCondition,
  formatDays,
  formatEventTrigger,
  formatLastRun,
  formatRule,
  hhmmToMinutes,
  hourMark,
  isoDate,
  minutesToHHMM,
  mondayOf,
  nowInZone,
  usesAmPm,
  weekdayIndex,
  COLORS,
  SUN_COLORS,
  WEEKDAY_KEYS,
  catStyle,
  formatConflict,
  formatModelPoint,
} from "./format.js";
import "./editor.js";
import "./pause-sheet.js";
// Every page loads the card, except one that was open when Hometable was added. After
// a look at the panel, the card can then be put on a dashboard without a reload.
import "./hometable-card.js";

const HOUR_PX = 26; // week view
const DAY_MIN = 1440;
// Drag to create: snap to 5 minutes, at least 15 minutes long, and on touch a
// long press first so that an ordinary swipe still scrolls.
const SNAP_MIN = 5;
const MIN_DRAG_MIN = 15;
const LONG_PRESS_MS = 350;
const OFF_COLOR = "#BBBEC1";
// Below this width the week is shown as a day-by-day list instead of a grid.
const COMPACT_QUERY = "(max-width: 720px)";

function pct(min) {
  return `${(Math.max(0, Math.min(DAY_MIN, min)) / DAY_MIN) * 100}%`;
}

// Small colored icons for conditions, in the spirit of Homey's condition list.
function conditionLook(cond) {
  if (cond.type === "numeric_state" && cond.entity_ids?.[0] === "zone.home")
    return { color: COLORS.green, icon: cond.below === 1 ? "mdi:home-export-outline" : "mdi:home" };
  if (cond.type === "time") return { color: COLORS.accent, icon: "mdi:clock-outline" };
  if (cond.type === "numeric_state") return { color: COLORS.orange, icon: "mdi:thermometer" };
  if (cond.type === "state") return { color: COLORS.blue, icon: "mdi:toggle-switch-outline" };
  if (cond.type === "zone") return { color: COLORS.green, icon: "mdi:map-marker" };
  const domain = cond.type.split(".")[0];
  if (domain === "sun") return { color: SUN_COLORS.sunset, icon: "mdi:weather-sunset" };
  // Newer conditions are named after what they are about, such as "light.is_on".
  if (domain !== cond.type) return categoryForDomain(domain);
  return { color: COLORS.gray, icon: "mdi:code-braces" };
}

class HometablePanel extends LitElement {
  static properties = {
    hass: { attribute: false },
    narrow: { type: Boolean },
    route: { attribute: false },
    panel: { attribute: false },
    _data: { state: true },
    _error: { state: true },
    _loading: { state: true },
    _view: { state: true },
    _weekStart: { state: true },
    _selected: { state: true },
    _search: { state: true },
    _area: { state: true },
    _showDisabled: { state: true },
    _groupByArea: { state: true },
    _detailKey: { state: true },
    _editor: { state: true },
    _toast: { state: true },
    _now: { state: true },
    _filtersOpen: { state: true },
    _offerReset: { state: true },
    _compact: { state: true },
    _drag: { state: true },
    _convertProblems: { state: true },
    _offerDisable: { state: true },
    _pauseSheet: { state: true },
    _settings: { state: true },
    _runs: { state: true },
  };

  constructor() {
    super();
    const today = new Date(); // replaced with Home Assistant's time zone once hass arrives
    this._view = "day";
    this._selected = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    this._weekStart = mondayOf(today);
    this._search = "";
    this._area = "";
    this._showDisabled = true;
    this._groupByArea = true;
    this._now = today;
    this._loading = true;
    this._restorePrefs();
  }

  // ---------------------------------------------------------------- lifecycle

  connectedCallback() {
    super.connectedCallback();
    this._media = window.matchMedia(COMPACT_QUERY);
    this._onMedia = () => (this._compact = this._media.matches);
    this._onMedia();
    this._media.addEventListener("change", this._onMedia);
    this._tick = setInterval(() => {
      const before = this._now;
      this._now = this._zoneNow();
      if (before.getDate() !== this._now.getDate()) this._fetch();
    }, 60_000);
    this._refreshTimer = setInterval(() => this._fetch(true), 5 * 60_000);
    this._onVisible = () => document.visibilityState === "visible" && this._fetch(true);
    document.addEventListener("visibilitychange", this._onVisible);
    this._onKey = (ev) => {
      if (ev.key !== "Escape") return;
      if (this._settings) {
        this._settings = null;
      } else if (this._pauseSheet) {
        this._pauseSheet = null;
      } else if (this._editor) {
        const editor = this.renderRoot.querySelector("hometable-editor");
        if (editor) editor.requestClose({ escape: true });
        else this._editor = null;
      } else if (this._detailKey) this._closeDetail();
    };
    window.addEventListener("keydown", this._onKey);
    if (this.hass) this._subscribe();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._media?.removeEventListener("change", this._onMedia);
    clearInterval(this._tick);
    clearInterval(this._refreshTimer);
    document.removeEventListener("visibilitychange", this._onVisible);
    window.removeEventListener("keydown", this._onKey);
    this._unsub?.then((unsub) => unsub?.()).catch(() => {});
    this._unsub = undefined;
  }

  _zoneNow() {
    return nowInZone(this.hass?.config?.time_zone);
  }

  // Home Assistant sends a new hass object on every state change in the house.
  // Only re-render when something the panel shows has changed.
  shouldUpdate(changed) {
    if (changed.size !== 1 || !changed.has("hass")) return true;
    const old = changed.get("hass");
    if (!old || !this._data || this._restarted(old)) return true;
    if (old.locale !== this.hass.locale || old.themes !== this.hass.themes) return true;
    if (old.localize !== this.hass.localize) return true;
    return this._data.items.some((item) => old.states[item.entity_id] !== this.hass.states[item.entity_id]);
  }

  /** Home Assistant is back after a restart or a lost connection, or on its way down. */
  _restarted(old) {
    return old.connected !== this.hass.connected || old.config?.state !== this.hass.config?.state;
  }

  willUpdate(changed) {
    if (changed.has("hass") && this.hass) {
      this._L = { ...getStrings(this.hass.language || this.hass.locale?.language), ampm: usesAmPm(this.hass.locale) };
      this.toggleAttribute("dark", Boolean(this.hass.themes?.darkMode));
      if (!changed.get("hass")) {
        // First hass: line "today" up with Home Assistant's time zone.
        this._now = this._zoneNow();
        this._selected = new Date(this._now.getFullYear(), this._now.getMonth(), this._now.getDate());
        this._weekStart = mondayOf(this._now);
        this._subscribe();
        this._fetch();
        // Home Assistant's names for its newer triggers and conditions, for the details.
        for (const category of ["triggers", "conditions"]) {
          this.hass.loadBackendTranslation?.(category)?.catch(() => {});
        }
      } else if (this._restarted(changed.get("hass")) && this.hass.connected) this._fetch(true);
    }
    // Remember what had focus when a sheet opens, to give it back on close.
    if (this._sheet && !this._focusedSheet) this._returnFocus = this.shadowRoot?.activeElement || null;
  }

  updated(changed) {
    this._moveFocus();
    this._scrollWeek();
    if ((changed.has("_data") || changed.has("_selected")) && this._data) this._fetchRuns();
  }

  // ---------------------------------------------------- planned vs actual

  /**
   * The moment a wall-clock time happens on a date in Home Assistant's time
   * zone. Minutes are clock minutes, so on summer-time days 07:00 is still 07:00.
   */
  _zonedTime(dateIso, minute = 0) {
    const zone = this.hass.config.time_zone;
    const [y, m, d] = dateIso.split("-").map(Number);
    const wanted = Date.UTC(y, m - 1, d, Math.floor(minute / 60), minute % 60);
    let utc = wanted;
    for (let i = 0; i < 3; i++) {
      const parts = Object.fromEntries(
        new Intl.DateTimeFormat("en-US", {
          timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
          hour: "2-digit", minute: "2-digit", second: "2-digit",
        }).formatToParts(new Date(utc)).map((p) => [p.type, p.value])
      );
      const shown = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
      utc += wanted - shown;
    }
    return new Date(utc);
  }

  /**
   * When each automation actually ran on the shown day, from the logbook. Only
   * for today and earlier days, and only for the day view.
   */
  async _fetchRuns() {
    const dateIso = isoDate(this._selected);
    const todayIso = isoDate(this._now);
    if (dateIso > todayIso || this._runs?.date === dateIso && this._runs.fetched > Date.now() - 60000) return;
    const entityIds = (this._data.items || [])
      .filter((item) => item.kind === "automation" && item.occurrences.some((o) => o.date === dateIso))
      .map((item) => item.entity_id);
    if (!entityIds.length) return;
    const seq = (this._runsSeq = (this._runsSeq || 0) + 1);
    const start = this._zonedTime(dateIso, 0);
    const end = new Date(Math.min(this._zonedTime(dateIso, 24 * 60).getTime() + 3600000, Date.now()));
    try {
      const entries = await this.hass.callWS({
        type: "logbook/get_events",
        start_time: start.toISOString(),
        end_time: end.toISOString(),
        entity_ids: entityIds,
      });
      if (seq !== this._runsSeq) return; // another day was chosen meanwhile
      const byEntity = {};
      for (const entry of entries) {
        if (!entry.entity_id || !String(entry.message || "").startsWith("triggered")) continue;
        (byEntity[entry.entity_id] ||= []).push(entry.when * 1000);
      }
      this._runs = { date: dateIso, start: start.getTime(), byEntity, fetched: Date.now() };
    } catch (_err) {
      if (seq !== this._runsSeq) return;
      // Without the logbook (recorder off) the timeline simply shows no runs.
      this._runs = { date: dateIso, start: start.getTime(), byEntity: {}, fetched: Date.now(), unavailable: true };
    }
  }

  /** For a planned minute of an occurrence on the shown day: the run time, false if it did not run, or null (future/unknown). */
  _runAt(item, o, minute) {
    const runs = this._runs;
    if (!runs || runs.unavailable || runs.date !== isoDate(this._selected) || item.kind !== "automation") return null;
    // Switched off or paused: not running is expected, so nothing to report.
    if (!this._enabled(item) || item.paused_until) return null;
    const planned = this._zonedTime(runs.date, minute).getTime();
    if (planned > Date.now() - 60000) return null;
    const hits = runs.byEntity[item.entity_id] || [];
    const hit = hits.find((when) => Math.abs(when - planned) <= 3 * 60000);
    if (hit) return hit;
    // Before this the logbook has nothing, or the automation was new, different or off.
    if (!item.runs_from || planned < Date.parse(item.runs_from)) return null;
    // A time from a helper is its time now; it may have been another one back then.
    const helper = this.hass.states[item.rules[o.rule]?.start?.entity_id];
    return helper && planned < Date.parse(helper.last_changed) ? null : false;
  }

  /** The planned moments of the shown day with what happened, for the detail sheet. */
  _plannedMoments(item) {
    const dateIso = isoDate(this._selected);
    const moments = [];
    for (const o of item.occurrences) {
      if (o.date !== dateIso || o.kind === "band" || o.kind === "pattern") continue;
      const add = (minute, kind) => moments.push({ minute, kind, run: this._runAt(item, o, minute) });
      if (!o.continued) add(o.start_min, o.kind === "step" ? "step" : o.end_min != null ? "start" : "point");
      if (o.end_min != null && o.kind !== "step" && !o.continues) add(o.end_min, "end");
    }
    return moments.sort((a, b) => a.minute - b.minute);
  }

  /** The sheet on top, if one is open. What is behind it can't be reached meanwhile. */
  get _sheet() {
    if (this._settings) return "settings";
    if (this._pauseSheet) return "pause";
    if (this._editor) return "editor";
    return this._detailKey ? `detail ${this._detailKey}` : null;
  }

  async _moveFocus() {
    const sheet = this._sheet;
    if (sheet === this._focusedSheet) return;
    this._focusedSheet = sheet;
    if (!sheet) {
      const target = this._returnFocus;
      this._returnFocus = null;
      if (target?.isConnected) target.focus();
      return;
    }
    // The editor and the pause sheet are elements of their own.
    const tag = { editor: "hometable-editor", pause: "hometable-pause" }[sheet];
    const own = tag && this.renderRoot.querySelector(tag);
    await own?.updateComplete;
    if (own?.renderRoot.activeElement) return; // it has chosen a field itself
    (own || this).renderRoot.querySelector('[role="dialog"]')?.focus();
  }

  _scrollWeek() {
    if (this._view !== "week") {
      this._weekScrolled = false;
      return;
    }
    const scroller = this.renderRoot.querySelector(".week-scroll");
    if (scroller && !this._weekScrolled) {
      scroller.scrollTop = 6 * HOUR_PX;
      this._weekScrolled = true;
    }
  }

  _subscribe() {
    if (this._unsub || !this.hass?.connection) return;
    this._unsub = this.hass.connection
      .subscribeEvents(() => this._fetch(true), "automation_reloaded")
      .catch(() => undefined);
  }

  async _fetch(quiet = false) {
    if (!this.hass) return;
    if (!quiet) this._loading = true;
    const seq = (this._seq = (this._seq || 0) + 1);
    try {
      const data = await this.hass.callWS({
        type: "hometable/overview",
        start: isoDate(this._weekStart),
        days: 7,
      });
      if (seq !== this._seq) return;
      this._data = data;
      this._error = undefined;
    } catch (err) {
      if (seq !== this._seq) return;
      this._error = err?.message || String(err);
    } finally {
      if (seq === this._seq) this._loading = false;
    }
  }

  _restorePrefs() {
    try {
      const prefs = JSON.parse(localStorage.getItem("hometable-prefs") || "{}");
      if (prefs.view === "day" || prefs.view === "week") this._view = prefs.view;
      if (typeof prefs.showDisabled === "boolean") this._showDisabled = prefs.showDisabled;
      if (typeof prefs.groupByArea === "boolean") this._groupByArea = prefs.groupByArea;
    } catch (_err) {
      /* storage unavailable */
    }
  }

  _savePrefs() {
    try {
      localStorage.setItem(
        "hometable-prefs",
        JSON.stringify({ view: this._view, showDisabled: this._showDisabled, groupByArea: this._groupByArea })
      );
    } catch (_err) {
      /* storage unavailable */
    }
  }

  // ---------------------------------------------------------------- helpers

  get _t() {
    return this._L.t;
  }

  _enabled(item) {
    if (item.kind !== "automation") return true;
    return this.hass.states[item.entity_id]?.state === "on";
  }

  _color(item) {
    if (!this._enabled(item)) return OFF_COLOR;
    const cat = categoryOf(item);
    return (this.hasAttribute("dark") && cat.dark) || cat.color;
  }

  _visibleItems() {
    const items = this._data?.items || [];
    const query = this._search.trim().toLowerCase();
    return items.filter((item) => {
      if (!this._showDisabled && !this._enabled(item)) return false;
      if (this._area && (item.area_id || "__none") !== this._area) return false;
      if (query && !item.name.toLowerCase().includes(query) && !item.entity_id.includes(query)) return false;
      return true;
    });
  }

  _areas() {
    const map = new Map();
    for (const item of this._data?.items || []) {
      map.set(item.area_id || "__none", item.area_name || this._t.noArea);
    }
    return [...map.entries()].sort((a, b) =>
      a[0] === "__none" ? 1 : b[0] === "__none" ? -1 : a[1].localeCompare(b[1])
    );
  }

  _sun(dateIso) {
    const sun = this._data?.sun?.[dateIso] || {};
    const sr = hhmmToMinutes(sun.sunrise) ?? 360;
    const ss = hhmmToMinutes(sun.sunset) ?? 1080;
    return { sunrise: sun.sunrise, sunset: sun.sunset, sr, ss, style: `--sr:${pct(sr)};--ss:${pct(ss)}` };
  }

  _isToday(date) {
    return isoDate(date) === isoDate(this._now);
  }

  _nowMin() {
    return this._now.getHours() * 60 + this._now.getMinutes();
  }

  _setWeek(start) {
    this._weekStart = start;
    this._selected = addDays(start, weekdayIndex(this._selected));
    this._fetch();
  }

  _goToday() {
    const today = new Date(this._now.getFullYear(), this._now.getMonth(), this._now.getDate());
    const monday = mondayOf(today);
    this._selected = today;
    if (isoDate(monday) !== isoDate(this._weekStart)) {
      this._weekStart = monday;
      this._fetch();
    }
  }

  _navigate(path) {
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  _showToast(text) {
    this._toast = text;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (this._toast = undefined), 3500);
  }

  async _toggle(item) {
    const turningOff = this._enabled(item);
    try {
      await this.hass.callService("automation", turningOff ? "turn_off" : "turn_on", { entity_id: item.entity_id });
      // A schedule switched off mid-block never runs its end, so offer to do it now.
      this._offerReset = turningOff && item.model && item.active_now ? item.key : null;
    } catch (_err) {
      this._showToast(this._t.errToggle);
    }
  }

  async _applyEnd(item) {
    try {
      const { failed } = await this.hass.callWS({ type: "hometable/apply_end", automation_id: item.id });
      this._offerReset = null;
      this._showToast(
        failed.length ? this._t.resetFailed(failed.map((e) => entityName(this.hass, e)).join(", ")) : this._t.resetDone
      );
    } catch (err) {
      this._showToast(err?.message || String(err));
    }
  }

  // After a save, check that Home Assistant actually loaded the automation.
  async _confirmLoaded(id) {
    for (let attempt = 0; attempt < 4; attempt++) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      await this._fetch(true);
      if ((this._data?.items || []).some((item) => item.id === id)) return;
    }
    this._showToast(this._t.errNotLoaded);
  }

  _openEditor({
    model = null,
    date = this._selected,
    minute = null,
    startMin = null,
    endMin = null,
    targets = null,
    active = false,
    fingerprint = null,
    notes = null,
    exclude = null,
  } = {}) {
    if (!model) {
      const start = startMin ?? (minute === null ? 18 * 60 : (Math.round(minute / 15) * 15) % DAY_MIN);
      const end = endMin ?? start + 120;
      model = {
        name: "",
        days: [...WEEKDAY_KEYS],
        start: { type: "time", time: minutesToHHMM(start) },
        end: { type: "time", time: minutesToHHMM(end % DAY_MIN) },
        conditions: [],
        end_conditions: false,
        targets: targets ? structuredClone(targets) : [],
      };
    }
    this._detailKey = null;
    this._converting = null;
    this._editor = { model: structuredClone(model), date: isoDate(date), active, fingerprint, notes, exclude };
  }

  // ---------------------------------------------------------- drag to create

  /**
   * Press and drag on a timeline to draw a new block; releasing opens the editor.
   * With a mouse the drag starts after a few pixels, with touch after a long
   * press (so swiping still scrolls). Escape cancels.
   */
  _dragStart(ev, { axis, date, key, targets = null }) {
    if ((ev.button ?? 0) !== 0 || this._pendingDrag) return;
    const el = ev.currentTarget;
    const rect = el.getBoundingClientRect();
    const toMinute = (e) => {
      const ratio = axis === "x" ? (e.clientX - rect.left) / rect.width : (e.clientY - rect.top) / rect.height;
      return Math.round((Math.min(Math.max(ratio, 0), 1) * DAY_MIN) / SNAP_MIN) * SNAP_MIN;
    };
    const touch = ev.pointerType !== "mouse";
    const state = { origin: toMinute(ev), minute: toMinute(ev), active: false, x: ev.clientX, y: ev.clientY };
    const dateIso = isoDate(date);
    const activate = () => {
      state.active = true;
      this._drag = { key, date: dateIso, axis, a: state.origin, b: state.minute };
      try {
        el.setPointerCapture(ev.pointerId);
      } catch (_err) {
        // The pointer may already be gone; the window listeners still work.
      }
      if (touch) navigator.vibrate?.(10);
    };
    const move = (e) => {
      if (e.pointerId !== ev.pointerId) return;
      if (!state.active) {
        const moved = Math.hypot(e.clientX - state.x, e.clientY - state.y);
        if (touch) {
          if (moved > 10) finish(false); // a swipe: let it scroll
          return;
        }
        if (moved < 6) return;
        activate();
      }
      state.minute = toMinute(e);
      this._drag = { ...this._drag, b: state.minute };
    };
    const stopScroll = (e) => state.active && e.cancelable && e.preventDefault();
    const stopMenu = (e) => e.preventDefault();
    const up = (e) => e.pointerId === ev.pointerId && finish(state.active);
    const cancel = () => finish(false);
    const escape = (e) => e.key === "Escape" && finish(false);
    const finish = (create) => {
      clearTimeout(state.timer);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("touchmove", stopScroll);
      window.removeEventListener("keydown", escape);
      el.removeEventListener("contextmenu", stopMenu);
      this._pendingDrag = false;
      const wasActive = state.active;
      this._drag = null;
      if (wasActive) {
        // The click that follows a drag must not also open the row or the ruler.
        this._suppressClick = true;
        setTimeout(() => (this._suppressClick = false), 0);
      }
      if (!create) return;
      let start = Math.min(state.origin, state.minute);
      let end = Math.max(state.origin, state.minute);
      if (end - start < MIN_DRAG_MIN) {
        end = Math.min(start + MIN_DRAG_MIN, DAY_MIN);
        start = Math.min(start, end - MIN_DRAG_MIN);
      }
      this._openEditor({ date, startMin: start, endMin: end, targets });
    };
    this._pendingDrag = true;
    if (touch) state.timer = setTimeout(activate, LONG_PRESS_MS);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("touchmove", stopScroll, { passive: false });
    window.addEventListener("keydown", escape);
    el.addEventListener("contextmenu", stopMenu);
  }

  /** The block being drawn, if it belongs to this timeline. */
  _ghost(key, dateIso) {
    const d = this._drag;
    if (!d || d.key !== key || d.date !== dateIso) return nothing;
    const a = Math.min(d.a, d.b);
    const b = Math.max(d.a, d.b, a + SNAP_MIN);
    const label = `${clockAt(a, this._L)}–${clockAt(b % DAY_MIN, this._L)}`;
    const style =
      d.axis === "x"
        ? `left:${pct(a)};width:${((b - a) / DAY_MIN) * 100}%`
        : `top:${(a / DAY_MIN) * 100}%;height:${((b - a) / DAY_MIN) * 100}%`;
    return html`<div class="ghost ${d.axis}" style=${style}><span class="tnum">${label}</span></div>`;
  }

  /** Open the editor with an unsaved copy: no id, so saving creates a new schedule. */
  _duplicate(item) {
    const { id: _id, ...model } = structuredClone(item.model);
    delete model.overnight;
    model.name = this._t.copyName(item.model.name);
    this._openEditor({ model });
  }

  _rulerClick(ev, date) {
    if (this._suppressClick) return;
    const rect = ev.currentTarget.getBoundingClientRect();
    const minute = ((ev.clientX - rect.left) / rect.width) * DAY_MIN;
    this._openEditor({ date, minute });
  }

  // ---------------------------------------------------------------- render

  render() {
    if (!this.hass || !this._L) return nothing;
    const t = this._t;
    return html`
      <div class="toolbar" ?inert=${Boolean(this._sheet)}>
        ${this.narrow ? this._menuButton() : nothing}
        <h1 class="title">${t.title}</h1>
        <div class="seg view" role="tablist">
          ${["day", "week"].map(
            (view) => html`<button
              role="tab"
              aria-selected=${this._view === view}
              @click=${() => {
                this._view = view;
                this._savePrefs();
              }}
            >
              ${t[view]}
            </button>`
          )}
        </div>
        <button class="btn primary new" aria-label=${t.newSchedule} @click=${() => this._openEditor()}>
          <ha-icon icon="mdi:plus"></ha-icon><span>${t.newSchedule}</span>
        </button>
      </div>
      <main class="content" ?inert=${Boolean(this._sheet)}>
        ${this._renderControls()}
        ${this._data?.truncated && !this._error ? html`<p class="note truncated" role="status">${t.truncated}</p>` : nothing}
        ${this._vacationBanner()}
        ${this._offerDisable
          ? html`<div class="note offer card" role="status">
              <span>${t.offerDisableScheduler(this._offerDisable.name)}</span>
              <div class="actions">
                <button class="btn" @click=${() => (this._offerDisable = null)}>${t.keepBoth}</button>
                <button class="btn primary" @click=${() => this._disableScheduler()}>${t.disableScheduler}</button>
              </div>
            </div>`
          : nothing}
        ${this._error
          ? html`<div class="state-msg card">
              <p>${t.loadError}</p>
              <p class="muted">${this._error}</p>
              <button class="btn" @click=${() => this._fetch()}>${t.retry}</button>
            </div>`
          : this._loading && !this._data
          ? html`<div class="state-msg card"><div class="spinner" aria-label="…"></div></div>`
          : this._view === "day"
          ? this._renderDay()
          : this._renderWeek()}
        ${this._data && !this._error ? this._renderEventDriven() : nothing}
      </main>
      ${this._detailKey ? this._renderDetail() : nothing}
      ${this._editor
        ? html`<hometable-editor
            ?dark=${this.hasAttribute("dark")}
            .hass=${this.hass}
            .L=${this._L}
            .model=${this._editor.model}
            ?active=${this._editor.active}
            .fingerprint=${this._editor.fingerprint}
            .notes=${this._editor.notes}
            .exclude=${this._editor.exclude}
            .date=${this._editor.date}
            .sun=${this._data?.sun || {}}
            @editor-close=${() => {
              this._editor = null;
              this._converting = null;
            }}
            @editor-saved=${(ev) => {
              this._editor = null;
              // A converted Scheduler schedule would now run twice: offer to switch the old one off.
              if (this._converting && !ev.detail.deleted) this._offerDisable = this._converting;
              // The offer already says it was saved, and a toast would cover it.
              else this._showToast(ev.detail.deleted ? this._t.deleted : this._t.saved);
              this._converting = null;
              if (ev.detail.deleted) this._fetch(true);
              else this._confirmLoaded(ev.detail.id);
            }}
          ></hometable-editor>`
        : nothing}
      ${this._pauseSheet
        ? html`<hometable-pause
            ?dark=${this.hasAttribute("dark")}
            .hass=${this.hass}
            .L=${this._L}
            .item=${this._pauseSheet.item || null}
            .pauses=${this._data?.pauses || []}
            .items=${(this._data?.items || [])
              .filter((i) => i.kind === "automation" && i.timed)
              .sort((a, b) => a.name.localeCompare(b.name))}
            @pause-close=${() => (this._pauseSheet = null)}
            @pause-changed=${(ev) => {
              this._pauseSheet = null;
              this._detailKey = null;
              this._showToast(ev.detail.message);
              this._fetch(true);
            }}
          ></hometable-pause>`
        : nothing}
      ${this._settings ? this._renderSettings() : nothing}
      ${this._toast ? html`<div class="toast" role="status">${this._toast}</div>` : nothing}
    `;
  }

  _menuButton() {
    if (customElements.get("ha-menu-button")) {
      return html`<ha-menu-button .hass=${this.hass} .narrow=${this.narrow}></ha-menu-button>`;
    }
    return html`<button
      class="icon-btn"
      aria-label=${this._t.menu}
      @click=${() => this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }))}
    >
      <ha-icon icon="mdi:menu"></ha-icon>
    </button>`;
  }

  _renderControls() {
    const t = this._t;
    const L = this._L;
    const days = Array.from({ length: 7 }, (_, i) => addDays(this._weekStart, i));
    const locale = L.lang === "da" ? "da-DK" : "en-GB";
    const range = `${days[0].toLocaleDateString(locale, { day: "numeric", month: "short" })} – ${days[6].toLocaleDateString(locale, { day: "numeric", month: "short" })}`;
    return html`
      <div class="controls">
        <div class="weeknav">
          <button class="icon-btn" aria-label=${t.prevWeek} @click=${() => this._setWeek(addDays(this._weekStart, -7))}>
            <ha-icon icon="mdi:chevron-left"></ha-icon>
          </button>
          ${this._view === "day"
            ? html`<div class="seg daychips" role="tablist">
                ${days.map((date, i) => {
                  const selected = isoDate(date) === isoDate(this._selected);
                  return html`<button
                    role="tab"
                    class=${this._isToday(date) ? "today" : ""}
                    aria-selected=${selected}
                    @click=${() => (this._selected = date)}
                  >
                    <span class="dname">${L.days.short[i]}</span><span class="dnum tnum">${date.getDate()}</span>
                  </button>`;
                })}
              </div>`
            : html`<div class="range tnum">${range}</div>`}
          <button class="icon-btn" aria-label=${t.nextWeek} @click=${() => this._setWeek(addDays(this._weekStart, 7))}>
            <ha-icon icon="mdi:chevron-right"></ha-icon>
          </button>
          ${this._compact
            ? html`<button class="icon-btn today-icon" aria-label=${t.today} title=${t.today} @click=${() => this._goToday()}>
                <ha-icon icon="mdi:calendar-today"></ha-icon>
              </button>`
            : html`<button class="btn today-btn" @click=${() => this._goToday()}>${t.today}</button>`}
        </div>
        <div class="filters ${this._filtersOpen ? "open" : ""}">
          <label class="search">
            <ha-icon icon="mdi:magnify"></ha-icon>
            <input
              type="search"
              placeholder=${t.search}
              aria-label=${t.search}
              .value=${this._search}
              @input=${(ev) => (this._search = ev.target.value)}
            />
          </label>
          <button
            class="icon-btn filter-toggle"
            aria-label=${t.filters}
            aria-expanded=${Boolean(this._filtersOpen)}
            @click=${() => (this._filtersOpen = !this._filtersOpen)}
          >
            <ha-icon icon="mdi:tune-variant"></ha-icon>
          </button>
          <button class="btn pausebtn" aria-label=${t.pauseTitle} title=${t.pauseTitle} @click=${() => (this._pauseSheet = {})}>
            <ha-icon icon="mdi:beach"></ha-icon><span class="pauselabel">${t.pauseTitle}</span>
          </button>
          <button class="icon-btn settingsbtn" aria-label=${t.settings} title=${t.settings} @click=${() => this._openSettings()}>
            <ha-icon icon="mdi:cog-outline"></ha-icon>
          </button>
          <select aria-label=${t.allAreas} .value=${this._area} @change=${(ev) => (this._area = ev.target.value)}>
            <option value="">${t.allAreas}</option>
            ${this._areas().map(([id, name]) => html`<option value=${id} ?selected=${this._area === id}>${name}</option>`)}
          </select>
          <label class="check">
            <input
              type="checkbox"
              .checked=${this._showDisabled}
              @change=${(ev) => {
                this._showDisabled = ev.target.checked;
                this._savePrefs();
              }}
            />${t.showDisabled}
          </label>
          ${this._view === "day"
            ? html`<label class="check">
                <input
                  type="checkbox"
                  .checked=${this._groupByArea}
                  @change=${(ev) => {
                    this._groupByArea = ev.target.checked;
                    this._savePrefs();
                  }}
                />${t.groupByArea}
              </label>`
            : nothing}
        </div>
      </div>
    `;
  }

  // ------------------------------------------------------------- day view

  _renderDay() {
    const L = this._L;
    const t = L.t;
    const dateIso = isoDate(this._selected);
    const sun = this._sun(dateIso);
    const items = this._visibleItems().filter((item) => item.timed);
    const today = this._isToday(this._selected);
    const nowMin = this._nowMin();

    if (!(this._data?.items || []).some((item) => item.timed)) {
      return html`<div class="state-msg card">
        <span class="cat big" style=${catStyle(COLORS.accent)}><ha-icon icon="mdi:calendar-clock"></ha-icon></span>
        <p class="strong">${t.empty}</p>
        <p class="muted">${t.emptyHint}</p>
        <button class="btn primary" @click=${() => this._openEditor()}>${t.newSchedule}</button>
      </div>`;
    }

    const rows = items
      .map((item) => {
        const occ = item.occurrences.filter((o) => o.date === dateIso);
        return { item, occ, first: occ.length ? Math.min(...occ.map((o) => o.start_min)) : DAY_MIN + 1 };
      })
      .sort((a, b) => a.first - b.first || a.item.name.localeCompare(b.item.name));

    return html`
      <section class="day">
        <div class="ruler-wrap">
          <div class="row ruler-row card">
            <div class="label sunlabel">
              <span title=${t.sunrise}>
                <ha-icon style="color:${SUN_COLORS.sunrise}" icon="mdi:weather-sunset-up"></ha-icon>
                <span class="tnum">${clock(sun.sunrise, L) || "–"}</span>
              </span>
              <span title=${t.sunset}>
                <ha-icon style="color:${SUN_COLORS.sunset}" icon="mdi:weather-sunset-down"></ha-icon>
                <span class="tnum">${clock(sun.sunset, L) || "–"}</span>
              </span>
            </div>
            <div
              class="track ruler daylight"
              style=${sun.style}
              title=${t.rulerHint}
              role="button"
              tabindex="-1"
              @click=${(ev) => this._rulerClick(ev, this._selected)}
              @pointerdown=${(ev) => this._dragStart(ev, { axis: "x", date: this._selected, key: "ruler" })}
            >
              ${this._ghost("ruler", isoDate(this._selected))}
              ${[0, 3, 6, 9, 12, 15, 18, 21, 24].map(
                (h) => html`<span
                  class="hour tnum ${h % 6 ? "minor" : ""} ${h === 0 ? "first" : h === 24 ? "last" : ""}"
                  style="left:${pct(h * 60)}"
                  >${h % 6 ? "" : hourMark(h, L)}</span
                >`
              )}
              <ha-icon class="sunmark" style="left:${pct(sun.sr)};color:${SUN_COLORS.sunrise}" icon="mdi:white-balance-sunny"></ha-icon>
              <ha-icon class="sunmark" style="left:${pct(sun.ss)};color:${SUN_COLORS.sunset}" icon="mdi:weather-night"></ha-icon>
              ${today ? html`<span class="nowlabel tnum" style="left:${pct(nowMin)}">${clockAt(nowMin, L)}</span>` : nothing}
            </div>
          </div>
        </div>
        ${rows.length === 0 ? html`<p class="muted pad">${t.noMatches}</p>` : nothing}
        ${this._group(rows).map(
          ([name, groupRows]) => html`
            ${name !== null ? html`<h2 class="group">${name}</h2>` : nothing}
            <div class="card rows group-card">${groupRows.map(({ item, occ }) => this._renderRow(item, occ, today, nowMin))}</div>
          `
        )}
      </section>
    `;
  }

  _group(rows) {
    if (!this._groupByArea) return [[null, rows]];
    const map = new Map();
    for (const row of rows) {
      const key = row.item.area_name || this._t.noArea;
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(row);
    }
    return [...map.entries()].sort((a, b) =>
      a[0] === this._t.noArea ? 1 : b[0] === this._t.noArea ? -1 : a[0].localeCompare(b[0])
    );
  }

  _summary(item, occ = null) {
    if (item.kind === "schedule" && occ?.length) {
      return occ.map((o) => this._span(o)).join(", ");
    }
    if (!item.rules.length) return "";
    const first = formatRule(item.rules[0], this.hass, this._L).split("\n")[0];
    return item.rules.length > 1 ? `${first} +${item.rules.length - 1}` : first;
  }

  _renderRow(item, occ, today, nowMin) {
    const t = this._t;
    const enabled = this._enabled(item);
    const cat = categoryOf(item);
    const color = this._color(item);
    const summary = occ.length ? this._summary(item, occ) : t.notToday;
    const clash = item.conflicts?.length && enabled;
    const label = [
      item.name,
      item.paused_until ? t.paused : !enabled ? t.disabled : null,
      item.conditional ? t.onlyIf : null,
      clash ? t.conflict : null,
      summary,
    ]
      .filter(Boolean)
      .join(", ");
    return html`
      <div
        class="row item ${enabled ? "" : "off"} ${occ.length ? "" : "idle"}"
        role="button"
        tabindex="0"
        aria-label=${label}
        @click=${() => !this._suppressClick && (this._detailKey = item.key)}
        @keydown=${(ev) => (ev.key === "Enter" || ev.key === " ") && (ev.preventDefault(), (this._detailKey = item.key))}
      >
        <div class="label">
          <span class="cat" style=${catStyle(color)}><ha-icon icon=${item.icon || cat.icon}></ha-icon></span>
          <div class="ltext">
            <div class="name">${item.name}</div>
            <div class="sub">
              ${item.paused_until
                ? html`<span class="badge paused">${t.paused}</span>`
                : !enabled
                ? html`<span class="badge">${t.disabled}</span>`
                : nothing}
              ${item.kind === "scheduler" ? html`<span class="badge">${t.kindScheduler}</span>` : nothing}
              ${clash ? html`<ha-icon class="clash" icon="mdi:alert" title=${t.conflict}></ha-icon>` : nothing}
              ${item.conditional ? html`<ha-icon class="cond" icon="mdi:filter-variant" title=${t.onlyIf}></ha-icon>` : nothing}
              <span class="tnum">${summary}</span>
            </div>
          </div>
        </div>
        <div
          class="track"
          style="--c:${color}"
          @pointerdown=${(ev) =>
            this._dragStart(ev, { axis: "x", date: this._selected, key: item.key, targets: enabled ? item.model?.targets : null })}
        >
          ${this._ghost(item.key, isoDate(this._selected))}
          <div class="rail"></div>
          ${occ.map((o) => this._renderOcc(item, o))}
          ${today ? html`<div class="now" style="left:${pct(nowMin)}"></div>` : nothing}
        </div>
      </div>
    `;
  }

  /** "17:00", or "17:00–23:00" for something that lasts. */
  _span(o) {
    return [o.start, o.end].filter(Boolean).map((at) => clock(at, this._L)).join("–");
  }

  _renderRuns(item) {
    if (item.kind !== "automation" || !this._runs || this._runs.date !== isoDate(this._selected)) return nothing;
    const t = this._t;
    const moments = this._plannedMoments(item).filter((m) => m.run !== null);
    if (!moments.length) return nothing;
    return html`<h3 class="section-title">${t.plannedActual}<span class="hint">${item.managed ? t.plannedActualManagedHint : t.plannedActualHint}</span></h3>
      <div class="card rows">
        ${moments.map(
          (m) => html`<div class="rowline">
            <span class="runmark static ${m.run === false ? "miss" : "ok"}"></span>
            <span class="grow tnum">${t.plannedAt(clockAt(m.minute, this._L))}${m.kind === "end" ? ` · ${t.phaseEnd}` : m.kind === "step" ? ` · ${t.phaseStep}` : ""}</span>
            <span class="val tnum">${m.run === false ? t.didNotRun : t.ranAt(clockOf(m.run, this.hass, this._L))}</span>
          </div>`
        )}
        ${item.id
          ? html`<button class="rowline clickable pauserow traceslink" @click=${() => this._navigate(`/config/automation/trace/${encodeURIComponent(item.id)}`)}>
              <ha-icon icon="mdi:timeline-text-outline"></ha-icon>
              <span class="grow">${t.openTraces}</span>
              <ha-icon class="chev" icon="mdi:open-in-new"></ha-icon>
            </button>`
          : nothing}
      </div>`;
  }

  _runMark(item, o, minute) {
    const run = this._runAt(item, o, minute);
    if (run === null) return nothing;
    const t = this._t;
    const label = run === false ? t.didNotRun : t.ranAt(clockOf(run, this.hass, this._L));
    return html`<span class="runmark ${run === false ? "miss" : "ok"}" style="left:${pct(minute)}" title=${label}></span>`;
  }

  _renderOcc(item, o) {
    if (o.kind === "step") {
      return html`<div class="stepmark" style="left:${pct(o.start_min)}" title=${this._span(o)}></div>${this._runMark(item, o, o.start_min)}`;
    }
    const marks = o.paused ? nothing : html`${!o.continued && o.kind !== "band" && o.kind !== "pattern" ? this._runMark(item, o, o.start_min) : nothing}${o.end_min != null && !o.continues && o.kind !== "band" ? this._runMark(item, o, o.end_min) : nothing}`;
    if (o.end_min !== null && o.end_min !== undefined) {
      const width = ((o.end_min - o.start_min) / DAY_MIN) * 100;
      const cls = [
        "bar",
        o.kind === "band" ? "band" : "",
        o.continued ? "cont-l" : "",
        o.continues ? "cont-r" : "",
        o.paused ? "paused" : "",
      ].join(" ");
      const label = o.kind === "band" ? this._summary(item) : this._span(o);
      return html`<div class=${cls} style="left:${pct(o.start_min)};width:${width}%" title=${label}></div>${marks}`;
    }
    return html`<div class="pt ${o.kind === "pattern" ? "small" : ""} ${o.paused ? "paused" : ""}" style="left:${pct(o.start_min)}" title=${this._span(o)}>
        <span class="pt-time tnum">${this._span(o)}</span>
      </div>
      ${marks}`;
  }

  // ------------------------------------------------------------ week view

  _renderWeek() {
    const L = this._L;
    const days = Array.from({ length: 7 }, (_, i) => addDays(this._weekStart, i));
    const items = this._visibleItems().filter((item) => item.timed);
    if (this._compact) return this._renderAgenda(days, items);
    const nowMin = this._nowMin();
    return html`
      <section class="week card">
        <div class="week-head">
          <div class="gutter"></div>
          ${days.map(
            (date, i) => html`<button
              class="whead ${this._isToday(date) ? "today" : ""}"
              @click=${() => {
                this._selected = date;
                this._view = "day";
                this._savePrefs();
              }}
            >
              <span>${L.days.short[i]}</span><span class="tnum">${date.getDate()}</span>
            </button>`
          )}
        </div>
        <div class="week-scroll">
          <div class="week-body" style="height:${24 * HOUR_PX}px">
            <div class="gutter hours">
              ${Array.from({ length: 23 }, (_, h) => html`<span class="tnum" style="top:${(h + 1) * HOUR_PX}px">${L.ampm ? hourMark(h + 1, L) : String(h + 1).padStart(2, "0")}</span>`)}
            </div>
            ${days.map((date) => this._renderWeekColumn(date, items, nowMin))}
          </div>
        </div>
      </section>
    `;
  }

  _renderWeekColumn(date, items, nowMin) {
    const dateIso = isoDate(date);
    const { style } = this._sun(dateIso);
    const entries = [];
    const bands = [];
    for (const item of items) {
      for (const o of item.occurrences) {
        if (o.date !== dateIso || o.kind === "step") continue;
        if (o.kind === "band") {
          bands.push({ item, o });
          continue;
        }
        const isSpan = o.end_min !== null && o.end_min !== undefined;
        const end = isSpan ? Math.max(o.end_min, o.start_min + 20) : o.start_min + 46;
        entries.push({ item, o, start: o.start_min, end, isSpan });
      }
    }
    // Overlapping entries share the width of their cluster only.
    entries.sort((a, b) => a.start - b.start || b.end - a.end);
    let cluster = [];
    let clusterEnd = -1;
    let laneEnds = [];
    const closeCluster = () => {
      for (const entry of cluster) entry.lanes = laneEnds.length;
      cluster = [];
      laneEnds = [];
    };
    for (const entry of entries) {
      if (entry.start >= clusterEnd) closeCluster();
      let lane = laneEnds.findIndex((end) => end <= entry.start);
      if (lane === -1) {
        lane = laneEnds.length;
        laneEnds.push(entry.end);
      } else laneEnds[lane] = entry.end;
      entry.lane = lane;
      cluster.push(entry);
      clusterEnd = Math.max(clusterEnd, entry.end);
    }
    closeCluster();
    const scale = HOUR_PX / 60;
    const inset = bands.length ? bands.length * 5 + 2 : 2;
    return html`
      <div
        class="wcol daylight ${this._isToday(date) ? "today" : ""}"
        style="${style};--dl-dir:to bottom"
        @click=${(ev) => {
          if (ev.target !== ev.currentTarget || this._suppressClick) return;
          const rect = ev.currentTarget.getBoundingClientRect();
          this._openEditor({ date, minute: ((ev.clientY - rect.top) / rect.height) * DAY_MIN });
        }}
        @pointerdown=${(ev) => ev.target === ev.currentTarget && this._dragStart(ev, { axis: "y", date, key: `week:${dateIso}` })}
      >
        ${this._ghost(`week:${dateIso}`, dateIso)}
        ${bands.map(
          ({ item, o }, i) => html`<button
            class="wband"
            style="--c:${this._color(item)};top:${o.start_min * scale}px;height:${(o.end_min - o.start_min) * scale}px;left:${i * 5}px"
            title="${formatRule(item.rules[o.rule], this.hass, this._L)}: ${item.name}"
            aria-label=${item.name}
            @click=${() => (this._detailKey = item.key)}
          ></button>`
        )}
        ${entries.map(({ item, o, start, end, isSpan, lane, lanes }) => {
          const top = start * scale;
          const h = (isSpan ? end - start : 18 / scale) * scale;
          const left = (lane / lanes) * 100;
          const width = 100 / lanes;
          return html`<button
            class="wev ${isSpan ? "wspan" : "wdot"} ${o.continued ? "cont-t" : ""} ${o.continues ? "cont-b" : ""}"
            style="--c:${this._color(item)};top:${top}px;height:${h}px;left:calc(${left}% + ${lane === 0 ? inset : 2}px);width:calc(${width}% - ${lane === 0 ? inset + 2 : 4}px)"
            title="${this._span(o)} ${item.name}"
            @click=${() => (this._detailKey = item.key)}
          >
            <span class="tnum wtime">${clock(o.start, this._L)}</span><span class="wname">${item.name}</span>
          </button>`;
        })}
        ${this._isToday(date) ? html`<div class="hnow" style="top:${nowMin * scale}px"></div>` : nothing}
      </div>
    `;
  }

  // ------------------------------------------------ week as a list (phone)

  _renderAgenda(days, items) {
    const t = this._t;
    const locale = this._L.lang === "da" ? "da-DK" : "en-GB";
    return html`
      <section class="agenda">
        ${days.map((date) => {
          const today = this._isToday(date);
          const rows = this._agendaRows(isoDate(date), items);
          return html`<div class="aday card ${today ? "today" : ""}">
            <button
              class="ahead"
              @click=${() => {
                this._selected = date;
                this._view = "day";
                this._savePrefs();
              }}
            >
              <span class="adate">${date.toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" })}</span>
              ${today ? html`<span class="badge today">${t.today}</span>` : nothing}
              <ha-icon class="chev" icon="mdi:chevron-right"></ha-icon>
            </button>
            ${rows.length
              ? rows.map((row) => this._agendaRow(row))
              : html`<p class="aempty">${t.nothingPlanned}</p>`}
          </div>`;
        })}
      </section>
    `;
  }

  /** One row per block or time, but repeating patterns collapse into one row per rule. */
  _agendaRows(dateIso, items) {
    const rows = [];
    for (const item of items) {
      const patterns = new Map();
      for (const o of item.occurrences) {
        if (o.date !== dateIso || o.kind === "step") continue;
        if (o.kind === "pattern" || o.kind === "band") {
          const row = patterns.get(o.rule);
          const end = o.end_min ?? o.start_min;
          if (row) {
            row.first = Math.min(row.first, o.start_min);
            row.last = Math.max(row.last, end);
          } else patterns.set(o.rule, { item, rule: o.rule, first: o.start_min, last: end, repeat: true });
          continue;
        }
        rows.push({ item, first: o.start_min, time: this._span(o) });
      }
      rows.push(...patterns.values());
    }
    return rows.sort((a, b) => a.first - b.first || a.item.name.localeCompare(b.item.name));
  }

  _agendaRow(row) {
    const { item } = row;
    const cat = categoryOf(item);
    const time = row.time ?? `${clockAt(row.first, this._L)}–${clockAt(row.last, this._L)}`;
    const repeat = row.repeat ? formatRule(item.rules[row.rule], this.hass, this._L, false) : null;
    return html`<button class="arow ${this._enabled(item) ? "" : "off"}" @click=${() => (this._detailKey = item.key)}>
      <span class="atime tnum">${time}</span>
      <span class="cat small" style=${catStyle(this._color(item))}><ha-icon icon=${item.icon || cat.icon}></ha-icon></span>
      <span class="atext">
        <span class="name">${item.name}</span>
        ${repeat ? html`<span class="sub">${repeat}</span>` : nothing}
      </span>
    </button>`;
  }

  // -------------------------------------------------------- event driven

  _renderEventDriven() {
    const t = this._t;
    const items = this._visibleItems().filter((item) => !item.timed);
    if (!items.length) return nothing;
    return html`
      <details class="events">
        <summary>
          <span>${t.eventDriven(items.length)}</span>
          <ha-icon icon="mdi:chevron-down"></ha-icon>
        </summary>
        <p class="muted hint">${t.eventDrivenHint}</p>
        <div class="card rows">
          ${items
            .sort((a, b) => a.name.localeCompare(b.name))
            .map((item) => {
              const cat = categoryOf(item);
              return html`<button class="evrow ${this._enabled(item) ? "" : "off"}" @click=${() => (this._detailKey = item.key)}>
                <span class="cat small" style=${catStyle(this._color(item))}><ha-icon icon=${item.icon || cat.icon}></ha-icon></span>
                <span class="evtext">
                  <span class="name">${item.name}</span>
                  <span class="muted">
                    ${item.event_triggers.length ? formatEventTrigger(item.event_triggers[0], this.hass, this._L) : ""}
                    ${item.event_triggers.length > 1 ? ` +${item.event_triggers.length - 1}` : ""}
                  </span>
                </span>
                ${this._enabled(item) ? nothing : html`<span class="badge">${t.disabled}</span>`}
                <ha-icon class="chev" icon="mdi:chevron-right"></ha-icon>
              </button>`;
            })}
        </div>
      </details>
    `;
  }

  // ------------------------------------------------------------- detail

  _renderDetail() {
    const t = this._t;
    const L = this._L;
    const item = (this._data?.items || []).find((i) => i.key === this._detailKey);
    if (!item) return nothing;
    const enabled = this._enabled(item);
    const cat = categoryOf(item);
    const color = this._color(item);
    const kind =
      item.kind === "schedule"
        ? t.kindSchedule
        : item.kind === "scheduler"
        ? t.kindScheduler
        : item.managed
        ? t.kindManaged
        : t.kindAutomation;
    const available = item.available !== false;
    const dateIso = isoDate(this._selected);
    const occ = item.occurrences.filter((o) => o.date === dateIso);
    const today = this._isToday(this._selected);
    const subtitle = [kind, item.area_name, !available ? t.unavailable : null].filter(Boolean).join(", ");
    const endTargets = item.model?.end ? item.model.targets.filter((target) => target.end.type !== "none") : [];
    return html`
      <div class="scrim" ?inert=${Boolean(this._pauseSheet)} @click=${(ev) => ev.target === ev.currentTarget && this._closeDetail()}>
        <section class="sheet" role="dialog" aria-modal="true" aria-labelledby="detail-title" tabindex="-1">
          <header class="sheet-head">
            <span class="cat" style=${catStyle(color)}><ha-icon icon=${item.icon || cat.icon}></ha-icon></span>
            <h2 id="detail-title">${item.name}<span class="sub">${subtitle}</span></h2>
            ${item.kind === "automation" && available
              ? html`<button
                  class="switch"
                  role="switch"
                  aria-checked=${enabled}
                  aria-label=${enabled ? t.enabled : t.disabled}
                  @click=${() => this._toggle(item)}
                ></button>`
              : nothing}
            <button class="icon-btn" aria-label=${t.close} @click=${() => this._closeDetail()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </header>
          <div class="sheet-body detail">
            <div class="card mini">
              <div class="track" style="--c:${color}">
                <div class="rail"></div>
                ${occ.map((o) => this._renderOcc(item, o))}
                ${today ? html`<div class="now" style="left:${pct(this._nowMin())}"></div>` : nothing}
              </div>
              <div class="mini-hours tnum">${[0, 6, 12, 18, 24].map((h) => html`<span>${hourMark(h, L)}</span>`)}</div>
            </div>

            ${item.rules.length
              ? html`<h3 class="section-title">${t.event}<span class="hint">${t.eventHint}</span></h3>
                  <div class="card rows">
                    ${item.rules.map((rule, index) => this._renderEventCard(item, rule, color, index))}
                  </div>`
              : html`<h3 class="section-title">${t.when}</h3>
                  <div class="card rows">
                    ${item.event_triggers.map(
                      (e) => html`<div class="rowline"><ha-icon icon="mdi:lightning-bolt-outline"></ha-icon><span class="grow">${formatEventTrigger(e, this.hass, L)}</span></div>`
                    )}
                  </div>
                  ${this._actionsCard(item)}`}
            ${endTargets.length
              ? html`<h3 class="section-title">${t.standard}<span class="hint">${t.standardHint}</span></h3>
                  <div class="card">
                    <div class="event" style="--c:var(--tp-track)">
                      <div class="etitle">${t.whenNoEvent}</div>
                      <div class="chips">${endTargets.map((target) => this._targetChip(target, "end"))}</div>
                    </div>
                  </div>`
              : nothing}
            ${this._renderRuns(item)}
            ${item.conflicts?.length
              ? html`<h3 class="section-title">
                    ${t.conflicts}<span class="hint">${t.conflictHint}</span>
                  </h3>
                  <div class="card rows">
                    ${item.conflicts.map(
                      (c) => html`<div class="rowline clickable" role="button" tabindex="0"
                        @click=${() => (this._detailKey = c.key)}
                        @keydown=${(ev) => (ev.key === "Enter" || ev.key === " ") && (ev.preventDefault(), (this._detailKey = c.key))}>
                        <span class="cat small" style=${catStyle(COLORS.yellow)}><ha-icon icon="mdi:alert"></ha-icon></span>
                        <span class="grow">${formatConflict(c, this.hass, L)}</span>
                        <ha-icon class="chev" icon="mdi:chevron-right"></ha-icon>
                      </div>`
                    )}
                  </div>`
              : nothing}
            ${item.conditions.length
              ? html`<h3 class="section-title">
                    ${t.onlyIf}${item.model?.end
                      ? html`<span class="hint">${item.model.end_conditions ? t.condBoth : t.condStartOnly}</span>`
                      : nothing}
                  </h3>
                  <div class="card rows">
                    ${item.conditions.map((c) => {
                      const look = conditionLook(c);
                      return html`<div class="rowline">
                        <span class="cat small" style=${catStyle(look.color)}><ha-icon icon=${look.icon}></ha-icon></span>
                        <span class="grow">${t.onlyIfPrefix} ${formatCondition(c, this.hass, L)}</span>
                      </div>`;
                    })}
                  </div>`
              : nothing}
            ${item.event_triggers.length && item.timed
              ? html`<h3 class="section-title">${t.alsoReactsTo}</h3>
                  <div class="card rows">
                    ${item.event_triggers.map(
                      (e) => html`<div class="rowline"><ha-icon icon="mdi:lightning-bolt-outline"></ha-icon><span class="grow">${formatEventTrigger(e, this.hass, L)}</span></div>`
                    )}
                  </div>`
              : nothing}
            ${item.kind === "automation"
              ? html`<div class="card rows lastrun">
                  <div class="rowline">
                    <span class="grow">${t.lastRun}</span>
                    <span class="val tnum">${formatLastRun(this.hass.states[item.entity_id]?.attributes?.last_triggered || item.last_triggered, this.hass, L)}</span>
                  </div>
                  ${item.paused_until
                    ? html`<div class="rowline">
                        <span class="cat small" style=${catStyle(COLORS.teal)}><ha-icon icon="mdi:beach"></ha-icon></span>
                        <span class="grow">${this._pausedText(item)}</span>
                        <button class="btn" @click=${() => this._resume(item)}>${t.resumeNow}</button>
                      </div>`
                    : item.timed
                    ? html`<button class="rowline clickable pauserow pauseopen" @click=${() => (this._pauseSheet = { item })}>
                        <span class="cat small" style=${catStyle(COLORS.teal)}><ha-icon icon="mdi:beach"></ha-icon></span>
                        <span class="grow">${t.pauseThis}</span>
                        <ha-icon class="chev" icon="mdi:chevron-right"></ha-icon>
                      </button>`
                    : nothing}
                </div>`
              : nothing}
            ${item.managed && !item.model ? html`<p class="note">${t.editedOutside}</p>` : nothing}
            ${item.kind === "scheduler"
              ? html`<p class="note">${t.schedulerNote}</p>`
              : nothing}
            ${this._convertProblems?.key === item.key
              ? html`<div class="note problems" role="alert">
                  <span>${t.cannotConvert}</span>
                  <ul>${this._convertProblems.problems.map((p) => html`<li>${this._problemText(p)}</li>`)}</ul>
                </div>`
              : nothing}
            ${this._offerReset === item.key
              ? html`<div class="note reset">
                  <span>${t.offerReset}</span>
                  <button class="btn primary" @click=${() => this._applyEnd(item)}>${t.resetNow}</button>
                </div>`
              : nothing}
          </div>
          <footer class="sheet-foot">
            ${item.kind === "scheduler"
              ? html`<button class="btn primary" @click=${() => this._convertScheduler(item)}>
                  <ha-icon icon="mdi:swap-horizontal"></ha-icon>${t.convert}
                </button>`
              : nothing}
            ${item.edit_url
              ? html`<button class="btn" @click=${() => this._navigate(item.edit_url)}>
                  <ha-icon icon="mdi:open-in-new"></ha-icon>${t.openInHa}
                </button>`
              : nothing}
            ${item.model
              ? html`<button class="btn" @click=${() => this._duplicate(item)}>
                  <ha-icon icon="mdi:content-copy"></ha-icon>${t.duplicate}
                </button>`
              : nothing}
            ${item.model
              ? html`<button class="btn primary" @click=${() => this._openEditor({ model: item.model, active: item.active_now, fingerprint: item.fingerprint })}>
                  <ha-icon icon="mdi:pencil"></ha-icon>${t.edit}
                </button>`
              : nothing}
          </footer>
        </section>
      </div>
    `;
  }

  async _openSettings() {
    try {
      this._settings = await this.hass.callWS({ type: "hometable/settings" });
    } catch (err) {
      this._showToast(err?.message || String(err));
    }
  }

  async _setCardDetails(value) {
    try {
      this._settings = await this.hass.callWS({ type: "hometable/settings/set", card_details: value });
    } catch (err) {
      this._showToast(err?.message || String(err));
    }
  }

  _renderSettings() {
    const t = this._t;
    return html`<div class="scrim" @click=${(ev) => ev.target === ev.currentTarget && (this._settings = null)}>
      <section class="sheet" role="dialog" aria-modal="true" aria-labelledby="settings-title" tabindex="-1">
        <header class="sheet-head">
          <span class="cat" style=${catStyle(COLORS.gray)}><ha-icon icon="mdi:cog-outline"></ha-icon></span>
          <h2 id="settings-title">${t.settings}</h2>
          <button class="icon-btn" aria-label=${t.close} @click=${() => (this._settings = null)}>
            <ha-icon icon="mdi:close"></ha-icon>
          </button>
        </header>
        <div class="sheet-body">
          <h3 class="section-title">${t.cardTitle}<span class="hint">${t.cardHint}</span></h3>
          <div class="card rows">
            <div class="rowline">
              <span class="grow">${t.cardDetails}<span class="sub2">${t.cardDetailsHint}</span></span>
              <button
                class="switch"
                role="switch"
                aria-checked=${Boolean(this._settings.card_details)}
                aria-label=${t.cardDetails}
                @click=${() => this._setCardDetails(!this._settings.card_details)}
              ></button>
            </div>
          </div>
        </div>
      </section>
    </div>`;
  }

  _pausedText(item) {
    const t = this._t;
    if (item.paused_until === "indefinite") return t.pausedIndefinite;
    return t.pausedUntil(dayAndTime(item.paused_until, this.hass, this._L));
  }

  async _resume(item) {
    try {
      await this.hass.callWS({ type: "hometable/pause/release", entity_id: item.entity_id });
      this._showToast(this._t.resumed);
      this._fetch(true);
    } catch (err) {
      this._showToast(err?.message || String(err));
    }
  }

  /** A note while every timed automation is paused on the shown day. */
  _vacationBanner() {
    const pauses = this._data?.pauses || [];
    const t = this._t;
    const dayStart = this._zonedTime(isoDate(this._selected), 12 * 60);
    const hit = pauses.find(
      (p) => p.targets === "all" && new Date(p.start) <= dayStart && (!p.end || new Date(p.end) > dayStart)
    );
    if (!hit) return nothing;
    return html`<button class="note vacation card" @click=${() => (this._pauseSheet = {})}>
      <ha-icon icon="mdi:beach"></ha-icon>
      <span>${hit.id === "vacation" ? t.vacationBanner : t.pauseBanner}</span>
    </button>`;
  }

  _problemText(problem) {
    const text = this._t.problems[problem.code];
    return typeof text === "function" ? text(problem) : text || problem.code;
  }

  /** Open the editor with a Hometable version of a Scheduler-component schedule. */
  async _convertScheduler(item) {
    try {
      const { model, problems } = await this.hass.callWS({ type: "hometable/scheduler/convert", entity_id: item.entity_id });
      if (!model) {
        this._convertProblems = { key: item.key, problems: problems.filter((p) => !p.info) };
        return;
      }
      this._convertProblems = null;
      this._openEditor({ model, notes: problems.map((p) => this._problemText(p)), exclude: [item.key] });
      this._converting = { entity_id: item.entity_id, name: item.name };
    } catch (err) {
      this._showToast(err?.message || String(err));
    }
  }

  async _disableScheduler() {
    const { entity_id: entityId } = this._offerDisable;
    try {
      await this.hass.callService("switch", "turn_off", { entity_id: entityId });
      this._offerDisable = null;
      this._showToast(this._t.schedulerDisabled);
    } catch (err) {
      this._showToast(err?.message || String(err));
    }
  }

  _closeDetail() {
    this._convertProblems = null;
    this._detailKey = null;
    this._offerReset = null;
  }

  _renderEventCard(item, rule, color, index = 0) {
    const L = this._L;
    // Scheduler-component slots each have their own actions.
    const actions = item.rule_actions?.[index] ?? item.actions;
    const title = formatRule(rule, this.hass, L, false);
    const days = rule.days && rule.type !== "schedule" ? formatDays(rule.days, L) : "";
    return html`<div class="event" style="--c:${color}">
      <div class="etitle tnum pre">${title}</div>
      ${days ? html`<div class="esub">${days}</div>` : nothing}
      ${item.model
        ? html`<div class="chips">${item.model.targets
              .filter((target) => target.start.type !== "none")
              .map((target) => this._targetChip(target, "start"))}</div>
            ${(item.model.steps || []).map(
              (step) => html`<div class="stepline">
                <div class="esub tnum">${formatModelPoint(step.at, L)}</div>
                <div class="chips">${Object.entries(step.actions).map(([entity_id, action]) =>
                  this._targetChip({ entity_id, start: action }, "start")
                )}</div>
              </div>`
            )}`
        : actions.length
        ? html`<div class="chips">${actions.map((a) => this._actionChip(a))}</div>`
        : nothing}
    </div>`;
  }

  _actionsCard(item) {
    if (!item.actions.length) return nothing;
    return html`<h3 class="section-title">${this._t.does}</h3>
      <div class="card"><div class="event" style="--c:${this._color(item)}"><div class="chips">${item.actions.map((a) => this._actionChip(a))}</div></div></div>`;
  }

  _actionChip(action) {
    const domain = (action.entity_ids?.[0] || action.action).split(".")[0];
    return html`<span class="chip">
      <ha-icon icon=${categoryForDomain(domain).icon}></ha-icon>
      <span class="ctext">${formatAction(action, this.hass, this._L)}</span>
    </span>`;
  }

  _targetChip(target, phase) {
    const t = this._t;
    const action = target[phase];
    const domain = target.entity_id.split(".")[0];
    const value = {
      on: action.brightness && domain === "light" ? `${action.brightness}%` : t.on,
      off: t.off,
      open: t.actOpen,
      close: t.actClose,
      position: `${action.position}%`,
      temperature: `${action.temperature}°`,
      activate: t.actActivate,
    }[action.type];
    return html`<span class="chip">
      <ha-icon icon=${categoryForDomain(domain).icon}></ha-icon>
      <span class="ctext">${entityName(this.hass, target.entity_id)} <strong>${value}</strong></span>
      ${action.rgb ? html`<span class="cdot" style="background:rgb(${action.rgb.join(",")})"></span>` : nothing}
    </span>`;
  }

  // ---------------------------------------------------------------- styles

  static styles = [
    tokens,
    daylight,
    sheet,
    css`
      :host {
        display: block;
        min-height: 100vh;
        background: var(--tp-bg);
      }
      .muted {
        color: var(--tp-muted);
      }
      .toolbar {
        position: sticky;
        top: 0;
        z-index: 5;
        display: flex;
        align-items: center;
        gap: 12px;
        height: var(--header-height, 56px);
        padding: 0 12px 0 16px;
        background: var(--tp-surface);
        color: var(--tp-text);
        border-bottom: 1px solid var(--tp-line);
        box-sizing: border-box;
      }
      .title {
        flex: 1;
        margin: 0;
        font-size: 20px;
        font-weight: 500;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .content {
        max-width: 1400px;
        margin: 0 auto;
        padding: 16px 20px 96px;
        box-sizing: border-box;
      }
      .controls {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px 16px;
        margin-bottom: 16px;
      }
      .weeknav {
        display: flex;
        align-items: center;
        gap: 4px;
      }
      .daychips {
        background: var(--tp-surface);
        box-shadow: var(--tp-shadow);
        padding: 3px;
      }
      .daychips button {
        display: grid;
        justify-items: center;
        gap: 1px;
        min-width: 48px;
        padding: 5px 4px;
        line-height: 1.15;
      }
      .daychips .dname {
        font-size: 12px;
        font-weight: 400;
      }
      .daychips .dnum {
        font-size: 16px;
        font-weight: 600;
        color: var(--tp-text);
      }
      .daychips button.today .dnum {
        color: var(--tp-accent-ink);
      }
      .daychips button[aria-selected="true"] .dnum,
      .daychips button[aria-selected="true"] .dname {
        color: #fff;
      }
      .range {
        min-width: 150px;
        text-align: center;
        font-weight: 600;
      }
      .today-btn {
        margin-left: 6px;
        background: var(--tp-surface);
        box-shadow: var(--tp-shadow);
      }
      .filters {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 8px 16px;
      }
      .search {
        display: flex;
        align-items: center;
        gap: 6px;
        padding-left: 12px;
        border-radius: 10px;
        background: var(--tp-surface);
        box-shadow: var(--tp-shadow);
        color: var(--tp-muted);
      }
      .search input {
        background: none;
        width: 160px;
        padding-left: 0;
      }
      .search:focus-within {
        outline: 2px solid var(--tp-accent);
      }
      .filters select {
        background: var(--tp-surface);
        box-shadow: var(--tp-shadow);
      }
      .check {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        font-size: 14px;
        cursor: pointer;
      }
      .filter-toggle {
        display: none;
      }

      /* ---- day timeline ---- */
      .row {
        display: grid;
        grid-template-columns: var(--tp-label-width) 1fr;
        align-items: center;
      }
      .ruler-wrap {
        position: sticky;
        top: var(--header-height, 56px);
        z-index: 4; /* above everything in the rows that scroll behind it */
        padding: 0 0 8px;
        margin-bottom: 4px;
        background: var(--tp-bg);
      }
      .label {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 10px 12px 10px 16px;
        min-width: 0;
      }
      .ltext {
        min-width: 0;
      }
      .sunlabel {
        gap: 14px;
        font-size: 13px;
        color: var(--tp-muted);
      }
      .sunlabel > span {
        display: inline-flex;
        align-items: center;
        gap: 4px;
      }
      .sunlabel ha-icon {
        --mdc-icon-size: 18px;
      }
      .track {
        position: relative;
        height: 44px;
        margin-right: 20px;
      }
      /* Drawing a new block: no text selection or callout on a long press. */
      .track,
      .wcol {
        -webkit-user-select: none;
        user-select: none;
        -webkit-touch-callout: none;
      }
      .ghost {
        position: absolute;
        z-index: 3;
        display: flex;
        align-items: center;
        justify-content: center;
        border: 2px dashed var(--tp-accent);
        border-radius: 10px;
        background: color-mix(in srgb, var(--tp-accent) 16%, transparent);
        pointer-events: none;
      }
      .ghost.x {
        top: 4px;
        bottom: 4px;
        min-width: 4px;
      }
      .ghost.y {
        left: 2px;
        right: 2px;
        min-height: 4px;
      }
      .ghost span {
        padding: 2px 6px;
        border-radius: 6px;
        background: var(--tp-surface);
        color: var(--tp-accent-ink);
        font-size: 12px;
        font-weight: 600;
        white-space: nowrap;
      }
      .rail {
        position: absolute;
        left: 0;
        right: 0;
        top: 50%;
        height: 10px;
        margin-top: -5px;
        border-radius: 5px;
        background: var(--tp-track);
      }
      .ruler {
        height: 44px;
        cursor: crosshair;
        border-radius: 8px;
        margin: 6px 20px 6px 0;
      }
      .hour {
        position: absolute;
        bottom: 4px;
        transform: translateX(-50%);
        font-size: 12px;
        color: var(--tp-muted);
      }
      .hour.first {
        transform: none;
      }
      .hour.last {
        transform: translateX(-100%);
      }
      .hour::before {
        content: "";
        position: absolute;
        left: 50%;
        bottom: 17px;
        height: 6px;
        border-left: 1px solid color-mix(in srgb, var(--tp-muted) 50%, transparent);
      }
      .hour.minor::before {
        height: 4px;
      }
      .hour.first::before {
        left: 0;
      }
      .hour.last::before {
        left: 100%;
      }
      .sunmark {
        position: absolute;
        top: 4px;
        transform: translateX(-50%);
        --mdc-icon-size: 16px;
      }
      .nowlabel {
        position: absolute;
        top: 3px;
        transform: translateX(-50%);
        padding: 1px 6px;
        border-radius: 6px;
        background: var(--tp-text);
        color: var(--tp-surface);
        font-size: 11px;
        font-weight: 600;
        z-index: 1;
      }
      .now {
        position: absolute;
        top: 50%;
        width: 4px;
        height: 22px;
        margin: -11px 0 0 -2px;
        border-radius: 2px;
        background: var(--tp-now);
        box-shadow: 0 0 0 2px var(--tp-surface);
        pointer-events: none;
        z-index: 2;
      }
      .group {
        margin: 20px 4px 8px;
        font-size: 15px;
        font-weight: 600;
      }
      .group-card {
        overflow: clip;
      }
      .item {
        cursor: pointer;
      }
      .item:hover {
        background: color-mix(in srgb, var(--tp-text) 2.5%, transparent);
      }
      .item .name {
        font-size: 15px;
        font-weight: 500;
        line-height: 1.3;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .item .sub {
        display: flex;
        align-items: center;
        gap: 6px;
        margin-top: 1px;
        font-size: 13px;
        color: var(--tp-muted);
        white-space: nowrap;
        overflow: hidden;
      }
      .item .sub > span:last-child {
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .item .sub .cond {
        --mdc-icon-size: 14px;
        flex: none;
      }
      .item .sub .clash {
        --mdc-icon-size: 15px;
        flex: none;
        color: #b45309;
      }
      :host([dark]) .item .sub .clash {
        color: #f5b14c;
      }
      .rowline.clickable {
        cursor: pointer;
      }
      .rowline.clickable:hover {
        background: color-mix(in srgb, var(--tp-text) 4%, transparent);
      }
      /* ---- week as a list (phone) ---- */
      .agenda {
        display: grid;
        gap: 10px;
      }
      .aday {
        overflow: hidden;
      }
      .ahead {
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        padding: 12px 12px 8px 16px;
        border: none;
        background: none;
        text-align: left;
        cursor: pointer;
      }
      .adate {
        flex: 1;
        font-weight: 600;
        font-size: 15px;
      }
      .adate::first-letter {
        text-transform: uppercase;
      }
      .aday.today .adate {
        color: var(--tp-accent-ink);
      }
      .badge.today {
        background: color-mix(in srgb, var(--tp-accent) 12%, transparent);
        color: var(--tp-accent-ink);
      }
      .aempty {
        margin: 0;
        padding: 0 16px 14px;
        color: var(--tp-muted);
        font-size: 14px;
      }
      .arow {
        display: flex;
        align-items: center;
        gap: 12px;
        width: 100%;
        min-height: 48px;
        padding: 6px 12px 6px 16px;
        border: none;
        border-top: 1px solid var(--tp-line);
        background: none;
        text-align: left;
        cursor: pointer;
      }
      .atime {
        flex: none;
        width: 92px;
        font-size: 14px;
        color: var(--tp-muted);
      }
      .atext {
        display: grid;
        flex: 1;
        min-width: 0;
      }
      .atext .name {
        font-weight: 500;
        font-size: 15px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .atext .sub {
        font-size: 13px;
        color: var(--tp-muted);
      }
      .arow.off .name {
        color: var(--tp-muted);
      }
      .badge {
        flex: none;
        padding: 0 7px;
        border-radius: 8px;
        font-size: 11px;
        line-height: 18px;
        background: var(--tp-field);
        color: var(--tp-muted);
      }
      .item.off .name {
        color: var(--tp-muted);
      }
      .item.idle .sub {
        font-style: italic;
      }
      .bar {
        position: absolute;
        top: 50%;
        height: 10px;
        margin-top: -5px;
        border-radius: 5px;
        background: var(--c);
        /* Same soft glow as the badges, so blocks lift off the grey track. */
        box-shadow: 0 2px 6px -2px color-mix(in srgb, var(--c) 65%, transparent);
      }
      .bar.cont-l {
        border-top-left-radius: 0;
        border-bottom-left-radius: 0;
      }
      .bar.cont-r {
        border-top-right-radius: 0;
        border-bottom-right-radius: 0;
      }
      .bar.band {
        box-shadow: none;
        background: repeating-linear-gradient(
          90deg,
          color-mix(in srgb, var(--c) 60%, var(--tp-track)) 0 2px,
          var(--tp-track) 2px 6px
        );
      }
      .pt {
        position: absolute;
        top: 50%;
        width: 14px;
        height: 14px;
        margin: -7px 0 0 -7px;
        border-radius: 50%;
        background: var(--c);
        box-shadow:
          0 0 0 3px var(--tp-surface),
          0 3px 8px -1px color-mix(in srgb, var(--c) 70%, transparent);
        z-index: 1;
      }
      :host([dark]) .bar,
      :host([dark]) .bar.band {
        box-shadow: none;
      }
      :host([dark]) .pt:not(.small) {
        box-shadow: 0 0 0 3px var(--tp-surface);
      }
      .pt.small {
        width: 8px;
        height: 8px;
        margin: -4px 0 0 -4px;
        box-shadow: 0 0 0 2px var(--tp-surface);
      }
      .pt-time {
        position: absolute;
        left: 50%;
        bottom: 18px;
        transform: translateX(-50%);
        padding: 1px 5px;
        border-radius: 5px;
        background: var(--tp-text);
        color: var(--tp-surface);
        font-size: 11px;
        white-space: nowrap;
        opacity: 0;
        pointer-events: none;
        transition: opacity 0.1s;
      }
      .item:hover .pt-time,
      .item:focus-visible .pt-time {
        opacity: 1;
      }
      .pad {
        padding: 12px 16px;
        margin: 0;
      }

      /* ---- week view ---- */
      .week {
        overflow: clip;
      }
      .week-head,
      .week-body {
        display: grid;
        grid-template-columns: 44px repeat(7, minmax(0, 1fr));
      }
      .week-head {
        border-bottom: 1px solid var(--tp-line);
      }
      .whead {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 1px;
        padding: 8px 0;
        border: none;
        background: none;
        cursor: pointer;
        font-size: 12px;
        color: var(--tp-muted);
      }
      .whead span + span {
        font-size: 16px;
        font-weight: 600;
        color: var(--tp-text);
      }
      .whead.today span + span {
        color: var(--tp-accent-ink);
      }
      .week-scroll {
        max-height: calc(100vh - 260px);
        min-height: 320px;
        overflow-y: auto;
      }
      .week-body {
        position: relative;
      }
      .hours {
        position: relative;
      }
      .hours span {
        position: absolute;
        right: 6px;
        transform: translateY(-50%);
        font-size: 11px;
        color: var(--tp-muted);
      }
      .wcol {
        position: relative;
        border-left: 1px solid var(--tp-line);
        cursor: crosshair;
      }
      .wcol::before {
        content: "";
        position: absolute;
        inset: 0;
        pointer-events: none;
        background-image: repeating-linear-gradient(
          to bottom,
          transparent 0 calc(${HOUR_PX * 3}px - 1px),
          var(--tp-line) calc(${HOUR_PX * 3}px - 1px) ${HOUR_PX * 3}px
        );
      }
      .wev {
        position: absolute;
        display: flex;
        align-items: flex-start;
        gap: 4px;
        padding: 1px 5px;
        border: none;
        border-radius: 6px;
        cursor: pointer;
        overflow: hidden;
        font-size: 11px;
        line-height: 16px;
        text-align: left;
        box-sizing: border-box;
        z-index: 1;
      }
      .wspan {
        background: color-mix(in srgb, var(--c) 24%, var(--tp-surface));
        border-left: 3px solid var(--c);
        border-radius: 4px;
        color: var(--tp-text);
        flex-direction: column;
        gap: 0;
      }
      .wspan.cont-t {
        border-top-left-radius: 0;
        border-top-right-radius: 0;
      }
      .wspan.cont-b {
        border-bottom-left-radius: 0;
        border-bottom-right-radius: 0;
      }
      .wdot {
        background: color-mix(in srgb, var(--c) 18%, var(--tp-surface));
        border-left: 3px solid var(--c);
        border-radius: 4px;
        color: var(--tp-text);
        align-items: center;
      }
      .wband {
        position: absolute;
        width: 4px;
        padding: 0;
        border: none;
        border-radius: 2px;
        cursor: pointer;
        background: repeating-linear-gradient(
          to bottom,
          color-mix(in srgb, var(--c) 55%, transparent) 0 3px,
          transparent 3px 6px
        );
        z-index: 1;
      }
      .wtime {
        font-weight: 600;
        flex: none;
      }
      .wname {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        min-width: 0;
      }
      .hnow {
        position: absolute;
        left: 0;
        right: 0;
        height: 2px;
        margin-top: -1px;
        background: var(--tp-text);
        opacity: 0.55;
        z-index: 2;
        pointer-events: none;
      }

      /* ---- event driven ---- */
      .events {
        margin-top: 24px;
      }
      .events summary {
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 4px 4px 8px;
        cursor: pointer;
        font-size: 15px;
        font-weight: 600;
        list-style: none;
      }
      .events summary::-webkit-details-marker {
        display: none;
      }
      .events summary ha-icon {
        color: var(--tp-muted);
        transition: transform 0.15s;
      }
      .events[open] summary ha-icon {
        transform: rotate(180deg);
      }
      .events .hint {
        margin: 0 4px 10px;
        font-size: 13px;
      }
      .evrow {
        display: flex;
        align-items: center;
        gap: 12px;
        width: 100%;
        padding: 10px 12px 10px 16px;
        border: none;
        background: none;
        text-align: left;
        cursor: pointer;
      }
      .evrow:hover {
        background: color-mix(in srgb, var(--tp-text) 2.5%, transparent);
      }
      .evtext {
        display: grid;
        flex: 1;
        min-width: 0;
      }
      .evtext .name {
        font-weight: 500;
        font-size: 15px;
      }
      .evtext .muted {
        font-size: 13px;
      }
      .evrow.off .name {
        color: var(--tp-muted);
      }
      .chev {
        color: var(--tp-muted);
      }

      /* ---- detail ---- */
      .mini {
        padding: 10px 16px 10px;
      }
      .mini .track {
        margin: 0;
        height: 30px;
      }
      .mini-hours {
        display: flex;
        justify-content: space-between;
        font-size: 12px;
        color: var(--tp-muted);
      }
      .detail .pre {
        white-space: pre-line;
      }
      .detail .rowline ha-icon {
        color: var(--tp-muted);
      }
      .detail .rowline .cat ha-icon {
        color: var(--on, #fff);
      }
      .lastrun {
        margin-top: 16px;
      }
      /* Stays in view until answered, wherever the timeline is scrolled. */
      .note.offer {
        position: fixed;
        z-index: 6;
        left: 50%;
        bottom: calc(16px + env(safe-area-inset-bottom));
        transform: translateX(-50%);
        width: min(560px, calc(100% - 32px));
        display: grid;
        gap: 10px;
        margin: 0;
        padding: 14px 16px;
        box-shadow: 0 8px 28px rgba(0, 0, 0, 0.18);
      }
      .runmark {
        position: absolute;
        top: calc(50% + 9px);
        width: 8px;
        height: 8px;
        margin-left: -4px;
        border-radius: 50%;
        z-index: 2;
        pointer-events: auto;
      }
      .runmark.ok {
        background: var(--tp-on);
      }
      .runmark.miss {
        background: var(--tp-surface);
        box-shadow: inset 0 0 0 2px #d9483b;
      }
      .runmark.static {
        position: static;
        flex: none;
        margin: 0 4px;
      }
      .stepmark {
        position: absolute;
        top: 50%;
        width: 4px;
        height: 16px;
        margin-left: -2px;
        transform: translateY(-50%);
        border-radius: 2px;
        background: var(--tp-surface);
        box-shadow: 0 0 0 1.5px var(--c);
        z-index: 1;
        pointer-events: none;
      }
      .stepline {
        margin-top: 10px;
        padding-top: 10px;
        border-top: 1px dashed var(--tp-line);
      }
      .bar.paused,
      .pt.paused {
        opacity: 0.35;
        background-image: repeating-linear-gradient(
          135deg,
          transparent 0 4px,
          color-mix(in srgb, var(--tp-surface) 70%, transparent) 4px 7px
        );
      }
      .badge.paused {
        background: color-mix(in srgb, #00a685 16%, transparent);
        color: #076450;
      }
      :host([dark]) .badge.paused {
        color: #81e0c3;
      }
      .sub2 {
        display: block;
        margin-top: 2px;
        font-size: 13px;
        color: var(--tp-muted);
      }
      .settingsbtn {
        color: var(--tp-muted);
      }
      .pausebtn {
        display: inline-flex;
        align-items: center;
        gap: 6px;
      }
      .pauserow {
        width: 100%;
        border: none;
        background: none;
        font: inherit;
        color: inherit;
        text-align: left;
      }
      .note.vacation {
        display: flex;
        align-items: center;
        gap: 10px;
        width: 100%;
        margin: 0 0 12px;
        padding: 12px 16px;
        border: none;
        font: inherit;
        text-align: left;
        color: inherit;
        cursor: pointer;
        background: color-mix(in srgb, #00a685 12%, var(--tp-surface));
      }
      .note.offer .actions {
        display: flex;
        gap: 8px;
        justify-content: flex-end;
      }
      .note.problems ul {
        margin: 6px 0 0;
        padding-left: 18px;
      }
      .note.truncated {
        margin: 0 0 12px;
      }
      .note.reset {
        display: grid;
        gap: 10px;
        justify-items: start;
      }
      .note {
        margin: 16px 0 0;
        padding: 12px 14px;
        border-radius: 12px;
        background: color-mix(in srgb, #f8cc2f 20%, var(--tp-surface));
        font-size: 14px;
      }

      /* ---- states ---- */
      .state-msg {
        display: grid;
        justify-items: center;
        gap: 10px;
        padding: 48px 16px;
        text-align: center;
      }
      .state-msg p {
        margin: 0;
        max-width: 46ch;
      }
      .state-msg .strong {
        font-weight: 600;
      }
      .cat.big {
        width: 56px;
        height: 56px;
      }
      .cat.big ha-icon {
        --mdc-icon-size: 30px;
      }
      .spinner {
        width: 28px;
        height: 28px;
        border-radius: 50%;
        border: 3px solid var(--tp-track);
        border-top-color: var(--tp-accent);
        animation: spin 0.8s linear infinite;
      }
      @keyframes spin {
        to {
          transform: rotate(360deg);
        }
      }
      .toast {
        position: fixed;
        left: 50%;
        bottom: calc(24px + env(safe-area-inset-bottom));
        transform: translateX(-50%);
        z-index: 20;
        max-width: calc(100vw - 32px);
        padding: 12px 18px;
        border-radius: 12px;
        background: #1c1c1c;
        color: #fff;
        font-size: 14px;
        box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25);
      }

      /* ---- narrow screens: one Homey-style card row per automation ---- */
      @media (max-width: 720px) {
        .toolbar .new span {
          display: none;
        }
        .toolbar .new {
          padding: 0 10px;
        }
        .content {
          padding: 10px 10px 96px;
        }
        .controls {
          flex-direction: column;
          align-items: stretch;
        }
        .weeknav {
          justify-content: space-between;
        }
        .weeknav .icon-btn {
          width: 32px;
        }
        .daychips {
          flex: 1;
          justify-content: space-between;
        }
        .daychips button {
          min-width: 0;
          flex: 1;
          padding: 5px 0;
        }
        .today-icon {
          color: var(--tp-accent-ink);
        }
        .search {
          flex: 1;
        }
        .search input {
          width: 100%;
        }
        .filter-toggle {
          display: inline-grid;
          color: var(--tp-muted);
        }
        .filter-toggle[aria-expanded="true"] {
          color: var(--tp-accent-ink);
        }
        .pausebtn {
          padding: 8px;
        }
        .pauselabel {
          display: none;
        }
        .filters > select,
        .filters > .check {
          display: none;
        }
        .filters.open > select,
        .filters.open > .check {
          display: inline-flex;
        }
        .filters.open > select {
          flex: 1 1 100%;
        }
        .row {
          grid-template-columns: 1fr;
        }
        .label {
          padding: 12px 14px 0;
        }
        .track {
          margin: 0 14px 6px;
          height: 32px;
        }
        .ruler-row .label {
          padding: 8px 14px 0;
        }
        .ruler {
          margin: 0 14px 6px;
          height: 40px;
        }
        .week-head,
        .week-body {
          grid-template-columns: 30px repeat(7, minmax(0, 1fr));
        }
        .wname,
        .wspan .wtime {
          display: none;
        }
        .wdot .wtime {
          font-size: 0;
        }
        .wev {
          padding: 0;
        }
        .hours span {
          right: 3px;
          font-size: 10px;
        }
      }
    `,
  ];
}

if (!customElements.get("hometable-panel")) {
  customElements.define("hometable-panel", HometablePanel);
}
