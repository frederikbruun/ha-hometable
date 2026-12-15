import { css } from "./lit.js";

// Shared tokens. Light mode uses the Homey Schedules layout: a light grey page,
// white rounded cards, thin grey tracks and an indigo-blue accent, so the
// category colors are what stands out.
// Dark mode follows Home Assistant's theme variables.
export const tokens = css`
  :host {
    --tp-bg: #f4f6f8;
    --tp-surface: #ffffff;
    --tp-text: #24272a;
    --tp-muted: #66696f;
    --tp-line: #e5e8eb;
    --tp-track: #e5e8eb;
    --tp-field: #f5f7f9;
    /* Fill behind white text (5.3:1), and accent used as text on the surface. */
    --tp-accent: #4061db;
    --tp-accent-ink: #4061db;
    --tp-on: #33ac5a;
    --tp-sunrise: #ef7f16;
    --tp-sunset: #8952db;
    --tp-now: #93939a;
    --tp-error: #b42318;
    --tp-danger-fill: #c62828;
    --tp-night: rgba(30, 40, 60, 0.05);
    --tp-shadow: 0 1px 2px rgba(20, 20, 50, 0.04), 0 4px 18px rgba(20, 20, 50, 0.07);
    --tp-radius: 14px;
    --tp-label-width: 260px;
    font-family: var(--ha-font-family-body, Roboto, Helvetica, system-ui, sans-serif);
    color: var(--tp-text);
    /* Native checkboxes and radios in the accent instead of the browser's blue. */
    accent-color: var(--tp-accent);
  }
  :host([dark]) {
    --tp-bg: var(--primary-background-color, #111218);
    --tp-surface: var(--card-background-color, #1f2029);
    --tp-text: var(--primary-text-color, #e8e8ee);
    --tp-muted: var(--secondary-text-color, #9a9aa3);
    --tp-line: color-mix(in srgb, var(--tp-text) 10%, transparent);
    --tp-track: color-mix(in srgb, var(--tp-text) 14%, transparent);
    --tp-field: color-mix(in srgb, var(--tp-text) 7%, transparent);
    --tp-now: color-mix(in srgb, var(--tp-text) 55%, transparent);
    --tp-accent-ink: #90aefe;
    --tp-error: #ff8a80;
    --tp-night: rgba(0, 0, 0, 0.22);
    --tp-shadow: none;
  }
  button {
    font: inherit;
    color: inherit;
  }
  :focus-visible {
    outline: 2px solid var(--tp-accent);
    outline-offset: 2px;
  }
  .tnum {
    font-variant-numeric: tabular-nums;
  }
  .card {
    background: var(--tp-surface);
    border-radius: var(--tp-radius);
    box-shadow: var(--tp-shadow);
  }
  :host([dark]) .card {
    border: 1px solid var(--tp-line);
  }
  .btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 38px;
    padding: 0 16px;
    border-radius: 10px;
    border: none;
    background: var(--tp-field);
    cursor: pointer;
    font-size: 14px;
    font-weight: 500;
    white-space: nowrap;
  }
  .btn:hover {
    background: color-mix(in srgb, var(--tp-text) 8%, var(--tp-field));
  }
  .btn.primary {
    background: var(--tp-accent);
    color: #fff;
  }
  .btn.primary:hover {
    background: color-mix(in srgb, #000 12%, var(--tp-accent));
  }
  .btn.danger {
    color: var(--tp-error);
    background: color-mix(in srgb, var(--tp-error) 10%, transparent);
  }
  /* The final, irreversible step. */
  .btn.danger.solid {
    color: #fff;
    background: var(--tp-danger-fill);
  }
  .btn.danger.solid:hover {
    background: color-mix(in srgb, #000 12%, var(--tp-danger-fill));
  }
  .btn[disabled] {
    opacity: 0.55;
    cursor: default;
  }
  .icon-btn {
    display: inline-grid;
    place-items: center;
    width: 40px;
    height: 40px;
    border-radius: 50%;
    border: none;
    background: none;
    cursor: pointer;
    color: inherit;
  }
  .icon-btn:hover {
    background: color-mix(in srgb, currentColor 10%, transparent);
  }
  ha-icon {
    --mdc-icon-size: 20px;
  }
  /* Round colored category icon, as on Homey's schedule cards. */
  .cat {
    display: inline-grid;
    place-items: center;
    flex: none;
    width: 40px;
    height: 40px;
    border-radius: 50%;
    background: var(--c);
    /* Set by catStyle(): white, or a deep shade on light yellows. */
    color: var(--on, #fff);
    /* A soft glow in the badge's own color lifts it off the white card. */
    box-shadow: 0 3px 10px -3px color-mix(in srgb, var(--c) 75%, transparent);
  }
  :host([dark]) .cat {
    box-shadow: none;
  }
  .cat ha-icon {
    --mdc-icon-size: 22px;
  }
  .cat.small {
    width: 28px;
    height: 28px;
  }
  .cat.small ha-icon {
    --mdc-icon-size: 16px;
  }
  /* Green toggle. */
  .switch {
    position: relative;
    width: 44px;
    height: 26px;
    flex: none;
    border-radius: 13px;
    border: none;
    background: color-mix(in srgb, var(--tp-text) 18%, transparent);
    cursor: pointer;
    transition: background 0.15s;
  }
  .switch::after {
    content: "";
    position: absolute;
    top: 3px;
    left: 3px;
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.25);
    transition: transform 0.15s;
  }
  .switch[aria-checked="true"] {
    background: var(--tp-on);
  }
  .switch[aria-checked="true"]::after {
    transform: translateX(18px);
  }
  /* Connected segmented buttons (day picker, view switch, action type). */
  .seg {
    display: inline-flex;
    gap: 2px;
    padding: 2px;
    border-radius: 10px;
    background: var(--tp-field);
  }
  .seg button {
    min-height: 34px;
    padding: 0 12px;
    border: none;
    border-radius: 8px;
    background: none;
    color: var(--tp-muted);
    cursor: pointer;
    font-size: 14px;
    font-weight: 500;
  }
  .seg button[aria-pressed="true"],
  .seg button[aria-selected="true"] {
    background: var(--tp-accent);
    color: #fff;
  }
  input,
  select {
    font: inherit;
    color: var(--tp-text);
    background: var(--tp-field);
    border: 1px solid transparent;
    border-radius: 10px;
    min-height: 38px;
    padding: 0 12px;
    box-sizing: border-box;
  }
  input:focus,
  select:focus {
    outline: none;
    border-color: var(--tp-accent);
  }
  input[type="checkbox"],
  input[type="radio"] {
    min-height: auto;
    accent-color: var(--tp-accent);
    width: 20px;
    height: 20px;
    padding: 0;
  }
  /* Slider with a colored filled part, like Homey's brightness slider.
     Set --range (color) and --p (filled percent) on the input. */
  input[type="range"] {
    -webkit-appearance: none;
    appearance: none;
    height: 28px;
    padding: 0;
    border: none;
    background: none;
  }
  input[type="range"]::-webkit-slider-runnable-track {
    height: 6px;
    border-radius: 3px;
    background: linear-gradient(
      to right,
      var(--range, var(--tp-accent)) var(--p, 50%),
      var(--tp-track) var(--p, 50%)
    );
  }
  input[type="range"]::-webkit-slider-thumb {
    -webkit-appearance: none;
    width: 22px;
    height: 22px;
    margin-top: -8px;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
  }
  input[type="range"]::-moz-range-track {
    height: 6px;
    border-radius: 3px;
    background: var(--tp-track);
  }
  input[type="range"]::-moz-range-progress {
    height: 6px;
    border-radius: 3px;
    background: var(--range, var(--tp-accent));
  }
  input[type="range"]::-moz-range-thumb {
    width: 22px;
    height: 22px;
    border: none;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
  }
  @media (prefers-reduced-motion: reduce) {
    * {
      transition: none !important;
      animation: none !important;
    }
  }
`;

