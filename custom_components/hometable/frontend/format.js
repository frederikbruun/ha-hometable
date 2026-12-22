// Turns the structured rules/conditions/actions from the backend into text.

export const WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

export function entityName(hass, entityId) {
  const state = hass?.states?.[entityId];
  return state?.attributes?.friendly_name || entityId;
}

/** The entities of an action, trigger or condition, and the areas and devices it names. */
function namesOf(described, hass) {
  const entities = (described.entity_ids || []).map((e) => entityName(hass, e));
  return [...entities, ...(described.names || [])].join(", ");
}

/** Home Assistant's own name for one of its newer triggers or conditions, e.g. "light.turned_on". */
function haName(hass, category, type) {
  const [domain, key] = type.split(".");
  return key ? hass?.localize?.(`component.${domain}.${category}.${key}.name`) || "" : "";
}

/** Whether to write times with AM and PM: chosen in the user's profile, or what their language does. */
export function usesAmPm(locale) {
  const format = locale?.time_format;
  if (format === "12" || format === "24") return format === "12";
  const language = format === "system" ? undefined : locale?.language;
  return new Date(2023, 0, 1, 22).toLocaleTimeString(language).includes("10");
}

/** "17:00:00" or "17:00" as "17:00", or as "5:00 PM" for those who read the clock that way. */
export function clock(text, L) {
  const [, hour, minute] = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(text) || [];
  if (!hour) return text;
  if (!L.ampm) return `${hour.padStart(2, "0")}:${minute}`;
  return `${hour % 12 || 12}:${minute}\u00a0${hour % 24 < 12 ? "AM" : "PM"}`;
}

export function clockAt(minute, L) {
  return clock(minutesToHHMM(minute), L);
}

/** A mark on a scale of hours: "06:00" or "6 AM". */
export function hourMark(hour, L) {
  const text = clockAt((hour % 24) * 60, L);
  return L.ampm ? text.replace(":00", "") : text;
}

