// Homey-style schedule editor. Saves through the backend's hometable/build
// command and Home Assistant's own automation config API.
import { LitElement, html, css, nothing } from "./lit.js";
import { tokens, daylight, sheet } from "./styles.js";
import {
  categoryForDomain,
  clock,
  clockAt,
  entityName,
  formatSun,
  hhmmToMinutes,
  hourMark,
  minutesToHHMM,
  COLORS,
  SUN_COLORS,
  WEEKDAY_KEYS,
  catStyle,
  formatConflict,
  formatModelPoint,
} from "./format.js";

// Mirrors DOMAIN_ACTIONS in schedule_model.py.
const DOMAIN_ACTIONS = {
  light: ["on", "off", "none"],
  switch: ["on", "off", "none"],
  fan: ["on", "off", "none"],
  input_boolean: ["on", "off", "none"],
  media_player: ["on", "off", "none"],
  cover: ["close", "open", "position", "none"],
  climate: ["temperature", "off", "none"],
  scene: ["activate", "none"],
  script: ["activate", "none"],
};
const ACTION_LABEL = {
  on: "actOn",
  off: "actOff",
  open: "actOpen",
  close: "actClose",
  position: "actPosition",
  temperature: "actTemperature",
  activate: "actActivate",
  none: "actNone",
};
// Matches MAX_STEPS in const.py.
const MAX_STEPS = 6;
const BRIGHTNESS_COLOR = COLORS.yellow;

const domainOf = (entityId) => entityId.split(".")[0];

function defaultAction(domain, phase, fahrenheit) {
  if (phase === "start") {
    if (domain === "light") return { type: "on", brightness: 100 };
    if (domain === "climate") return { type: "temperature", temperature: fahrenheit ? 70 : 21 };
    if (domain === "cover") return { type: "close" };
    if (domain === "scene" || domain === "script") return { type: "activate" };
    return { type: "on" };
  }
  // The default state between events: lights and plugs off, covers open.
  if (domain === "cover") return { type: "open" };
  if (domain === "climate") return { type: "temperature", temperature: fahrenheit ? 64 : 18 };
  if (domain === "scene" || domain === "script") return { type: "none" };
  return { type: "off" };
}

function actionFor(type, domain, fahrenheit) {
  if (type === "on") return domain === "light" ? { type, brightness: 100 } : { type };
  if (type === "position") return { type, position: 50 };
  if (type === "temperature") return { type, temperature: fahrenheit ? 70 : 21 };
  return { type };
}

