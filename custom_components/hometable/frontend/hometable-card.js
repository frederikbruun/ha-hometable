// The Hometable dashboard card: how far into the day we are, what is running,
// and what happens next. It works for every user, admin or not; the server
// decides how much it may show.

import { LitElement, html, css, nothing } from "./lit.js";
import { COLORS, categoryForDomain, catStyle, entityName, usesAmPm } from "./format.js";

const STRINGS = {
  da: {
    title: "I dag",
    runningNow: "Kører nu",
    comingUp: "Om lidt",
    nothingLeft: "Intet planlagt resten af dagen.",
    until: (t) => `til ${t}`,
    at: (t) => `kl. ${t}`,
    tomorrowAt: (t) => `i morgen kl. ${t}`,
    now: "nu",
    inMin: (n) => `om ${n} min`,
    inHours: (h, m) => (m ? `om ${h} t ${m} min` : `om ${h} t`),
    phase: { start: "starter", end: "slutter", step: "skifter", point: "" },
    percent: (n) => `${n} %`,
    on: "tænd",
    off: "sluk",
    open: "åbn",
    close: "luk",
    activate: "aktivér",
    loadError: "Hometable kunne ikke hente dagens tidsplaner.",
    notSetUp: "Hometable er ikke sat op endnu.",
    starting: "Home Assistant starter …",
    // editor
    fTitle: "Titel",
    fAreas: "Kun disse områder",
    fEntities: "Kun disse automationer",
    fCount: "Antal kommende hændelser",
    fTimeline: "Vis dagens tidslinje",
    fRunning: "Vis det, der kører nu",
    description: "Hvor langt dagen er, og hvad dine tidsplaner gør om lidt.",
  },
  en: {
    title: "Today",
    runningNow: "Running now",
    comingUp: "Coming up",
    nothingLeft: "Nothing more planned today.",
    until: (t) => `until ${t}`,
    at: (t) => `at ${t}`,
    tomorrowAt: (t) => `tomorrow at ${t}`,
    now: "now",
    inMin: (n) => `in ${n} min`,
    inHours: (h, m) => (m ? `in ${h} h ${m} min` : `in ${h} h`),
    phase: { start: "starts", end: "ends", step: "changes", point: "" },
    percent: (n) => `${n}%`,
    on: "on",
    off: "off",
    open: "open",
    close: "close",
    activate: "activate",
    loadError: "Hometable couldn't load today's schedules.",
    notSetUp: "Hometable isn't set up yet.",
    starting: "Home Assistant is starting …",
    fTitle: "Title",
    fAreas: "Only these areas",
    fEntities: "Only these automations",
    fCount: "Number of upcoming events",
    fTimeline: "Show today's timeline",
    fRunning: "Show what's running now",
    description: "How far into the day you are, and what your schedules do next.",
  },
};

function strings(hass) {
  return (hass?.language || "en").startsWith("da") ? STRINGS.da : STRINGS.en;
}

function colorFor(domain) {
  if (domain === "schedule") return COLORS.slate;
  return categoryForDomain(domain).color;
}

function iconFor(event) {
  if (event.icon) return event.icon;
  if (event.domain === "schedule") return "mdi:calendar-range";
  return categoryForDomain(event.domain).icon;
}

const REFRESH_MS = 120000;
const TICK_MS = 30000;

class HometableCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _data: { state: true },
    _error: { state: true },
    _tick: { state: true },
  };

  static getConfigElement() {
    return document.createElement("hometable-card-editor");
  }

  static getStubConfig() {
    return { count: 4, show_timeline: true, show_running: true };
  }

  setConfig(config) {
    this._config = { count: 4, show_timeline: true, show_running: true, ...config };
    this._data = undefined;
    this._fetched = 0;
    this._seq = (this._seq || 0) + 1; // an answer to the old settings is no longer wanted
  }

  getCardSize() {
    return 2 + Math.ceil((this._config?.count || 4) / 2);
  }

  connectedCallback() {
    super.connectedCallback();
    this._onTick = () => {
      this._tick = Date.now();
      if (this._error || Date.now() - this._fetched > REFRESH_MS || this._dayChanged()) this._fetch();
    };
    this._onVisible = () => document.visibilityState === "visible" && this._onTick();
    this._timer = setInterval(this._onTick, TICK_MS);
    document.addEventListener("visibilitychange", this._onVisible);
    if (this._fetched) this._onTick(); // back on screen, perhaps after a long time
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearInterval(this._timer);
    clearTimeout(this._soon);
    document.removeEventListener("visibilitychange", this._onVisible);
  }

  // Home Assistant sends a new hass object on every state change in the house. The
  // card is drawn from its own data, so it only acts on the few that matter to it.
  shouldUpdate(changed) {
    const old = changed.get("hass");
    if (!old || !this.hass) return true;
    const back = old.connected !== this.hass.connected || old.config?.state !== this.hass.config?.state;
    const switched = (this._automations || []).some((id) => old.states[id]?.state !== this.hass.states[id]?.state);
    if (back || switched) {
      // A vacation switches many automations at once, so wait until they are done.
      clearTimeout(this._soon);
      this._soon = setTimeout(() => this._fetch(), back ? 0 : 500);
    }
    return changed.size > 1 || back || old.locale !== this.hass.locale;
  }

  updated() {
    if (this.hass && !this._fetched) this._fetch();
  }

  _dayChanged() {
    return this._data && this._data.date !== this._today();
  }

  _today() {
    return new Date().toLocaleDateString("sv-SE", { timeZone: this.hass?.config?.time_zone });
  }

  async _fetch() {
    // While the connection is down, what is on the card is the best there is.
    if (!this.hass?.connected) return;
    const seq = (this._seq = (this._seq || 0) + 1);
    this._fetched = Date.now();
    this._automations = Object.keys(this.hass.states).filter((id) => id.startsWith("automation."));
    const msg = { type: "hometable/card" };
    if (this._config.areas?.length) msg.areas = this._config.areas;
    if (this._config.entities?.length) msg.keys = this._config.entities;
    try {
      const data = await this.hass.callWS(msg);
      if (seq !== this._seq) return;
      this._data = data;
      this._error = undefined;
    } catch (err) {
      if (seq !== this._seq) return;
      this._error = err?.code === "unknown_command" ? "notSetUp" : "loadError";
    }
  }

  _clock(moment) {
    const ampm = usesAmPm(this.hass.locale);
    const locale = ampm ? "en-US" : this.hass.language?.startsWith("da") ? "da-DK" : "en-GB";
    return new Date(moment).toLocaleTimeString(locale, {
      timeZone: this.hass.config.time_zone,
      hour: ampm ? "numeric" : "2-digit",
      minute: "2-digit",
    });
  }

  _isToday(iso) {
    return new Date(iso).toLocaleDateString("sv-SE", { timeZone: this.hass.config.time_zone }) === this._data.date;
  }

  _countdown(iso) {
    const s = strings(this.hass);
    const minutes = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
    if (minutes <= 0) return s.now;
    if (minutes < 60) return s.inMin(minutes);
    if (!this._isToday(iso)) return s.tomorrowAt(this._clock(iso));
    return s.inHours(Math.floor(minutes / 60), minutes % 60);
  }

  /** "Stuelampe tænd 60 %, Gardin luk" from what an event does. */
  _does(event) {
    const s = strings(this.hass);
    return (event.does || [])
      .map((d) => {
        if (d.action && typeof d.action === "object") {
          const a = d.action;
          const word =
            a.type === "on" && a.brightness ? `${s.on} ${s.percent(a.brightness)}`
            : a.type === "position" ? s.percent(a.position)
            : a.type === "temperature" ? `${a.temperature}°`
            : s[a.type] || "";
          return `${entityName(this.hass, d.entity_id)} ${word}`.trim();
        }
        const verb = (d.action || "").split(".")[1] || "";
        const word = verb === "turn_on" ? s.on : verb === "turn_off" ? s.off : verb.replace(/_/g, " ");
        const names = [...(d.entity_ids || []).map((e) => entityName(this.hass, e)), ...(d.names || [])].join(", ");
        return `${names} ${word}`.trim();
      })
      .filter(Boolean)
      .join(", ");
  }

  _nowMinute() {
    const parts = new Date().toLocaleTimeString("en-GB", { timeZone: this.hass.config.time_zone, hour12: false }).split(":");
    return Number(parts[0]) * 60 + Number(parts[1]);
  }

  _renderTimeline() {
    const d = this._data;
    const pct = (m) => `${(Math.max(0, Math.min(1440, m)) / 1440) * 100}%`;
    const minutes = (hhmm) => (hhmm ? Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5)) : null);
    const sr = minutes(d.sun?.sunrise);
    const ss = minutes(d.sun?.sunset);
    const style = sr != null && ss != null ? `--sr:${pct(sr)};--ss:${pct(ss)}` : "";
    const now = this._nowMinute();
    const hours = usesAmPm(this.hass.locale) ? ["12 AM", "6 AM", "12 PM", "6 PM", "12 AM"] : ["00", "06", "12", "18", "24"];
    return html`<div class="day" style=${style} aria-hidden="true">
        <div class="track">
          ${d.items.flatMap((item) =>
            item.spans.map((span) =>
              span.end_min != null
                ? html`<span class="span" style="left:${pct(span.start_min)};width:${((span.end_min - span.start_min) / 1440) * 100}%;--c:${colorFor(item.domain)}"></span>`
                : html`<span class="dot" style="left:${pct(span.start_min)};--c:${colorFor(item.domain)}"></span>`
            )
          )}
          <span class="past" style="width:${pct(now)}"></span>
          <span class="now" style="left:${pct(now)}"></span>
        </div>
        <div class="hours">${hours.map((hour) => html`<span>${hour}</span>`)}</div>
      </div>`;
  }

  _renderEvent(event, running = false) {
    const s = strings(this.hass);
    const color = colorFor(event.domain);
    const phase = s.phase[event.phase] || "";
    const when = running ? s.until(this._clock(event.until)) : `${phase ? `${phase} ` : ""}${s.at(this._clock(event.at))}`;
    const does = this._data.details ? this._does(event) : "";
    return html`<li class="event">
      <span class="badge" style=${catStyle(color)}><ha-icon .icon=${iconFor(event)}></ha-icon></span>
      <span class="text">
        <span class="name">${event.name}</span>
        <span class="sub">${when}${does ? html` · ${does}` : nothing}</span>
      </span>
      ${running ? nothing : html`<span class="count">${this._countdown(event.at)}</span>`}
    </li>`;
  }

  render() {
    if (!this._config || !this.hass) return nothing;
    const s = strings(this.hass);
    const d = this._data;
    const title = this._config.title ?? s.title;
    const problem = this._error && (this.hass.config.state === "RUNNING" ? s[this._error] : s.starting);
    return html`<ha-card>
      <div class="head">
        <span class="title">${title}</span>
        <span class="clock">${this._clock(Date.now())}</span>
      </div>
      ${problem ? html`<p class="empty" role="status">${problem}</p>` : nothing}
      ${d && !problem
        ? html`
            ${this._config.show_timeline ? this._renderTimeline() : nothing}
            ${this._config.show_running && d.running.length
              ? html`<div class="section">${s.runningNow}</div>
                  <ul>${d.running.map((e) => this._renderEvent(e, true))}</ul>`
              : nothing}
            <div class="section">${s.comingUp}</div>
            ${d.events.length
              ? html`<ul>${d.events.slice(0, this._config.count).map((e) => this._renderEvent(e))}</ul>`
              : html`<p class="empty">${s.nothingLeft}</p>`}
          `
        : nothing}
    </ha-card>`;
  }

  static styles = css`
    ha-card {
      padding: 16px;
    }
    .head {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      margin-bottom: 12px;
    }
    .title {
      font-size: 18px;
      font-weight: 600;
    }
    .clock {
      font-variant-numeric: tabular-nums;
      color: var(--secondary-text-color);
    }
    .day {
      margin-bottom: 8px;
    }
    .track {
      position: relative;
      height: 14px;
      border-radius: 7px;
      overflow: hidden;
      background: linear-gradient(
        to right,
        color-mix(in srgb, var(--primary-text-color) 9%, transparent) var(--sr, 25%),
        color-mix(in srgb, #f8cc2f 22%, transparent) var(--sr, 25%) var(--ss, 75%),
        color-mix(in srgb, var(--primary-text-color) 9%, transparent) var(--ss, 75%)
      );
    }
    .span {
      position: absolute;
      top: 3px;
      bottom: 3px;
      min-width: 3px;
      border-radius: 4px;
      background: var(--c);
      opacity: 0.85;
    }
    .dot {
      position: absolute;
      top: 3px;
      width: 8px;
      height: 8px;
      margin-left: -4px;
      border-radius: 50%;
      background: var(--c);
    }
    .past {
      position: absolute;
      left: 0;
      top: 0;
      bottom: 0;
      background: color-mix(in srgb, var(--card-background-color, #fff) 45%, transparent);
    }
    .now {
      position: absolute;
      top: 0;
      bottom: 0;
      width: 2px;
      margin-left: -1px;
      background: var(--primary-text-color);
    }
    .hours {
      display: flex;
      justify-content: space-between;
      margin-top: 4px;
      font-size: 11px;
      color: var(--secondary-text-color);
      font-variant-numeric: tabular-nums;
    }
    .section {
      margin: 14px 0 6px;
      font-size: 13px;
      font-weight: 600;
      color: var(--secondary-text-color);
    }
    ul {
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .event {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 6px 0;
    }
    .badge {
      flex: none;
      display: grid;
      place-items: center;
      width: 32px;
      height: 32px;
      border-radius: 50%;
      background: var(--c);
      color: var(--on, #fff);
      --mdc-icon-size: 18px;
      /* A soft glow in the badge's own color, kept faint so it suits dark themes too. */
      box-shadow: 0 2px 8px -3px color-mix(in srgb, var(--c) 60%, transparent);
    }
    .text {
      flex: 1;
      min-width: 0;
      display: grid;
    }
    .name {
      font-weight: 500;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .sub {
      font-size: 13px;
      color: var(--secondary-text-color);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .count {
      flex: none;
      font-size: 13px;
      font-variant-numeric: tabular-nums;
      /* The theme's color, darkened (or lightened, in dark themes) enough to read. */
      color: color-mix(in srgb, var(--primary-color) 65%, var(--primary-text-color));
    }
    .empty {
      margin: 4px 0 0;
      color: var(--secondary-text-color);
    }
  `;
}