/** The time of day of a moment, in Home Assistant's time zone. */
export function clockOf(moment, hass, L) {
  const options = { timeZone: hass.config.time_zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  return clock(new Date(moment).toLocaleTimeString("en-GB", options), L);
}

/** "15. dec. 14:30", in Home Assistant's time zone. */
export function dayAndTime(moment, hass, L, options = {}) {
  const locale = L.lang === "da" ? "da-DK" : "en-GB";
  const day = { timeZone: hass.config.time_zone, day: "numeric", month: "short", ...options };
  return `${new Date(moment).toLocaleDateString(locale, day)} ${clockOf(moment, hass, L)}`;
}

export function formatDays(days, L) {
  const set = [...new Set(days)].sort((a, b) => a - b);
  if (set.length === 7) return L.t.everyDay;
  if (set.length === 5 && set.every((d, i) => d === i)) return L.t.weekdays;
  if (set.length === 2 && set[0] === 5 && set[1] === 6) return L.t.weekend;
  return set.map((d) => L.days.short[d]).join(", ");
}

function sunWord(event, L) {
  return L.t.sunEvents[event] || event;
}

export function formatSun(event, offsetMin, L) {
  const offset = offsetMin || 0;
  if (offset === 0) {
    return L.lang === "da" ? `Ved ${sunWord(event, L)}` : `At ${sunWord(event, L)}`;
  }
  const mins = Math.abs(offset);
  const amount = mins % 60 === 0 && mins >= 60 ? `${mins / 60} ${L.lang === "da" ? "t" : "h"}` : `${mins} min`;
  return `${amount} ${offset < 0 ? L.t.before : L.t.after} ${sunWord(event, L)}`;
}

/** "-01:00:00", "00:30" or seconds -> minutes. */
function offsetToMinutes(value) {
  if (typeof value === "number") return Math.round(value / 60);
  if (typeof value !== "string") return 0;
  const match = /^(-)?(\d+):(\d+)(?::(\d+))?$/.exec(value.trim());
  if (!match) return 0;
  const minutes = Number(match[2]) * 60 + Number(match[3]) + Math.round(Number(match[4] || 0) / 60);
  return match[1] ? -minutes : minutes;
}

function sunCondition(cond, L) {
  const da = L.lang === "da";
  const point = (event, offset) => {
    const minutes = offsetToMinutes(offset);
    if (!minutes) return sunWord(event, L);
    const mins = Math.abs(minutes);
    const amount = mins % 60 === 0 ? `${mins / 60} ${da ? "t" : "h"}` : `${mins} min`;
    return `${sunWord(event, L)} ${minutes < 0 ? "−" : "+"} ${amount}`;
  };
  const parts = [];
  if (cond.after) parts.push(`${da ? "efter" : "after"} ${point(cond.after, cond.after_offset)}`);
  if (cond.before) parts.push(`${da ? "før" : "before"} ${point(cond.before, cond.before_offset)}`);
  if (!parts.length) return da ? "solen står rigtigt" : "the sun is in position";
  return `${da ? "det er" : "it is"} ${parts.join(da ? " og " : " and ")}`;
}

export function formatPoint(point, hass, L) {
  if (!point) return "";
  if (point.kind === "fixed") return L.lang === "da" ? `Kl. ${clock(point.at, L)}` : `At ${clock(point.at, L)}`;
  if (point.kind === "sun") return formatSun(point.event, point.offset_min, L);
  if (point.kind === "entity") {
    const base = L.lang === "da" ? `Tid fra ${entityName(hass, point.entity_id)}` : `Time from ${entityName(hass, point.entity_id)}`;
    if (!point.offset_min) return base;
    const sign = point.offset_min < 0 ? "−" : "+";
    return `${base} ${sign}${Math.abs(point.offset_min)} min`;
  }
  return "";
}

/** A point from an editor model ({type: "time"|"sun", ...}) in words. */
export function formatModelPoint(point, L) {
  if (!point) return "";
  if (point.type === "time") return L.lang === "da" ? `Kl. ${clock(point.time, L)}` : `At ${clock(point.time, L)}`;
  return formatSun(point.event, point.offset || 0, L);
}

function patternText(pattern, L) {
  const { hours, minutes, seconds } = pattern;
  const da = L.lang === "da";
  // Danish: "hvert" for the neuter minut/sekund, "hver" for the common-gender time.
  const every = (n, unitDa, unitEn) => (da ? `Hvert ${n}. ${unitDa}` : `Every ${n} ${unitEn}`);
  if (typeof seconds === "string" && seconds.startsWith("/")) return every(seconds.slice(1), "sekund", "seconds");
  if (typeof minutes === "string" && minutes.startsWith("/") && hours === "*") return every(minutes.slice(1), "minut", "minutes");
  if (typeof hours === "string" && hours.startsWith("/") && Number.isInteger(minutes)) {
    const at = String(minutes).padStart(2, "0");
    return da ? `Hver ${hours.slice(1)}. time (kl. xx:${at})` : `Every ${hours.slice(1)} hours (at xx:${at})`;
  }
  if (hours === "*" && Number.isInteger(minutes)) {
    const at = String(minutes).padStart(2, "0");
    return da ? `Hver time kl. xx:${at}` : `Every hour at xx:${at}`;
  }
  if (minutes === "*") return da ? "Hvert minut" : "Every minute";
  return da ? "Gentages efter et fast mønster" : "Repeats on a fixed pattern";
}

export function formatRule(rule, hass, L, withDays = true) {
  const days = withDays && rule.days && rule.days.length < 7 ? `, ${formatDays(rule.days, L).toLowerCase()}` : "";
  switch (rule.type) {
    case "time":
    case "sun":
    case "entity":
      return formatPoint(rule.start, hass, L) + days;
    case "block": {
      const end = formatPoint(rule.end, hass, L);
      return `${formatPoint(rule.start, hass, L)} → ${end.slice(0, 1).toLowerCase()}${end.slice(1)}${days}`;
    }
    case "pattern":
      return patternText(rule.pattern, L) + days;
    case "schedule": {
      const lines = [];
      for (let d = 0; d < 7; d++) {
        const blocks = rule.blocks?.[d] || [];
        if (blocks.length) lines.push(`${L.days.short[d]} ${blocks.map((b) => `${clock(b.from, L)}–${clock(b.to, L)}`).join(", ")}`);
      }
      return lines.join("\n") || "–";
    }
    default:
      return rule.type;
  }
}

export function formatCondition(cond, hass, L) {
  const da = L.lang === "da";
  const name = namesOf(cond, hass);
  switch (cond.type) {
    case "time": {
      const parts = [];
      // A time, or a helper that holds one.
      const [after, before] = [cond.after, cond.before].map((at) => at && clock(entityName(hass, at), L));
      if (cond.weekdays) parts.push(formatDays(cond.weekdays, L).toLowerCase());
      if (after && before) parts.push(da ? `mellem ${after} og ${before}` : `between ${after} and ${before}`);
      else if (after) parts.push(da ? `efter ${after}` : `after ${after}`);
      else if (before) parts.push(da ? `før ${before}` : `before ${before}`);
      return parts.join(", ") || (da ? "et tidsrum" : "a time window");
    }
    case "numeric_state":
      if (cond.entity_ids?.[0] === "zone.home" && cond.above === 0) return L.t.condSomeoneHome.toLowerCase();
      if (cond.entity_ids?.[0] === "zone.home" && cond.below === 1) return L.t.condNobodyHome.toLowerCase();
      if (cond.below !== undefined && cond.above !== undefined)
        return da ? `${name} er mellem ${cond.above} og ${cond.below}` : `${name} is between ${cond.above} and ${cond.below}`;
      if (cond.below !== undefined) return da ? `${name} er under ${cond.below}` : `${name} is below ${cond.below}`;
      return da ? `${name} er over ${cond.above}` : `${name} is above ${cond.above}`;
    case "state":
      return da ? `${name} er ${cond.state ?? "?"}` : `${name} is ${cond.state ?? "?"}`;
    case "zone":
      return da ? `${name} er i ${entityName(hass, cond.zone)}` : `${name} is in ${entityName(hass, cond.zone)}`;
    case "sun":
      return sunCondition(cond, L);
    case "template":
      return da ? "en skabelon er sand" : "a template is true";
    case "or":
      return da ? "én af flere betingelser er opfyldt" : "one of several conditions is met";
    case "in_actions":
      return da ? "betingelserne inde i handlingerne er opfyldt" : "the conditions inside the actions are met";
    case "not":
      return da ? "en betingelse ikke er opfyldt" : "a condition is not met";
    case "device":
      return da ? `${name || "en enhed"} har en bestemt tilstand` : `${name || "a device"} has a certain state`;
    default: {
      const own = haName(hass, "conditions", cond.type);
      if (own) return `${own[0].toLowerCase()}${own.slice(1)}${name ? `: ${name}` : ""}`;
      return da ? `betingelsen "${cond.type}" er opfyldt` : `the "${cond.type}" condition is met`;
    }
  }
}

const VERBS = {
  da: {
    turn_on: "Tænd", turn_off: "Sluk", toggle: "Skift", open_cover: "Åbn", close_cover: "Luk",
    set_cover_position: "Indstil", set_temperature: "Indstil temperatur for", set_hvac_mode: "Skift tilstand for",
    "scene.turn_on": "Aktivér", "script.turn_on": "Kør", lock: "Lås", unlock: "Lås op", play_media: "Afspil på",
    media_play: "Afspil", media_pause: "Pause", start: "Start", return_to_base: "Send hjem",
    start_mowing: "Start", dock: "Send hjem", pause: "Sæt på pause", send_command: "Send kommando til",
    select_option: "Vælg for", set_value: "Indstil", press: "Tryk på", reload: "Genindlæs",
  },
  en: {
    turn_on: "Turn on", turn_off: "Turn off", toggle: "Toggle", open_cover: "Open", close_cover: "Close",
    set_cover_position: "Set", set_temperature: "Set temperature for", set_hvac_mode: "Change mode for",
    "scene.turn_on": "Activate", "script.turn_on": "Run", lock: "Lock", unlock: "Unlock", play_media: "Play on",
    media_play: "Play", media_pause: "Pause", start: "Start", return_to_base: "Send home",
    start_mowing: "Start", dock: "Dock", pause: "Pause", send_command: "Send a command to",
    select_option: "Choose for", set_value: "Set", press: "Press", reload: "Reload",
  },
};

export function formatAction(action, hass, L) {
  const [domain, verb] = action.action.split(".");
  const verbs = VERBS[L.lang];
  const names = namesOf(action, hass);
  if (domain === "notify" || verb === "notify") return L.lang === "da" ? "Send en besked" : "Send a notification";
  if (domain === "script" && verb !== "turn_on") return `${verbs["script.turn_on"]} ${entityName(hass, action.action)}`;
  const word = verbs[action.action] || verbs[verb];
  if (word) return names ? `${word} ${names}` : `${word} (${domain})`;
  return names ? `${action.action} → ${names}` : action.action;
}

export function formatEventTrigger(trigger, hass, L) {
  const da = L.lang === "da";
  const name = namesOf(trigger, hass);
  switch (trigger.type) {
    case "state":
      if (trigger.to !== undefined) return da ? `Når ${name} skifter til ${trigger.to}` : `When ${name} changes to ${trigger.to}`;
      return da ? `Når ${name} ændrer sig` : `When ${name} changes`;
    case "numeric_state":
      if (trigger.below !== undefined) return da ? `Når ${name} kommer under ${trigger.below}` : `When ${name} drops below ${trigger.below}`;
      return da ? `Når ${name} kommer over ${trigger.above}` : `When ${name} rises above ${trigger.above}`;
    case "homeassistant":
      return trigger.event === "shutdown"
        ? (da ? "Når Home Assistant lukker ned" : "When Home Assistant shuts down")
        : (da ? "Når Home Assistant starter" : "When Home Assistant starts");
    case "event":
      return da ? `Ved hændelsen ${trigger.event_type ?? ""}` : `On the ${trigger.event_type ?? ""} event`;
    case "zone":
      return da
        ? `Når ${name} ${trigger.event === "leave" ? "forlader" : "kommer til"} ${entityName(hass, trigger.zone)}`
        : `When ${name} ${trigger.event === "leave" ? "leaves" : "enters"} ${entityName(hass, trigger.zone)}`;
    case "mqtt":
      return da ? `Ved MQTT-besked på ${trigger.topic ?? "?"}` : `On an MQTT message on ${trigger.topic ?? "?"}`;
    case "device":
      return da ? `Når ${name || "en enhed"} melder noget` : `When ${name || "a device"} reports something`;
    case "time":
      return da ? "På et beregnet tidspunkt" : "At a calculated time";
    case "webhook":
      return da ? "Når en webhook kaldes" : "When a webhook is called";
    case "calendar":
      return da ? "Ved en kalenderbegivenhed" : "On a calendar event";
    case "template":
      return da ? "Når en skabelon bliver sand" : "When a template becomes true";
    case "tag":
      return da ? "Når et tag scannes" : "When a tag is scanned";
    case "conversation":
      return da ? "Når du siger en bestemt sætning" : "When you say a certain sentence";
    default: {
      const own = haName(hass, "triggers", trigger.type);
      if (own) return name ? `${own}: ${name}` : own;
      return da ? `Ved ${trigger.type}` : `On ${trigger.type}`;
    }
  }
}

function joinNames(names, L) {
  if (names.length < 2) return names.join("");
  const and = L.lang === "da" ? " og " : " and ";
  return `${names.slice(0, -1).join(", ")}${and}${names[names.length - 1]}`;
}

/** "Stuelampe styres også af "Godnat" kl. 22:00 (3 dage)" */
export function formatConflict(conflict, hass, L) {
  const da = L.lang === "da";
  const devices = joinNames(conflict.entity_ids.map((e) => entityName(hass, e)), L);
  const point = conflict.end_min - conflict.start_min <= 1;
  const when = point
    ? `${da ? "kl." : "at"} ${clockAt(conflict.start_min, L)}`
    : `${clockAt(conflict.start_min, L)}–${clockAt(conflict.end_min, L)}`;
  const day = new Date(`${conflict.date}T12:00:00`).toLocaleDateString(da ? "da-DK" : "en-GB", { weekday: "long" });
  const span = conflict.dates > 1 ? (da ? `${conflict.dates} dage` : `${conflict.dates} days`) : day;
  const verb = da ? "styres også af" : conflict.entity_ids.length === 1 ? "is also set by" : "are also set by";
  return `${devices} ${verb} "${conflict.name}" ${when} (${span})`;
}

export function minutesToHHMM(min) {
  const m = Math.max(0, Math.min(1440, Math.round(min)));
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function hhmmToMinutes(text) {
  if (!text) return null;
  const [h, m] = text.split(":").map(Number);
  return h * 60 + m;
}

export function isoDate(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

// A Date whose local fields show the wall clock in Home Assistant's time zone,
// so "now" and "today" match the times automations actually run at.
export function nowInZone(timeZone) {
  const now = new Date();
  if (!timeZone) return now;
  try {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("en-US", {
        timeZone,
        hourCycle: "h23",
        year: "numeric",
        month: "numeric",
        day: "numeric",
        hour: "numeric",
        minute: "numeric",
        second: "numeric",
      })
        .formatToParts(now)
        .map((p) => [p.type, p.value])
    );
    return new Date(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
  } catch (_err) {
    return now;
  }
}

export function addDays(date, n) {
  const copy = new Date(date);
  copy.setDate(copy.getDate() + n);
  return copy;
}

export function mondayOf(date) {
  const copy = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const weekday = (copy.getDay() + 6) % 7;
  copy.setDate(copy.getDate() - weekday);
  return copy;
}

export function weekdayIndex(date) {
  return (date.getDay() + 6) % 7;
}

export function formatLastRun(iso, hass, L) {
  if (!iso || Number.isNaN(Date.parse(iso))) return L.t.never;
  return dayAndTime(iso, hass, L, { weekday: "short" });
}

// One palette for the whole frontend. The hues are spread evenly round the
// wheel and share one lightness and saturation band (picked in OKLCH), so the
// colors are clear and lively without any one of them shouting. Each fill keeps
// 3:1 against a white icon, except the yellow, which gets a dark one.
export const COLORS = {
  yellow: "#F8CC2F",
  orange: "#E76F32",
  rose: "#DC5588",
  violet: "#9A68DA",
  indigo: "#6674DE",
  blue: "#3892E4",
  cyan: "#179EB7",
  teal: "#00A685",
  green: "#49A550",
  slate: "#6E7B90",
  slateDark: "#A9B8D2",
  gray: "#898D91",
  // Fill behind white text (5.3:1), also used for selection and links.
  accent: "#4061DB",
  sunrise: "#EF7F16",
  sunset: "#8952DB",
};

// Device categories with the colors and round icons used on the timeline.
export const CATEGORIES = {
  light: { color: COLORS.yellow, icon: "mdi:lightbulb", da: "Lys", en: "Light" },
  climate: { color: COLORS.orange, icon: "mdi:thermometer", da: "Klima", en: "Climate" },
  cover: { color: COLORS.teal, icon: "mdi:blinds-horizontal", da: "Vinduesafdækning", en: "Window covering" },
  fan: { color: COLORS.cyan, icon: "mdi:fan", da: "Ventilator", en: "Fan" },
  plug: { color: COLORS.rose, icon: "mdi:power-plug", da: "Stikkontakt", en: "Wall plug" },
  mood: { color: COLORS.violet, icon: "mdi:creation", da: "Stemning", en: "Mood" },
  media: { color: COLORS.indigo, icon: "mdi:speaker", da: "Medie", en: "Media" },
  garden: { color: COLORS.green, icon: "mdi:robot-mower", da: "Have og robot", en: "Garden and robot" },
  security: { color: COLORS.blue, icon: "mdi:shield-home", da: "Sikkerhed", en: "Security" },
  // Slate reads well on white but disappears on a dark track, hence a lighter dark-mode shade.
  helper: { color: COLORS.slate, dark: COLORS.slateDark, icon: "mdi:calendar-range", da: "Planlægger", en: "Schedule helper" },
  advanced: { color: COLORS.gray, icon: "mdi:cog-outline", da: "Andet", en: "Other" },
};

function luminance(hex) {
  const value = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => {
    const c = parseInt(value.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

const DARK_INK = "#1C1C1C";

/** ``hex`` mixed 72% toward near-black: a deep shade of the same hue. */
function deepShade(hex) {
  const value = hex.replace("#", "");
  const ink = DARK_INK.replace("#", "");
  const parts = [0, 2, 4].map((i) => {
    const mixed = parseInt(value.slice(i, i + 2), 16) * 0.28 + parseInt(ink.slice(i, i + 2), 16) * 0.72;
    return Math.round(mixed).toString(16).padStart(2, "0");
  });
  return `#${parts.join("")}`;
}

/**
 * Glyph color for an icon on ``hex``: white when it reaches the 3:1 that WCAG asks
 * of icons, so the badges look alike. On light fills such as the yellow, a deep
 * shade of the same hue, which reads better than black.
 */
export function onColor(hex) {
  if (!/^#[0-9a-f]{6}$/i.test(hex || "")) return "#fff";
  const bg = luminance(hex);
  const white = 1.05 / (bg + 0.05);
  const dark = (bg + 0.05) / (luminance(DARK_INK) + 0.05);
  return white >= 3 || white >= dark ? "#fff" : deepShade(hex);
}

/** Inline style for a .cat badge: its fill and a readable glyph color. */
export function catStyle(hex) {
  return `--c:${hex};--on:${onColor(hex)}`;
}

const DOMAIN_CATEGORY = {
  light: "light",
  switch: "plug",
  input_boolean: "plug",
  fan: "fan",
  humidifier: "fan",
  climate: "climate",
  water_heater: "climate",
  cover: "cover",
  scene: "mood",
  media_player: "media",
  lawn_mower: "garden",
  vacuum: "garden",
  valve: "garden",
  lock: "security",
  alarm_control_panel: "security",
  siren: "security",
  camera: "security",
};

export function categoryForDomain(domain) {
  return CATEGORIES[DOMAIN_CATEGORY[domain] || "advanced"];
}

export function categoryOf(item) {
  if (item.kind === "schedule") return CATEGORIES.helper;
  const domains = [];
  if (item.model) domains.push(...item.model.targets.map((t) => t.entity_id.split(".")[0]));
  for (const action of item.actions || []) {
    domains.push(...(action.entity_ids || []).map((e) => e.split(".")[0]));
    domains.push(action.action.split(".")[0]);
  }
  const known = domains.find((d) => DOMAIN_CATEGORY[d]);
  return categoryForDomain(known);
}

export const SUN_COLORS = { sunrise: COLORS.sunrise, sunset: COLORS.sunset };