function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function rgbToHex(rgb) {
  return `#${rgb.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

const CONDITION_LOOK = {
  someone_home: { color: COLORS.green, icon: "mdi:home" },
  nobody_home: { color: COLORS.green, icon: "mdi:home-export-outline" },
  state: { color: COLORS.blue, icon: "mdi:toggle-switch-outline" },
  below: { color: COLORS.orange, icon: "mdi:thermometer-low" },
  above: { color: COLORS.orange, icon: "mdi:thermometer-high" },
};

class HometableEditor extends LitElement {
  static properties = {
    hass: { attribute: false },
    L: { attribute: false },
    model: { attribute: false },
    date: {},
    sun: { attribute: false },
    _m: { state: true },
    _hasEnd: { state: true },
    _picking: { state: true },
    _query: { state: true },
    _saving: { state: true },
    _error: { state: true },
    _confirmDelete: { state: true },
    _dirs: { state: true },
    active: { type: Boolean },
    fingerprint: { type: String },
    notes: { attribute: false },
    exclude: { attribute: false },
    _stale: { state: true },
    _resetOnDelete: { state: true },
    _confirmDiscard: { state: true },
    _conflicts: { state: true },
  };

  willUpdate(changed) {
    if (changed.has("model") && this.model) {
      const m = structuredClone(this.model);
      delete m.overnight;
      delete m.step_shifts;
      m.conditions = m.conditions || [];
      m.targets = m.targets || [];
      m.steps = m.steps || [];
      this._hasEnd = Boolean(m.end);
      // Before/after lives apart from the minutes, so "before" survives a 0.
      this._dirs = {
        start: (m.start?.offset || 0) < 0 ? "before" : "after",
        end: (m.end?.offset || 0) < 0 ? "before" : "after",
      };
      this._initial = JSON.stringify(m);
      this._lastEnd = m.end || { type: "time", time: "22:00" };
      this._m = m;
      this._picking = !m.targets.length;
      this._query = "";
      this._stale = null;
      this._resetOnDelete = true;
      this._confirmDiscard = false;
      this._conflicts = null;
      this._conflictsSeen = false;
    }
  }

  firstUpdated() {
    // Not on a phone, where the keyboard would cover the schedule just drawn.
    const mouse = window.matchMedia("(pointer: fine)").matches;
    if (!this._m.id && mouse) this.renderRoot.querySelector("#tp-name")?.focus();
  }

  get t() {
    return this.L.t;
  }

  get _fahrenheit() {
    return this.hass?.config?.unit_system?.temperature === "°F";
  }

  get dirty() {
    return this._m ? JSON.stringify(this._m) !== this._initial : false;
  }

  _edit(fn) {
    const copy = structuredClone(this._m);
    fn(copy);
    this._m = copy;
    this._error = undefined;
    // A changed schedule may clash differently, so check again on the next save.
    this._conflicts = null;
    this._conflictsSeen = false;
  }

  _close() {
    this.dispatchEvent(new CustomEvent("editor-close"));
  }

  /** Close, but ask first if there are unsaved changes. Used by X, Cancel, the scrim and Escape. */
  requestClose({ escape = false } = {}) {
    if (this._saving) return;
    if (this._confirmDiscard) {
      // Only the explicit button discards; Escape on the prompt means "keep editing".
      if (escape) this._confirmDiscard = false;
      return;
    }
    if (!this.dirty) {
      this._close();
      return;
    }
    this._confirmDelete = false;
    this._stale = null;
    this._confirmDiscard = true;
    this.updateComplete.then(() => this.renderRoot.querySelector(".discard-keep")?.focus());
  }

  // --------------------------------------------------------------- render

  render() {
    if (!this._m) return nothing;
    const t = this.t;
    const m = this._m;
    return html`
      <div class="scrim" @click=${(ev) => ev.target === ev.currentTarget && this.requestClose()}>
        <section class="sheet wide" role="dialog" aria-modal="true" aria-labelledby="ed-title" tabindex="-1">
          <header class="sheet-head">
            <h2 id="ed-title">${m.id ? t.editorEdit : t.editorNew}</h2>
            <button class="icon-btn" aria-label=${t.close} @click=${() => this.requestClose()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </header>
          <div class="sheet-body">
            ${this.notes?.length
              ? html`<div class="card notes" role="note">
                  <strong>${t.convertedNotes}</strong>
                  <ul>${this.notes.map((note) => html`<li>${note}</li>`)}</ul>
                </div>`
              : nothing}
            <div class="card namecard">
              <label class="sr" for="tp-name">${t.name}</label>
              <input
                id="tp-name"
                maxlength="100"
                placeholder=${t.namePlaceholder}
                .value=${m.name}
                @input=${(ev) => this._edit((c) => (c.name = ev.target.value))}
              />
            </div>

            ${this._renderPreview()}

            <h3 class="section-title">${t.repeat}</h3>
            <div class="card pad">
              <div class="seg days" role="group" aria-label=${t.repeat}>
                ${WEEKDAY_KEYS.map(
                  (key, i) => html`<button
                    aria-pressed=${m.days.includes(key)}
                    @click=${() =>
                      this._edit((c) => {
                        c.days = c.days.includes(key) ? c.days.filter((d) => d !== key) : [...c.days, key];
                        c.days.sort((a, b) => WEEKDAY_KEYS.indexOf(a) - WEEKDAY_KEYS.indexOf(b));
                      })}
                  >
                    ${this.L.days.short[i]}
                  </button>`
                )}
              </div>
              <div class="presets">
                ${[
                  [t.weekdays, WEEKDAY_KEYS.slice(0, 5)],
                  [t.weekend, WEEKDAY_KEYS.slice(5)],
                  [t.everyDay, WEEKDAY_KEYS],
                ].map(
                  ([label, days]) => html`<button
                    class="preset"
                    aria-pressed=${m.days.length === days.length && days.every((d) => m.days.includes(d))}
                    @click=${() => this._edit((c) => (c.days = [...days]))}
                  >
                    ${label}
                  </button>`
                )}
              </div>
            </div>

            <h3 class="section-title">${t.start}</h3>
            ${this._renderPoint("start")}

            <h3 class="section-title">${t.end}</h3>
            <div class="card rows">
              <div class="rowline">
                <span class="grow">${t.hasEnd}</span>
                <button
                  class="switch"
                  role="switch"
                  aria-checked=${this._hasEnd}
                  aria-label=${t.hasEnd}
                  @click=${() => {
                    this._hasEnd = !this._hasEnd;
                    this._edit((c) => {
                      if (this._hasEnd) c.end = c.end || this._lastEnd;
                      else {
                        this._lastEnd = c.end || this._lastEnd;
                        c.end = null;
                      }
                    });
                  }}
                ></button>
              </div>
            </div>
            ${this._hasEnd && m.end ? html`<div class="gap">${this._renderPoint("end")}</div>` : nothing}
            ${this._hasEnd ? this._renderSteps() : nothing}

            <h3 class="section-title">${t.devices}<span class="hint">${t.devicesHint}</span></h3>
            ${m.targets.map((target, index) => this._renderTarget(target, index))}
            ${this._picking
              ? this._renderPicker()
              : html`<button class="card addrow" @click=${() => (this._picking = true)}>
                  <span class="cat small plus"><ha-icon icon="mdi:plus"></ha-icon></span>${t.addDevice}
                </button>`}

            <h3 class="section-title">${t.conditions}<span class="hint">${t.conditionsHint}</span></h3>
            <div class="card rows">
              ${m.conditions.map((cond, index) => this._renderCondition(cond, index))}
              <label class="rowline addcond">
                <span class="cat small plus"><ha-icon icon="mdi:plus"></ha-icon></span>
                <select
                  class="grow"
                  aria-label=${t.addCondition}
                  @change=${(ev) => {
                    const type = ev.target.value;
                    ev.target.value = "";
                    if (!type) return;
                    this._edit((c) => {
                      const cond = { type };
                      if (type === "state") Object.assign(cond, { entity_id: "", state: "on" });
                      if (type === "below" || type === "above") Object.assign(cond, { entity_id: "", value: 16 });
                      c.conditions.push(cond);
                    });
                  }}
                >
                  <option value="">${t.addCondition}</option>
                  <option value="someone_home">${t.condSomeoneHome}</option>
                  <option value="nobody_home">${t.condNobodyHome}</option>
                  <option value="state">${t.condState}</option>
                  <option value="below">${t.condBelow}</option>
                  <option value="above">${t.condAbove}</option>
                </select>
              </label>
              ${m.conditions.length && this._hasEnd
                ? html`<div class="rowline endcond">
                    <span class="grow">
                      ${t.endConditions}
                      <span class="sub">${m.end_conditions ? t.endConditionsOn : t.endConditionsOff}</span>
                    </span>
                    <button
                      class="switch"
                      role="switch"
                      aria-checked=${!!m.end_conditions}
                      aria-label=${t.endConditions}
                      @click=${() => this._edit((c) => (c.end_conditions = !c.end_conditions))}
                    ></button>
                  </div>`
                : nothing}
            </div>
            ${m.conditions.some((c) => "entity_id" in c)
              ? html`<datalist id="tp-entities">
                  ${this._entityOptions().map(([id, name]) => html`<option value=${id}>${name}</option>`)}
                </datalist>`
              : nothing}

            ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : nothing}
          </div>
          <footer class="sheet-foot">
            ${this._conflicts?.length && !this._confirmDiscard
              ? html`<div class="confirm conflicts" role="alert">
                    <span>${t.conflictWarn(this._conflicts.length)}</span>
                    <ul>
                      ${this._conflicts.slice(0, 3).map((c) => html`<li>${formatConflict(c, this.hass, this.L)}</li>`)}
                    </ul>
                  </div>
                  <button class="btn" @click=${() => {
                    this._conflicts = null;
                    this._conflictsSeen = false;
                  }}>${t.goBack}</button>
                  <button class="btn primary" ?disabled=${this._saving} @click=${this._save}>${t.saveAnyway}</button>`
              : this._confirmDiscard
              ? html`<span class="confirm" role="alert">${t.discardQuestion}</span>
                  <button class="btn danger" @click=${() => this._close()}>${t.discard}</button>
                  <button class="btn primary discard-keep" @click=${() => (this._confirmDiscard = false)}>${t.keepEditing}</button>`
              : this._stale
              ? html`<span class="confirm">${t.staleQuestion(this._stale.stale_entities.length)}</span>
                  <button class="btn" ?disabled=${this._saving} @click=${() => this._commit(this._stale, false)}>${t.leaveAsIs(this._stale.stale_entities.length)}</button>
                  <button class="btn primary" ?disabled=${this._saving} @click=${() => this._commit(this._stale, true)}>${t.resetNow}</button>`
              : this._renderFooter()}
          </footer>
        </section>
      </div>
    `;
  }

  _renderFooter() {
    const t = this.t;
    const m = this._m;
    return html`
            ${m.id
              ? this._confirmDelete
                ? html`<span class="confirm">${t.confirmDelete}</span>
                    ${this.active
                      ? html`<label class="confirm check">
                          <input type="checkbox" .checked=${this._resetOnDelete} @change=${(ev) => (this._resetOnDelete = ev.target.checked)} />
                          ${t.resetOnDelete}
                        </label>`
                      : nothing}
                    <button class="btn danger solid" ?disabled=${this._saving} @click=${this._delete}>${t.delete}</button>
                    <button class="btn" @click=${() => (this._confirmDelete = false)}>${t.cancel}</button>`
                : html`<button class="btn danger" @click=${() => (this._confirmDelete = true)}>
                    <ha-icon icon="mdi:delete-outline"></ha-icon>${t.delete}
                  </button>`
              : nothing}
            <span class="spacer"></span>
            ${this._confirmDelete
              ? nothing
              : html`<button class="btn" @click=${() => this.requestClose()}>${t.cancel}</button>
                  <button class="btn primary" ?disabled=${this._saving} @click=${this._save}>
                    ${this._saving ? t.saving : t.save}
                  </button>`}
    `;
  }

  // A radio list like Homey's: clock time, sunrise or sunset.
  _renderPoint(which) {
    const t = this.t;
    const point = this._m[which];
    const mode = point.type === "time" ? "clock" : point.event;
    const setMode = (value) =>
      this._edit((c) => {
        if (value === "clock") {
          if (c[which].type !== "time") c[which] = { type: "time", time: which === "start" ? "18:00" : "22:00" };
        } else {
          const minutes = point.type === "sun" ? Math.abs(point.offset || 0) : 0;
          c[which] = { type: "sun", event: value, offset: this._dirs[which] === "before" ? -minutes : minutes };
        }
      });
    const option = (value, label, icon, color) => html`<label class="rowline radio">
      <span class="cat small" style=${catStyle(color)}><ha-icon icon=${icon}></ha-icon></span>
      <span class="grow">${label}</span>
      ${value === "clock" && mode === "clock"
        ? html`<input
            type="time"
            class="tnum timeinput"
            aria-label=${t.clock}
            .value=${point.time}
            @input=${(ev) => ev.target.value && this._edit((c) => (c[which].time = ev.target.value))}
          />`
        : nothing}
      <input type="radio" name="mode-${which}" .checked=${mode === value} @change=${() => setMode(value)} />
    </label>`;
    return html`<div class="card rows">
      ${option("clock", t.clock, "mdi:clock-outline", COLORS.accent)}
      ${option("sunrise", t.sunrise, "mdi:weather-sunset-up", SUN_COLORS.sunrise)}
      ${option("sunset", t.sunset, "mdi:weather-sunset-down", SUN_COLORS.sunset)}
      ${point.type === "sun"
        ? html`<div class="rowline offsetrow">
            <input
              type="number"
              class="tnum offset"
              min="0"
              max="720"
              step="5"
              aria-label=${t.minutes}
              .value=${String(Math.abs(point.offset || 0))}
              @input=${(ev) =>
                this._edit((c) => {
                  const minutes = Math.min(720, Math.max(0, parseInt(ev.target.value || "0", 10) || 0));
                  c[which].offset = this._dirs[which] === "before" ? -minutes : minutes;
                })}
            />
            <span class="val">${t.minutes}</span>
            <span class="grow"></span>
            <div class="seg" role="group">
              ${["before", "after"].map(
                (dir) => html`<button
                  aria-pressed=${this._dirs[which] === dir}
                  @click=${() => {
                    this._dirs = { ...this._dirs, [which]: dir };
                    this._edit((c) => {
                      const minutes = Math.abs(c[which].offset || 0);
                      c[which].offset = dir === "before" ? -minutes : minutes;
                    });
                  }}
                >
                  ${dir === "before" ? t.before : t.after}
                </button>`
              )}
            </div>
          </div>`
        : nothing}
    </div>`;
  }

  _pointMinutes(point) {
    if (!point) return null;
    if (point.type === "time") return hhmmToMinutes(point.time);
    const sun = this.sun?.[this.date];
    const base = hhmmToMinutes(sun?.[point.event]) ?? (point.event === "sunrise" ? 360 : 1080);
    return base + (point.offset || 0);
  }

  // Preview in the shape of a Homey schedule card.
  _renderPreview() {
    const t = this.t;
    const m = this._m;
    const first = m.targets[0];
    const cat = first ? categoryForDomain(domainOf(first.entity_id)) : { color: COLORS.accent, icon: "mdi:calendar-clock" };
    const start = this._pointMinutes(m.start);
    const end = this._hasEnd ? this._pointMinutes(m.end) : null;
    const pct = (v) => `${(Math.max(0, Math.min(1440, v)) / 1440) * 100}%`;
    const overnight = end !== null && end <= start;
    const spans = end === null ? [] : overnight ? [[start, 1440], [0, end]] : [[start, end]];
    const describe = (point) =>
      point.type === "time"
        ? clock(point.time, this.L)
        : `${formatSun(point.event, point.offset, this.L)} (${clockAt(this._pointMinutes(point), this.L)})`;
    return html`<div class="card preview" style="--c:${cat.color}">
      <div class="phead">
        <span class="cat" style=${catStyle(cat.color)}><ha-icon icon=${cat.icon}></ha-icon></span>
        <div class="ptext">
          <div class="pname">${m.name || t.namePlaceholder}</div>
          <div class="psub tnum">
            ${describe(m.start)}${end !== null ? html` → ${describe(m.end)}` : nothing}${overnight
              ? html`, ${t.overnight.toLowerCase()}`
              : nothing}
          </div>
        </div>
      </div>
      <div class="ptrack" aria-hidden="true">
        <div class="prail"></div>
        ${spans.map(([a, b]) => html`<div class="pbar" style="left:${pct(a)};width:${((b - a) / 1440) * 100}%"></div>`)}
        ${end === null ? html`<div class="pdot" style="left:${pct(start)}"></div>` : nothing}
        ${end !== null
          ? (m.steps || []).map((step) => html`<div class="pstep" style="left:${pct(this._pointMinutes(step.at))}"></div>`)
          : nothing}
      </div>
      <div class="phours tnum" aria-hidden="true">${[0, 6, 12, 18, 24].map((h) => html`<span>${hourMark(h, this.L)}</span>`)}</div>
    </div>`;
  }

  _renderTarget(target, index) {
    const t = this.t;
    const domain = domainOf(target.entity_id);
    const cat = categoryForDomain(domain);
    return html`<div class="card target">
      <div class="rowline thead">
        <span class="cat" style=${catStyle(cat.color)}><ha-icon icon=${cat.icon}></ha-icon></span>
        <span class="grow tname">${entityName(this.hass, target.entity_id)}<span class="tid">${target.entity_id}</span></span>
        <button
          class="icon-btn"
          aria-label=${t.remove}
          @click=${() =>
            this._edit((c) => {
              c.targets.splice(index, 1);
              for (const step of c.steps || []) delete step.actions[target.entity_id];
            })}
        >
          <ha-icon icon="mdi:close"></ha-icon>
        </button>
      </div>
      ${this._renderAction(target, index, "start")}
      ${this._hasEnd ? (this._m.steps || []).map((_, step) => this._renderAction(target, index, { step })) : nothing}
      ${this._hasEnd ? this._renderAction(target, index, "end") : nothing}
    </div>`;
  }

  /** Steps between start and end: clock times, each with its own device actions. */
  _renderSteps() {
    const t = this.t;
    const steps = this._m.steps || [];
    return html`
      <h3 class="section-title">${t.steps}<span class="hint">${t.stepsHint}</span></h3>
      <div class="card rows steps">
        ${steps.map(
          (step, i) => html`<div class="rowline">
            <span class="cat small" style=${catStyle(COLORS.accent)}><ha-icon icon="mdi:debug-step-over"></ha-icon></span>
            <span class="grow">${t.stepN(i + 1)}</span>
            ${step.at.type === "time"
              ? html`<input
                  type="time"
                  class="tnum"
                  aria-label=${t.stepN(i + 1)}
                  .value=${step.at.time}
                  @change=${(ev) => ev.target.value && this._edit((c) => (c.steps[i].at = { type: "time", time: ev.target.value }))}
                />`
              : html`<span class="val">${formatSun(step.at.event, step.at.offset || 0, this.L)}</span>`}
            <button class="icon-btn" aria-label=${t.remove} @click=${() => this._edit((c) => c.steps.splice(i, 1))}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>`
        )}
        ${steps.length < MAX_STEPS
          ? html`<button class="rowline addcond addstep" @click=${() => this._addStep()}>
              <span class="cat small plus"><ha-icon icon="mdi:plus"></ha-icon></span>
              <span class="grow">${t.addStep}</span>
            </button>`
          : nothing}
      </div>
    `;
  }

  /** A new step halfway between the last event and the end, on the quarter hour. */
  _addStep() {
    const m = this._m;
    const start = this._pointMinutes(m.start);
    const last = m.steps.length ? this._pointMinutes(m.steps[m.steps.length - 1].at) : start;
    const end = this._pointMinutes(m.end);
    const span = (end - last + 1440) % 1440 || 1440;
    const minute = (Math.round((last + span / 2) / 15) * 15) % 1440;
    this._edit((c) => c.steps.push({ at: { type: "time", time: minutesToHHMM(minute) }, actions: {} }));
  }

  _renderAction(target, index, phase) {
    const t = this.t;
    const domain = domainOf(target.entity_id);
    const entityId = target.entity_id;
    const isStep = typeof phase === "object";
    // Start and end actions live on the target; a step's live in the step, by entity.
    const get = (m) => (isStep ? m.steps[phase.step].actions[entityId] : m.targets[index][phase]);
    const put = (m, value) => {
      if (isStep) {
        if (value.type === "none") delete m.steps[phase.step].actions[entityId];
        else m.steps[phase.step].actions[entityId] = value;
      } else m.targets[index][phase] = value;
    };
    const action = get(this._m) || { type: "none" };
    const set = (fn) =>
      this._edit((c) => {
        const current = get(c);
        if (current) fn(current);
      });
    const title = isStep
      ? `${t.stepN(phase.step + 1)} · ${formatModelPoint(this._m.steps[phase.step].at, this.L)}`
      : phase === "start"
      ? t.event
      : t.standard;
    return html`<div class="phase ${isStep ? "step" : phase}">
      <div class="phase-title">${title}</div>
      <div class="seg wide" role="group" aria-label=${title}>
        ${(DOMAIN_ACTIONS[domain] || ["none"]).map(
          (type) => html`<button
            aria-pressed=${action.type === type}
            @click=${() => this._edit((c) => put(c, actionFor(type, domain, this._fahrenheit)))}
          >
            ${t[ACTION_LABEL[type]]}
          </button>`
        )}
      </div>
      ${action.type === "on" && domain === "light"
        ? html`<div class="rows params">
            <div class="rowline">
              <span class="grow">${t.brightness}</span><span class="val tnum">${action.brightness ?? 100}%</span>
            </div>
            <div class="rowline slider">
              <input
                type="range"
                min="1"
                max="100"
                style="--range:${BRIGHTNESS_COLOR};--p:${action.brightness ?? 100}%"
                aria-label=${t.brightness}
                .value=${String(action.brightness ?? 100)}
                @input=${(ev) => set((a) => (a.brightness = parseInt(ev.target.value, 10)))}
              />
            </div>
            <div class="rowline">
              <span class="grow">${t.color}</span>
              ${action.rgb
                ? html`<label class="swatch" style="background:${rgbToHex(action.rgb)}">
                    <input
                      type="color"
                      aria-label=${t.color}
                      .value=${rgbToHex(action.rgb)}
                      @input=${(ev) => set((a) => (a.rgb = hexToRgb(ev.target.value)))}
                    />
                  </label>`
                : nothing}
              <button
                class="switch"
                role="switch"
                aria-checked=${Boolean(action.rgb)}
                aria-label=${t.color}
                @click=${() => set((a) => (a.rgb ? delete a.rgb : (a.rgb = [255, 200, 120])))}
              ></button>
            </div>
          </div>`
        : nothing}
      ${action.type === "position"
        ? html`<div class="rows params">
            <div class="rowline"><span class="grow">${t.actPosition}</span><span class="val tnum">${action.position}%</span></div>
            <div class="rowline slider">
              <input
                type="range"
                min="0"
                max="100"
                style="--range:${categoryForDomain("cover").color};--p:${action.position}%"
                aria-label=${t.actPosition}
                .value=${String(action.position)}
                @input=${(ev) => set((a) => (a.position = parseInt(ev.target.value, 10)))}
              />
            </div>
          </div>`
        : nothing}
      ${action.type === "temperature"
        ? html`<div class="rows params">
            <div class="rowline">
              <span class="grow">${t.actTemperature}</span>
              <input
                type="number"
                class="tnum temp"
                min=${this._fahrenheit ? 40 : 4}
                max=${this._fahrenheit ? 95 : 35}
                step=${this._fahrenheit ? 1 : 0.5}
                aria-label=${t.actTemperature}
                .value=${String(action.temperature)}
                @input=${(ev) => {
                  const value = parseFloat(ev.target.value);
                  if (!Number.isNaN(value)) set((a) => (a.temperature = value));
                }}
              />
              <span class="val">${this._fahrenheit ? "°F" : "°C"}</span>
            </div>
          </div>`
        : nothing}
    </div>`;
  }

  // Entity lists are rebuilt only when the set of entities changes, not on every state update.
  _entityKey() {
    return `${Object.keys(this.hass.states).length}:${this.hass.language}`;
  }

  _entityOptions() {
    const key = this._entityKey();
    if (this._optionsKey !== key) {
      this._optionsKey = key;
      this._options = Object.values(this.hass.states).map((s) => [s.entity_id, s.attributes.friendly_name || ""]);
    }
    return this._options;
  }

  _pickable() {
    const key = this._entityKey();
    if (this._pickKey !== key) {
      this._pickKey = key;
      this._pickList = Object.values(this.hass.states)
        .filter((s) => DOMAIN_ACTIONS[domainOf(s.entity_id)])
        .map((s) => ({ s, name: entityName(this.hass, s.entity_id), lower: (s.attributes.friendly_name || "").toLowerCase() }))
        .sort((a, b) => a.name.localeCompare(b.name));
    }
    return this._pickList;
  }

  _renderPicker() {
    const t = this.t;
    const taken = new Set(this._m.targets.map((target) => target.entity_id));
    const query = (this._query || "").trim().toLowerCase();
    const matches = this._pickable()
      .filter(({ s, lower }) => !taken.has(s.entity_id) && (!query || lower.includes(query) || s.entity_id.includes(query)))
      .slice(0, 60)
      .map(({ s }) => s);
    return html`<div class="card picker">
      <div class="rowline">
        <ha-icon class="muted" icon="mdi:magnify"></ha-icon>
        <input
          type="search"
          class="grow plain"
          placeholder=${t.searchDevices}
          aria-label=${t.searchDevices}
          .value=${this._query}
          @input=${(ev) => (this._query = ev.target.value)}
        />
        ${this._m.targets.length
          ? html`<button class="icon-btn" aria-label=${t.cancel} @click=${() => (this._picking = false)}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>`
          : nothing}
      </div>
      <ul role="listbox" aria-label=${t.devices} class="rows">
        ${matches.length
          ? matches.map((s) => {
              const domain = domainOf(s.entity_id);
              const cat = categoryForDomain(domain);
              return html`<li>
                <button
                  role="option"
                  class="rowline"
                  @click=${() => {
                    this._edit((c) =>
                      c.targets.push({
                        entity_id: s.entity_id,
                        start: defaultAction(domain, "start", this._fahrenheit),
                        end: defaultAction(domain, "end", this._fahrenheit),
                      })
                    );
                    this._picking = false;
                    this._query = "";
                  }}
                >
                  <span class="cat small" style=${catStyle(cat.color)}><ha-icon icon=${cat.icon}></ha-icon></span>
                  <span class="grow pname2">${entityName(this.hass, s.entity_id)}<span class="tid">${cat[this.L.lang]}</span></span>
                  <ha-icon class="muted" icon="mdi:chevron-right"></ha-icon>
                </button>
              </li>`;
            })
          : html`<li class="rowline muted">${t.noDevices}</li>`}
      </ul>
    </div>`;
  }

  _renderCondition(cond, index) {
    const t = this.t;
    const look = CONDITION_LOOK[cond.type];
    const remove = html`<button class="icon-btn" aria-label=${t.remove} @click=${() => this._edit((c) => c.conditions.splice(index, 1))}>
      <ha-icon icon="mdi:close"></ha-icon>
    </button>`;
    const set = (key, value) => this._edit((c) => (c.conditions[index][key] = value));
    const icon = html`<span class="cat small" style=${catStyle(look.color)}><ha-icon icon=${look.icon}></ha-icon></span>`;
    if (cond.type === "someone_home" || cond.type === "nobody_home") {
      return html`<div class="rowline">
        ${icon}<span class="grow">${t.onlyIfPrefix} ${(cond.type === "someone_home" ? t.condSomeoneHome : t.condNobodyHome).toLowerCase()}</span>${remove}
      </div>`;
    }
    const label = cond.type === "state" ? t.condState : cond.type === "below" ? t.condBelow : t.condAbove;
    return html`<div class="rowline cond">
      ${icon}
      <span class="grow clabel">${t.onlyIfPrefix} ${label.toLowerCase()}</span>
      ${remove}
      <div class="cinputs">
        <input
          list="tp-entities"
          placeholder=${t.chooseEntity}
          aria-label=${t.chooseEntity}
          .value=${cond.entity_id}
          @change=${(ev) => set("entity_id", ev.target.value.trim())}
        />
        ${cond.type === "state"
          ? html`<input class="short" aria-label=${t.stateValue} .value=${cond.state} @input=${(ev) => set("state", ev.target.value)} />`
          : html`<input
              type="number"
              class="short tnum"
              step="any"
              aria-label=${t.value}
              .value=${String(cond.value)}
              @input=${(ev) => {
                const value = parseFloat(ev.target.value);
                if (!Number.isNaN(value)) set("value", value);
              }}
            />`}
      </div>
    </div>`;
  }

  // ----------------------------------------------------------------- save

  _payload() {
    const m = structuredClone(this._m);
    delete m.overnight;
    m.name = (m.name || "").trim();
    if (!m.id) delete m.id;
    delete m.step_shifts;
    if (!this._hasEnd) {
      m.end = null;
      m.targets = m.targets.map((target) => ({ ...target, end: { type: "none" } }));
      m.steps = [];
    }
    m.end_conditions = !!(m.end_conditions && m.end && m.conditions.length);
    return m;
  }

  _validate(m) {
    const t = this.t;
    if (!m.name) return t.errName;
    if (!m.days.length) return t.errDays;
    if (!m.targets.length) return t.errTargets;
    if (m.end && JSON.stringify(m.end) === JSON.stringify(m.start)) return t.errSame;
    if (m.targets.every((target) => target.start.type === "none")) return t.errStartAction;
    if ((m.steps || []).some((step) => !Object.keys(step.actions).length)) return t.errStepEmpty;
    if (m.steps?.length && !this._stepsInOrder(m)) return t.errStepOrder;
    if (m.conditions.some((c) => "entity_id" in c && !/^[a-z0-9_]+\.[a-z0-9_]+$/.test(c.entity_id))) return t.errEntity;
    return null;
  }

  /** Start, steps and end in order going forward from the start (sun times as today). */
  _stepsInOrder(m) {
    const start = this._pointMinutes(m.start);
    const after = (p) => (this._pointMinutes(p) - start + 1440) % 1440;
    const marks = [0, ...m.steps.map((step) => after(step.at)), after(m.end) || 1440];
    return marks.every((v, i) => i === 0 || v > marks[i - 1]);
  }

  _errorText(err, deleting = false) {
    const t = this.t;
    if (err?.code === "ambiguous_overnight") return t.errOvernight;
    if (err?.code === "changed_elsewhere") return t.errChanged;
    if (err?.code === "sun_crosses_midnight") return t.errSunMidnight;
    if (err?.code === "steps_order") return t.errStepOrder;
    if (err?.code === "edited_outside") return t.editedOutside;
    const status = err?.status_code;
    const message = err?.body?.message || err?.message || err?.error || (typeof err === "string" ? err : "");
    if (status && status >= 500) return t.errYaml;
    return (deleting ? t.errDelete : t.errSave)(message || String(err));
  }

  async _save() {
    const payload = this._payload();
    const problem = this._validate(payload);
    if (problem) {
      this._error = problem;
      this.updateComplete.then(() => this.renderRoot.querySelector(".error")?.scrollIntoView({ block: "nearest" }));
      return;
    }
    this._saving = true;
    this._error = undefined;
    try {
      if (!this._conflictsSeen) {
        const { conflicts } = await this.hass.callWS({
          type: "hometable/conflicts",
          model: payload,
          // When converting, the original being replaced is not a conflict.
          ...(this.exclude?.length ? { exclude: this.exclude } : {}),
        });
        this._conflictsSeen = true;
        if (conflicts.length) {
          // A warning, not a block: two schedules on one device can be intended.
          this._conflicts = conflicts;
          return;
        }
      }
      this._conflicts = null;
      const result = await this.hass.callWS({
        type: "hometable/build",
        model: payload,
        ...(payload.id && this.fingerprint ? { fingerprint: this.fingerprint } : {}),
      });
      if (result.stale_entities?.length) {
        // The schedule is running and saving would strand some devices: ask first.
        this._stale = result;
        return;
      }
      await this._commit(result, false);
    } catch (err) {
      this._error = this._errorText(err);
    } finally {
      this._saving = false;
    }
  }

  async _commit(result, reset) {
    this._saving = true;
    try {
      if (reset) {
        await this.hass.callWS({
          type: "hometable/apply_end",
          automation_id: result.id,
          entity_ids: result.stale_entities,
        });
      }
      await this.hass.callApi("POST", `config/automation/config/${result.id}`, result.config);
      this._stale = null;
      this.dispatchEvent(new CustomEvent("editor-saved", { detail: { id: result.id } }));
    } catch (err) {
      this._stale = null;
      this._error = this._errorText(err);
    } finally {
      this._saving = false;
    }
  }

  async _delete() {
    this._saving = true;
    try {
      if (this.fingerprint) {
        await this.hass.callWS({ type: "hometable/check", automation_id: this._m.id, fingerprint: this.fingerprint });
      }
      if (this.active && this._resetOnDelete) {
        await this.hass.callWS({ type: "hometable/apply_end", automation_id: this._m.id });
      }
      await this.hass.callApi("DELETE", `config/automation/config/${this._m.id}`);
      this.dispatchEvent(new CustomEvent("editor-saved", { detail: { id: this._m.id, deleted: true } }));
    } catch (err) {
      this._error = this._errorText(err, true);
      this._confirmDelete = false;
    } finally {
      this._saving = false;
    }
  }

  static styles = [
    tokens,
    daylight,
    sheet,
    css`
      .sr {
        position: absolute;
        width: 1px;
        height: 1px;
        overflow: hidden;
        clip: rect(0 0 0 0);
      }
      .muted {
        color: var(--tp-muted);
      }
      .pad {
        padding: 12px;
      }
      .gap {
        margin-top: 10px;
      }
      .namecard input {
        width: 100%;
        min-height: 52px;
        border-radius: var(--tp-radius);
        background: none;
        font-size: 17px;
        font-weight: 500;
        padding: 0 16px;
      }
      .namecard input:focus {
        border-color: var(--tp-accent);
      }
      .seg.days {
        display: flex;
      }
      .seg.days button {
        flex: 1;
        padding: 0;
      }
      .presets {
        display: flex;
        flex-wrap: wrap;
        gap: 4px 14px;
        margin-top: 10px;
        padding: 0 2px;
      }
      .preset {
        border: none;
        background: none;
        padding: 2px 0;
        color: var(--tp-accent-ink);
        font-size: 14px;
        cursor: pointer;
      }
      .preset[aria-pressed="true"] {
        font-weight: 600;
      }
      .radio {
        cursor: pointer;
      }
      .timeinput {
        min-width: 120px; /* wider where the browser writes AM or PM */
        text-align: center;
      }
      .offsetrow .offset {
        width: 84px;
      }
      .seg.wide {
        display: flex;
        margin: 0 14px;
      }
      .seg.wide button {
        flex: 1;
        padding: 0 6px;
      }
      /* preview card */
      .preview {
        margin-top: 12px;
        padding: 14px 16px 10px;
      }
      .phead {
        display: flex;
        align-items: center;
        gap: 12px;
      }
      .ptext {
        min-width: 0;
      }
      .pname {
        font-weight: 600;
        font-size: 15px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .psub {
        font-size: 13px;
        color: var(--tp-muted);
      }
      .ptrack {
        position: relative;
        height: 26px;
        margin-top: 8px;
      }
      .prail,
      .pbar {
        position: absolute;
        top: 50%;
        height: 10px;
        margin-top: -5px;
        border-radius: 5px;
      }
      .prail {
        left: 0;
        right: 0;
        background: var(--tp-track);
      }
      .pbar {
        background: var(--c);
      }
      .pdot {
        position: absolute;
        top: 50%;
        width: 14px;
        height: 14px;
        margin: -7px 0 0 -7px;
        border-radius: 50%;
        background: var(--c);
        box-shadow: 0 0 0 3px var(--tp-surface);
      }
      .phours {
        display: flex;
        justify-content: space-between;
        font-size: 12px;
        color: var(--tp-muted);
      }
      /* devices */
      .target {
        margin-bottom: 10px;
        padding-bottom: 12px;
      }
      .thead {
        padding-top: 10px;
        padding-bottom: 10px;
      }
      .tname {
        display: grid;
        font-weight: 600;
      }
      .tid {
        font-size: 12px;
        font-weight: 400;
        color: var(--tp-muted);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .phase {
        padding-top: 6px;
      }
      .phase + .phase {
        margin-top: 8px;
        border-top: 1px solid var(--tp-line);
        padding-top: 10px;
      }
      .phase-title {
        margin: 0 14px 6px;
        font-size: 13px;
        font-weight: 600;
        color: var(--tp-muted);
      }
      .params {
        margin-top: 6px;
      }
      .params .rowline {
        min-height: 40px;
      }
      .params .rows > * + *,
      .params > * + * {
        border-top: none;
      }
      .slider {
        min-height: 28px !important;
        padding-top: 0;
      }
      .slider input {
        width: 100%;
      }
      .swatch {
        position: relative;
        width: 26px;
        height: 26px;
        border-radius: 50%;
        box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.15);
        cursor: pointer;
      }
      .swatch input {
        position: absolute;
        inset: 0;
        opacity: 0;
        cursor: pointer;
        width: 100%;
        height: 100%;
      }
      .temp {
        width: 84px;
        text-align: right;
      }
      .addrow {
        display: flex;
        align-items: center;
        gap: 12px;
        width: 100%;
        min-height: 52px;
        padding: 0 14px;
        border: none;
        cursor: pointer;
        color: var(--tp-accent-ink);
        font-size: 15px;
        font-weight: 500;
        text-align: left;
      }
      .cat.plus {
        --c: color-mix(in srgb, var(--tp-accent) 14%, transparent);
        color: var(--tp-accent-ink);
      }
      .picker {
        overflow: hidden;
      }
      .picker input.plain {
        background: none;
        padding: 0;
      }
      .picker ul {
        list-style: none;
        margin: 0;
        padding: 0;
        max-height: 300px;
        overflow-y: auto;
        border-top: 1px solid var(--tp-line);
      }
      .picker li button {
        width: 100%;
        border: none;
        background: none;
        text-align: left;
        cursor: pointer;
      }
      .picker li button:hover {
        background: color-mix(in srgb, var(--tp-text) 3%, transparent);
      }
      .pname2 {
        display: grid;
      }
      /* conditions */
      .cond {
        flex-wrap: wrap;
      }
      .cinputs {
        display: flex;
        gap: 8px;
        flex: 1 1 100%;
        padding: 0 0 4px 40px;
      }
      .cinputs input {
        flex: 1;
        min-width: 0;
      }
      .cinputs input.short {
        flex: 0 0 90px;
      }
      .addcond {
        color: var(--tp-accent-ink);
      }
      .addcond select {
        background: none;
        padding: 0;
        color: var(--tp-accent-ink);
        font-weight: 500;
        cursor: pointer;
      }
      .error {
        margin: 16px 0 0;
        padding: 12px 14px;
        border-radius: 12px;
        background: color-mix(in srgb, var(--tp-error) 12%, var(--tp-surface));
        color: var(--tp-text);
        font-size: 14px;
      }
      .confirm {
        flex: 1 1 100%;
        font-size: 14px;
      }
      .endcond .sub {
        display: block;
        margin-top: 2px;
        color: var(--tp-muted);
        font-size: 13px;
      }
      .pstep {
        position: absolute;
        top: 50%;
        width: 4px;
        height: 16px;
        margin-left: -2px;
        transform: translateY(-50%);
        border-radius: 2px;
        background: var(--tp-surface);
        box-shadow: 0 0 0 1.5px var(--c);
      }
      .phase.step .phase-title {
        color: var(--tp-accent-ink);
      }
      .addstep {
        width: 100%;
        border: none;
        background: none;
        text-align: left;
        cursor: pointer;
        font: inherit;
        color: var(--tp-accent-ink);
      }
      .notes {
        padding: 12px 16px;
        margin-bottom: 12px;
        font-size: 14px;
      }
      .notes ul {
        margin: 6px 0 0;
        padding-left: 18px;
        color: var(--tp-muted);
      }
      .confirm.conflicts ul {
        margin: 6px 0 0;
        padding-left: 18px;
        color: var(--tp-muted);
        font-size: 13px;
      }
      .confirm.check {
        display: flex;
        align-items: center;
        gap: 8px;
      }
      .section-title:first-of-type {
        margin-top: 22px;
      }
    `,
  ];
}

if (!customElements.get("hometable-editor")) {
  customElements.define("hometable-editor", HometableEditor);
}