class HometableCardEditor extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
  };

  setConfig(config) {
    this._config = config;
  }

  _schema() {
    return [
      { name: "title", selector: { text: {} } },
      { name: "areas", selector: { area: { multiple: true } } },
      { name: "entities", selector: { entity: { multiple: true, filter: [{ domain: "automation" }, { domain: "schedule" }] } } },
      { name: "count", selector: { number: { min: 1, max: 10, mode: "box" } } },
      { name: "show_timeline", selector: { boolean: {} } },
      { name: "show_running", selector: { boolean: {} } },
    ];
  }

  render() {
    if (!this.hass || !this._config) return nothing;
    const s = strings(this.hass);
    const labels = {
      title: s.fTitle,
      areas: s.fAreas,
      entities: s.fEntities,
      count: s.fCount,
      show_timeline: s.fTimeline,
      show_running: s.fRunning,
    };
    return html`<ha-form
      .hass=${this.hass}
      .data=${this._config}
      .schema=${this._schema()}
      .computeLabel=${(field) => labels[field.name] || field.name}
      @value-changed=${(ev) => {
        this._config = ev.detail.value;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
      }}
    ></ha-form>`;
  }
}

if (!customElements.get("hometable-card")) {
  customElements.define("hometable-card", HometableCard);
  customElements.define("hometable-card-editor", HometableCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "hometable-card",
    name: "Hometable",
    description: strings({ language: navigator.language }).description,
    preview: true,
    documentationURL: "https://github.com/frederikbruun/ha-hometable",
  });
}