// Day/night shading: set --sr / --ss (percent of the day) on the element.
export const daylight = css`
  .daylight {
    background-image: linear-gradient(
      var(--dl-dir, to right),
      var(--tp-night) 0%,
      var(--tp-night) calc(var(--sr, 25%) - 1.4%),
      transparent calc(var(--sr, 25%) + 1.4%),
      transparent calc(var(--ss, 75%) - 1.4%),
      var(--tp-night) calc(var(--ss, 75%) + 1.4%),
      var(--tp-night) 100%
    );
  }
`;

export const sheet = css`
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 10;
    background: rgba(20, 20, 40, 0.36);
    display: flex;
    align-items: flex-end;
    justify-content: center;
  }
  /* The dialog itself takes focus on open; its controls keep their focus rings. */
  .sheet:focus {
    outline: none;
  }
  .sheet {
    background: var(--tp-bg);
    color: var(--tp-text);
    width: 100%;
    max-height: 92vh;
    overflow: auto;
    border-radius: 18px 18px 0 0;
    box-shadow: 0 -4px 30px rgba(0, 0, 0, 0.18);
    animation: rise 0.18s ease-out;
    box-sizing: border-box;
  }
  @media (min-width: 720px) {
    .scrim {
      align-items: center;
    }
    .sheet {
      width: 560px;
      border-radius: 18px;
    }
    .sheet.wide {
      width: 640px;
    }
  }
  @keyframes rise {
    from {
      transform: translateY(24px);
      opacity: 0;
    }
  }
  .sheet-head {
    position: sticky;
    top: 0;
    /* Above the markers of the timeline that scrolls under it. */
    z-index: 5;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 14px 10px 14px 20px;
    background: var(--tp-bg);
  }
  .sheet-head h2 {
    flex: 1;
    margin: 0;
    font-size: 18px;
    font-weight: 600;
    line-height: 1.3;
  }
  .sheet-head .sub {
    display: block;
    font-size: 13px;
    font-weight: 400;
    color: var(--tp-muted);
  }
  .sheet-body {
    padding: 4px 16px 20px;
  }
  .sheet-foot {
    position: sticky;
    bottom: 0;
    z-index: 5;
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    justify-content: flex-end;
    padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
    background: var(--tp-bg);
    border-top: 1px solid var(--tp-line);
  }
  .sheet-foot .spacer {
    flex: 1;
  }
  .section-title {
    margin: 18px 4px 8px;
    font-size: 15px;
    font-weight: 600;
  }
  .section-title .hint {
    display: block;
    font-size: 13px;
    font-weight: 400;
    color: var(--tp-muted);
  }
  /* Grouped list rows inside a card. */
  .rows > * + * {
    border-top: 1px solid var(--tp-line);
  }
  .rowline {
    display: flex;
    align-items: center;
    gap: 12px;
    min-height: 48px;
    padding: 6px 14px;
    font-size: 15px;
  }
  .rowline .grow {
    flex: 1;
    min-width: 0;
  }
  .rowline .val {
    color: var(--tp-muted);
    font-size: 14px;
  }
  /* Event card with a colored bar on the left, as in Homey's "Hændelse". */
  .event {
    position: relative;
    padding: 12px 14px 12px 22px;
  }
  .event::before {
    content: "";
    position: absolute;
    left: 10px;
    top: 12px;
    bottom: 12px;
    width: 4px;
    border-radius: 2px;
    background: var(--c, var(--tp-track));
  }
  .event .etitle {
    font-weight: 600;
    font-size: 15px;
  }
  .event .esub {
    font-size: 13px;
    color: var(--tp-muted);
    margin-top: 2px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 10px;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 10px 3px 6px;
    border-radius: 14px;
    border: 1px solid var(--tp-line);
    font-size: 13px;
    max-width: 100%;
  }
  .chip ha-icon {
    --mdc-icon-size: 16px;
    color: var(--tp-muted);
  }
  .chip .cdot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    flex: none;
  }
  .chip .ctext {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
`;
