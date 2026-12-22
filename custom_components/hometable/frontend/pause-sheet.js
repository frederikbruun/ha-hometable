// Pause and vacation: list the pauses, and start a new one for some or all
// timed automations, for a number of days or for a range of dates.

import { LitElement, html, css, nothing } from "./lit.js";
import { tokens, sheet } from "./styles.js";
import { COLORS, catStyle } from "./format.js";

const DAY_PRESETS = [1, 2, 3, 7, 14];

function isoDay(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export class HometablePause extends LitElement {
  static properties = {
    hass: { attribute: false },
    L: { attribute: false },
    items: { attribute: false }, // timed automations that can be paused
    pauses: { attribute: false },
    item: { attribute: false }, // set when pausing one automation
    _mode: { state: true },
    _days: { state: true },
    _from: { state: true },
    _to: { state: true },
    _all: { state: true },
    _chosen: { state: true },
    _reset: { state: true },
    _query: { state: true },
    _saving: { state: true },
    _error: { state: true },
  };

  constructor() {
    super();
    const tomorrow = new Date(Date.now() + 86400000);
    this._mode = "days";
    this._days = 1;
    this._from = isoDay(tomorrow);
    this._to = isoDay(new Date(Date.now() + 7 * 86400000));
    this._all = true;
    this._chosen = new Set();
    this._reset = true;
    this._query = "";
  }

  get t() {
    return this.L.t;
  }

  _close() {
    this.dispatchEvent(new CustomEvent("pause-close"));
  }

  requestClose() {
    this._close();
  }

  _isMidnight(iso) {
    const clock = new Date(iso).toLocaleTimeString("en-GB", {
      timeZone: this.hass.config.time_zone,
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    return clock === "00:00" || clock === "24:00";
  }

  /** "15. dec." for a midnight, "15. dec. 14:30" otherwise, in Home Assistant's time zone. */
  _when(iso, dayOnly = false) {
    const locale = this.L.lang === "da" ? "da-DK" : "en-GB";
    const timeZone = this.hass.config.time_zone;
    const date = new Date(iso);
    const day = date.toLocaleDateString(locale, { timeZone, day: "numeric", month: "short" });
    if (dayOnly || this._isMidnight(iso)) return day;
    return `${day} ${date.toLocaleTimeString(locale, { timeZone, hour: "2-digit", minute: "2-digit" })}`;
  }

  /** Whole-day pauses end at the next midnight, so show the last day instead. */
  _range(pause) {
    if (!pause.end) return `${this._when(pause.start)} – ${this.t.untilSwitchedOff}`;
    const end = this._isMidnight(pause.end)
      ? this._when(new Date(new Date(pause.end).getTime() - 60000).toISOString(), true)
      : this._when(pause.end);
    return `${this._when(pause.start)} – ${end}`;
  }

  _targetsText(pause) {
    const t = this.t;
    if (pause.targets === "all") {
      const except = pause.except?.length ? ` ${t.pauseExcept(pause.except.length)}` : "";
      return (pause.id === "vacation" ? t.vacationMode : t.allTimed) + except;
    }
    const names = pause.targets.map((e) => this.hass.states[e]?.attributes.friendly_name || e);
    return names.length > 2 ? `${names.slice(0, 2).join(", ")} +${names.length - 2}` : names.join(", ");
  }

  async _delete(pause) {
    try {
      await this.hass.callWS({ type: "hometable/pause/delete", pause_id: pause.id });
      this.dispatchEvent(new CustomEvent("pause-changed", { detail: { message: this.t.pauseEnded } }));
    } catch (err) {
      this._error = err?.message || String(err);
    }
  }

  async _save() {
    const t = this.t;
    const targets = this.item ? [this.item.entity_id] : this._all ? "all" : [...this._chosen];
    if (Array.isArray(targets) && !targets.length) {
      this._error = t.pauseNoTargets;
      return;
    }
    if (this._mode === "dates" && (!this._from || !this._to || this._to < this._from)) {
      this._error = t.pauseBadDates;
      return;
    }
    const when = this._mode === "days" ? { days: this._days } : { start_date: this._from, end_date: this._to };
    this._saving = true;
    this._error = undefined;
    try {
      await this.hass.callWS({ type: "hometable/pause/set", targets, reset: this._reset, ...when });
      this.dispatchEvent(new CustomEvent("pause-changed", { detail: { message: t.pauseSaved } }));
    } catch (err) {
      this._error = err?.message || String(err);
    } finally {
      this._saving = false;
    }
  }

  render() {
    const t = this.t;
    const existing = this.item
      ? []
      : [...(this.pauses || [])].sort((a, b) => a.start.localeCompare(b.start));
    const query = this._query.toLowerCase();
    const choices = (this.items || []).filter((item) => !query || item.name.toLowerCase().includes(query));
    return html`
      <div class="scrim" @click=${(ev) => ev.target === ev.currentTarget && this._close()}>
        <section class="sheet" role="dialog" aria-modal="true" aria-labelledby="pause-title" tabindex="-1">
          <header class="sheet-head">
            <span class="cat" style=${catStyle(COLORS.teal)}><ha-icon icon="mdi:beach"></ha-icon></span>
            <h2 id="pause-title">${this.item ? t.pauseOne(this.item.name) : t.pauseTitle}</h2>
            <button class="icon-btn" aria-label=${t.close} @click=${() => this._close()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </header>
          <div class="sheet-body">
            ${existing.length
              ? html`<h3 class="section-title">${t.pausesPlanned}</h3>
                  <div class="card rows">
                    ${existing.map(
                      (pause) => html`<div class="rowline">
                        <span class="grow">
                          ${this._targetsText(pause)}
                          <span class="sub tnum">${this._range(pause)}</span>
                        </span>
                        <button class="btn" @click=${() => this._delete(pause)}>
                          ${new Date(pause.start) <= new Date() ? t.pauseEnd : t.delete}
                        </button>
                      </div>`
                    )}
                  </div>`
              : nothing}

            <h3 class="section-title">${this.item ? t.pauseFor : t.pauseNew}</h3>
            <div class="seg wide" role="group" aria-label=${t.pauseFor}>
              <button aria-pressed=${this._mode === "days"} @click=${() => (this._mode = "days")}>${t.pauseFromNow}</button>
              <button aria-pressed=${this._mode === "dates"} @click=${() => (this._mode = "dates")}>${t.pauseDates}</button>
            </div>
            ${this._mode === "days"
              ? html`<div class="seg wide days" role="group" aria-label=${t.pauseFromNow}>
                  ${DAY_PRESETS.map(
                    (n) => html`<button aria-pressed=${this._days === n} @click=${() => (this._days = n)}>${t.nDays(n)}</button>`
                  )}
                </div>`
              : html`<div class="card rows">
                  <label class="rowline">
                    <span class="grow">${t.pauseFrom}</span>
                    <input type="date" .value=${this._from} @change=${(ev) => (this._from = ev.target.value)} />
                  </label>
                  <label class="rowline">
                    <span class="grow">${t.pauseTo}</span>
                    <input type="date" .value=${this._to} min=${this._from} @change=${(ev) => (this._to = ev.target.value)} />
                  </label>
                </div>`}

            ${this.item
              ? nothing
              : html`<h3 class="section-title">${t.pauseWhich}</h3>
                  <div class="card rows">
                    <label class="rowline">
                      <input type="radio" name="which" .checked=${this._all} @change=${() => (this._all = true)} />
                      <span class="grow">${t.allTimed}<span class="sub">${t.allTimedHint(this.items?.length || 0)}</span></span>
                    </label>
                    <label class="rowline">
                      <input type="radio" name="which" .checked=${!this._all} @change=${() => (this._all = false)} />
                      <span class="grow">${t.pauseChosen}</span>
                    </label>
                    ${this._all
                      ? nothing
                      : html`<div class="rowline">
                            <input
                              type="search"
                              class="grow"
                              placeholder=${t.search}
                              aria-label=${t.search}
                              .value=${this._query}
                              @input=${(ev) => (this._query = ev.target.value)}
                            />
                          </div>
                          <div class="choices">
                            ${choices.map(
                              (item) => html`<label class="rowline">
                                <input
                                  type="checkbox"
                                  .checked=${this._chosen.has(item.entity_id)}
                                  @change=${(ev) => {
                                    const next = new Set(this._chosen);
                                    if (ev.target.checked) next.add(item.entity_id);
                                    else next.delete(item.entity_id);
                                    this._chosen = next;
                                  }}
                                />
                                <span class="grow">${item.name}</span>
                              </label>`
                            )}
                          </div>`}
                  </div>`}

            <div class="card rows gap">
              <div class="rowline">
                <span class="grow">${t.pauseReset}<span class="sub">${t.pauseResetHint}</span></span>
                <button
                  class="switch"
                  role="switch"
                  aria-checked=${this._reset}
                  aria-label=${t.pauseReset}
                  @click=${() => (this._reset = !this._reset)}
                ></button>
              </div>
            </div>
            ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : nothing}
          </div>
          <footer class="sheet-foot">
            <button class="btn" @click=${() => this._close()}>${t.cancel}</button>
            <button class="btn primary" ?disabled=${this._saving} @click=${() => this._save()}>${t.pauseStart}</button>
          </footer>
        </section>
      </div>
    `;
  }

  static styles = [
    tokens,
    sheet,
    css`
      .sub {
        display: block;
        margin-top: 2px;
        color: var(--tp-muted);
        font-size: 13px;
      }
      .seg.wide {
        display: flex;
        margin-bottom: 10px;
      }
      .seg.wide button {
        flex: 1;
      }
      .choices {
        max-height: 260px;
        overflow: auto;
      }
      .gap {
        margin-top: 16px;
      }
      input[type="date"],
      input[type="search"] {
        font: inherit;
        padding: 8px 10px;
        border: 1px solid var(--tp-line);
        border-radius: 10px;
        background: var(--tp-surface);
        color: var(--tp-text);
      }
      input[type="radio"],
      input[type="checkbox"] {
        width: 18px;
        height: 18px;
        accent-color: var(--tp-accent);
      }
      .error {
        color: var(--tp-error);
        margin: 12px 4px 0;
      }
    `,
  ];
}

// Already there if the page stayed open while Hometable was upgraded.
if (!customElements.get("hometable-pause")) {
  customElements.define("hometable-pause", HometablePause);
}
