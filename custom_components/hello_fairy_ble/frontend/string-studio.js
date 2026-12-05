/** String Studio: paint a Hello Fairy string light LED by LED.
 *
 * Colours are the light's own pixel bytes: 0-180 is hue/2 (fully saturated),
 * 254 is off and 255 is white. Saved patterns live in the integration entry's
 * options (the same ones Configure edits and the light lists as effects).
 * "Send to lights" calls hello_fairy_ble.set_string_pattern.
 */

export const OFF = 254;
export const WHITE = 255;
export const MOTIONS = ["still", "forward", "backward", "blink", "breathe"];
const MOTION_LABELS = {
  still: "Still",
  forward: "Forward",
  backward: "Backward",
  blink: "Blink",
  breathe: "Breathe",
};
export const SWATCHES = [
  ["Red", 0],
  ["Orange", 15],
  ["Yellow", 30],
  ["Green", 60],
  ["Cyan", 90],
  ["Blue", 120],
  ["Purple", 135],
  ["Pink", 160],
  ["White", WHITE],
  ["Off", OFF],
];
const DEFAULT_LEDS = 50;
const HISTORY = 50;

const escape = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );

export function cssColor(value) {
  if (value === OFF) return "#20262d";
  if (value === WHITE) return "#fff8ec";
  return `hsl(${value * 2} 100% 52%)`;
}

export function colorName(value) {
  if (value === OFF) return "Off";
  if (value === WHITE) return "White";
  const named = SWATCHES.find(([, v]) => v === value);
  return named ? `${named[0]} (hue ${value * 2}°)` : `Hue ${value * 2}°`;
}

/** Pattern text accepted by set_string_pattern: hNNN, white, off with *N runs. */
export function colorsText(pixels) {
  const runs = [];
  for (const p of pixels) {
    if (runs.length && runs[runs.length - 1][0] === p)
      runs[runs.length - 1][1]++;
    else runs.push([p, 1]);
  }
  return runs
    .map(
      ([p, n]) =>
        (p === OFF ? "off" : p === WHITE ? "white" : `h${p * 2}`) +
        (n > 1 ? `*${n}` : ""),
    )
    .join(", ");
}

const span = (pixels, sel) =>
  sel ? [sel.start, sel.end] : [0, pixels.length - 1];

export function fill(pixels, color, sel) {
  const out = pixels.slice();
  const [a, b] = span(pixels, sel);
  for (let i = a; i <= b; i++) out[i] = color;
  return out;
}

/** Tile the selected LEDs along the whole string; the selection stays in place. */
export function repeatSelection(pixels, sel) {
  if (!sel) return pixels.slice();
  const unit = pixels.slice(sel.start, sel.end + 1);
  return pixels.map(
    (_, i) =>
      unit[(((i - sel.start) % unit.length) + unit.length) % unit.length],
  );
}

/** Copy the first half onto the second half, reflected (symmetric). */
export function mirror(pixels, sel) {
  const out = pixels.slice();
  const [a, b] = span(pixels, sel);
  for (let k = 0; k < Math.floor((b - a + 1) / 2); k++) out[b - k] = out[a + k];
  return out;
}

/** Reverse the order. */
export function flip(pixels, sel) {
  const out = pixels.slice();
  const [a, b] = span(pixels, sel);
  const part = out.slice(a, b + 1).reverse();
  out.splice(a, part.length, ...part);
  return out;
}

/** Rotate by one LED; +1 moves colours toward the end of the string. */
export function shift(pixels, direction, sel) {
  const out = pixels.slice();
  const [a, b] = span(pixels, sel);
  const part = out.slice(a, b + 1);
  const rotated =
    direction > 0
      ? [part[part.length - 1], ...part.slice(0, -1)]
      : [...part.slice(1), part[0]];
  out.splice(a, rotated.length, ...rotated);
  return out;
}

export function resize(pixels, count) {
  return Array.from({ length: count }, (_, i) =>
    i < pixels.length ? pixels[i] : OFF,
  );
}

/** Approximate the light's motion for the preview: pixels and a 0..1 level. */
export function previewFrame(pixels, motion, speed, brightness, ms) {
  const n = pixels.length;
  const level = Math.max(0, Math.min(100, brightness)) / 100;
  const rate = 0.5 + speed * 0.1; // LEDs or cycles per second, a guess
  const t = ms / 1000;
  if (motion === "forward" || motion === "backward") {
    const step = Math.floor(t * rate) % n;
    const offset = motion === "forward" ? step : n - step;
    return {
      pixels: pixels.map((_, i) => pixels[(((i - offset) % n) + n) % n]),
      level,
    };
  }
  if (motion === "blink")
    return { pixels, level: Math.floor(t * rate * 0.5) % 2 ? 0 : level };
  if (motion === "breathe") {
    const wave = (1 - Math.cos(t * rate * 0.4 * Math.PI)) / 2;
    return { pixels, level: level * (0.08 + 0.92 * wave) };
  }
  return { pixels, level };
}

const STYLE = `
:host{display:block;height:100%;background:var(--primary-background-color,#eef2f4);color:var(--primary-text-color,#172536);font:14px/1.5 var(--paper-font-body1_-_font-family,system-ui,sans-serif);--night:#0f141a;--night-line:#3a4450}
*{box-sizing:border-box}
[hidden]{display:none!important}
.page{height:100%;overflow:auto}
.bar{display:flex;align-items:center;gap:14px;height:64px;padding:0 24px;background:var(--app-header-background-color,var(--primary-color,#087f73));color:var(--app-header-text-color,#fff)}
h1{font-size:20px;font-weight:500;margin:0}.bar small{margin-left:auto;opacity:.85}
.menu{color:inherit;background:transparent;border:0;font-size:24px;padding:0 8px;min-height:44px}
main{max-width:1120px;margin:auto;padding:20px 24px 40px;display:grid;gap:16px}
.card{background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#dce5e7);border-radius:14px;padding:14px 18px}
h2{font-size:15px;font-weight:600;margin:0 0 10px}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}
.help{color:var(--secondary-text-color,#526373);font-size:13px;margin:8px 0 0}
.notice{color:var(--error-color,#b42318)}
button,select,input[type=text],input[type=number]{font:inherit;min-height:40px;padding:6px 12px;border-radius:8px;color:inherit;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#c9d4d8)}
button{cursor:pointer}button:disabled{opacity:.45;cursor:default}
button[aria-pressed=true]{background:var(--primary-color,#087f73);border-color:var(--primary-color,#087f73);color:var(--text-primary-color,#fff)}
button.primary{background:var(--primary-color,#087f73);border-color:var(--primary-color,#087f73);color:var(--text-primary-color,#fff);font-weight:600}
button.danger{color:var(--error-color,#b42318)}
:focus-visible{outline:3px solid #3998df;outline-offset:2px}
input[type=text]{flex:1 1 180px;min-width:0}
input[type=number]{width:90px}
.seg{display:inline-flex;flex-wrap:wrap;gap:6px}
.strip{background:var(--night);border-radius:12px;padding:14px 12px 6px;position:relative}
.lights{display:grid;grid-template-columns:repeat(auto-fill,minmax(30px,1fr));gap:2px 0;touch-action:none;user-select:none;-webkit-user-select:none}
.cell{all:unset;display:flex;flex-direction:column;align-items:center;gap:2px;padding:4px 0 2px;cursor:crosshair;position:relative;border-radius:8px}
.cell::before{content:"";position:absolute;left:0;right:0;top:15px;border-top:2px solid var(--night-line);z-index:0}
.cell:focus-visible{outline:2px solid #7cc4ff}
.cell.sel{background:rgba(124,196,255,.18)}
.cell.sel .bulb{outline:2px dashed #7cc4ff;outline-offset:3px}
.bulb{position:relative;z-index:1;width:22px;height:22px;border-radius:50%;background:var(--c);box-shadow:0 0 10px 2px var(--g)}
.bulb.off{box-shadow:inset 0 0 0 1.5px #5a6572}
.n{font-size:10px;line-height:12px;height:12px;color:#8996a3;font-variant-numeric:tabular-nums}
.colorbar{display:grid;grid-template-columns:auto 1fr;gap:12px;align-items:center;margin-top:14px}
.current{width:52px;height:52px;border-radius:50%;border:3px solid var(--night);background:var(--c);box-shadow:0 0 14px 3px var(--g)}
.current.off{background:#20262d;box-shadow:inset 0 0 0 2px #5a6572}
.hue{width:100%;height:28px;margin:0;-webkit-appearance:none;appearance:none;border-radius:14px;background:linear-gradient(90deg,hsl(0 100% 50%),hsl(60 100% 50%),hsl(120 100% 50%),hsl(180 100% 50%),hsl(240 100% 50%),hsl(300 100% 50%),hsl(360 100% 50%));border:1px solid var(--divider-color,#c9d4d8)}
.hue::-webkit-slider-thumb{-webkit-appearance:none;width:26px;height:26px;border-radius:50%;background:#fff;border:3px solid #172536}
.hue::-moz-range-thumb{width:22px;height:22px;border-radius:50%;background:#fff;border:3px solid #172536}
.hue.inactive::-webkit-slider-thumb{opacity:.35}
.swatches{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.swatch{display:inline-flex;align-items:center;gap:6px;padding:4px 10px 4px 6px;min-height:36px}
.swatch i{width:20px;height:20px;border-radius:50%;background:var(--c);border:1px solid rgba(0,0,0,.25)}
.swatch[aria-pressed=true] i{border-color:#fff}
.sat{display:flex;gap:8px;align-items:flex-start;margin-top:10px;padding:8px 10px;border-radius:8px;background:var(--secondary-background-color,#f1f5f6);font-size:13px;color:var(--secondary-text-color,#526373)}
.tools{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}
.sliders{display:grid;grid-template-columns:auto 1fr 3em;gap:8px 12px;align-items:center;margin-top:12px;max-width:560px}
.sliders input{width:100%}
.sliders output{text-align:right;font-variant-numeric:tabular-nums}
.preview .lights{grid-template-columns:repeat(auto-fill,minmax(16px,1fr));pointer-events:none}
.preview .cell{padding:3px 0}
.preview .cell::before{top:9px}
.preview .bulb{width:12px;height:12px;box-shadow:0 0 6px 1px var(--g)}
.status{min-height:21px;margin-top:10px}
.dirty{font-size:13px;color:var(--secondary-text-color,#526373)}
.dirty.on{color:var(--warning-color,#b26a00);font-weight:600}
.send{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:14px}
@media(max-width:600px){main{padding:12px 12px 32px;gap:12px}.bar{padding:0 12px}.bar small{display:none}.card{padding:12px}.lights{grid-template-columns:repeat(auto-fill,minmax(28px,1fr))}}
`;

export class HelloFairyStringStudioPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._lights = [];
    this._address = null;
    this._ledCount = DEFAULT_LEDS;
    this._pixels = resize([], DEFAULT_LEDS);
    this._color = 0;
    this._mode = "paint";
    this._sel = null;
    this._motion = "still";
    this._speed = 50;
    this._brightness = 100;
    this._patterns = [];
    this._loadedName = null;
    this._saved = this._signature();
    this._undo = [];
    this._redo = [];
    this._busy = false;
    this._loaded = false;
  }
  set hass(hass) {
    this._hass = hass;
    if (this.isConnected && !this._loaded && !this._loading) this._load();
  }
  set narrow(value) {
    this._narrow = value;
    if (this._$) this._$("menu").hidden = !value;
  }
  set panel(value) {
    this._panel = value;
  }
  connectedCallback() {
    this._render();
    if (this._hass && !this._loaded) this._load();
    const tick = (ms) => {
      this._drawPreview(ms);
      this._raf = requestAnimationFrame(tick);
    };
    this._raf = requestAnimationFrame(tick);
  }
  disconnectedCallback() {
    cancelAnimationFrame(this._raf);
  }

  // ---------------------------------------------------------------- state
  _light() {
    return this._lights.find((l) => l.address === this._address);
  }
  _signature() {
    return JSON.stringify([
      this._pixels,
      this._motion,
      this._speed,
      this._brightness,
    ]);
  }
  get dirty() {
    return this._signature() !== this._saved;
  }
  _edit(next) {
    if (JSON.stringify(next) === JSON.stringify(this._pixels)) return;
    this._undo.push(this._pixels);
    if (this._undo.length > HISTORY) this._undo.shift();
    this._redo = [];
    this._pixels = next;
    this._paintBulbs();
    this._updateState();
  }
  _countKey() {
    return `hello_fairy_ble.strings.leds.${this._address}`;
  }

  // ---------------------------------------------------------------- data
  async _ws(msg) {
    return this._hass.callWS(msg);
  }
  async _load() {
    this._loading = true;
    try {
      const result = await this._ws({
        type: "hello_fairy_ble/strings/devices",
      });
      this._lights = result.lights || [];
      this._maxLeds = result.max_leds || 500;
      this._loaded = true;
      const usable = this._lights.filter((l) => l.profile !== "other");
      if (!this._address || !this._light())
        this._address = (usable[0] || this._lights[0])?.address || null;
      this._showLights();
      if (this._address) await this._selectLight(this._address, true);
      else
        this._message(
          "No Hello Fairy lights are loaded. Add one in Settings → Devices & services.",
        );
    } catch (e) {
      this._message(
        `Lights could not be loaded: ${e.message || e}. You need to be an administrator.`,
        true,
      );
    } finally {
      this._loading = false;
      this._updateState();
    }
  }
  async _refreshLights() {
    try {
      const result = await this._ws({
        type: "hello_fairy_ble/strings/devices",
      });
      this._lights = result.lights || [];
      this._showLights();
    } catch {
      /* keep the last list */
    }
  }
  async _selectLight(address, initial = false) {
    if (!initial && this.dirty && !this._confirmDiscard()) {
      this._$("light").value = this._address;
      return;
    }
    this._address = address;
    const light = this._light();
    let count = light?.led_count;
    if (!count) {
      try {
        count = Number(localStorage.getItem(this._countKey())) || DEFAULT_LEDS;
      } catch {
        count = DEFAULT_LEDS;
      }
    }
    this._ledCount = Math.min(count, this._maxLeds || 500);
    this._showLights();
    this._newPattern(true);
    await this._loadPatterns();
    const current = light?.current_pattern;
    if (initial && current && this._patterns.some((p) => p.name === current))
      this._loadPattern(current, true);
  }
  async _loadPatterns() {
    if (!this._address) return;
    try {
      const result = await this._ws({
        type: "hello_fairy_ble/strings/patterns",
        address: this._address,
        led_count: this._ledCount,
      });
      this._patterns = result.patterns || [];
    } catch (e) {
      this._patterns = [];
      this._message(
        `Saved patterns could not be read: ${e.message || e}`,
        true,
      );
    }
    this._showPatterns();
  }
  async _readFromLight() {
    if (this._busy) return;
    this._setBusy(true, "Asking the light for its LED count…");
    try {
      await this._ws({
        type: "hello_fairy_ble/studio/read_status",
        address: this._address,
      });
      await this._refreshLights();
      const count = this._light()?.led_count;
      if (count) {
        this._setLedCount(count);
        this._message(`The light reports ${count} LEDs.`);
      } else
        this._message("The light did not report a string LED count.", true);
    } catch (e) {
      this._message(`Could not read the light: ${e.message || e}`, true);
    } finally {
      this._setBusy(false);
    }
  }
  _setLedCount(count) {
    count = Math.max(1, Math.min(this._maxLeds || 500, Math.round(count) || 1));
    if (count === this._ledCount) return;
    this._ledCount = count;
    try {
      localStorage.setItem(this._countKey(), String(count));
    } catch {}
    this._pixels = resize(this._pixels, count);
    this._sel = null;
    this._buildBulbs();
    this._loadPatterns();
    this._updateState();
  }

  // ------------------------------------------------------------- patterns
  _confirmDiscard() {
    return window.confirm("Discard the unsaved changes to this pattern?");
  }
  _newPattern(silent = false) {
    if (!silent && this.dirty && !this._confirmDiscard()) {
      this._showPatterns();
      return;
    }
    this._pixels = resize([], this._ledCount);
    this._motion = "still";
    this._speed = 50;
    this._brightness = 100;
    this._loadedName = null;
    this._sel = null;
    this._undo = [];
    this._redo = [];
    this._saved = this._signature();
    if (this._$) {
      this._$("name").value = "";
      this._buildBulbs();
      this._showMotion();
      this._showPatterns();
      this._updateState();
    }
  }
  _loadPattern(name, silent = false) {
    const p = this._patterns.find((x) => x.name === name);
    if (!p) return;
    if (p.error) {
      this._message(`“${name}” can't be shown here: ${p.error}`, true);
      this._showPatterns();
      return;
    }
    if (!silent && this.dirty && !this._confirmDiscard()) {
      this._showPatterns();
      return;
    }
    this._pixels = resize(p.pixels, this._ledCount);
    this._motion = MOTIONS.includes(p.motion) ? p.motion : "still";
    this._speed = p.speed ?? 50;
    this._brightness = p.brightness ?? 100;
    this._loadedName = name;
    this._sel = null;
    this._undo = [];
    this._redo = [];
    this._saved = this._signature();
    this._$("name").value = name;
    this._buildBulbs();
    this._showMotion();
    this._showPatterns();
    this._updateState();
    this._message(
      p.fill === "stretch" ||
        !/^((h\d+|white|off)(\*\d+)?)(, (h\d+|white|off)(\*\d+)?)*$/.test(
          p.colors,
        )
        ? `Loaded “${name}”. It was written as text in Configure; saving it here stores each LED exactly.`
        : `Loaded “${name}”.`,
    );
  }
  async _save() {
    const name = this._$("name").value.trim();
    if (!name) {
      this._message("Type a name for the pattern first.", true);
      this._$("name").focus();
      return;
    }
    const exists = this._patterns.some((p) => p.name === name);
    let overwrite = name === this._loadedName;
    if (exists && !overwrite) {
      if (!window.confirm(`Replace the saved pattern “${name}”?`)) return;
      overwrite = true;
    }
    this._setBusy(true, "Saving…");
    try {
      const result = await this._ws({
        type: "hello_fairy_ble/strings/save_pattern",
        address: this._address,
        name,
        pixels: this._pixels,
        motion: this._motion,
        speed: this._speed,
        brightness: this._brightness,
        overwrite,
      });
      this._loadedName = result.name;
      this._saved = this._signature();
      this._$("name").value = result.name;
      await this._loadPatterns();
      await this._refreshLights();
      this._message(
        `Saved “${result.name}”. It is in the light's effect list and in Configure. Nothing was sent to the lights.`,
      );
    } catch (e) {
      this._message(`Not saved: ${e.message || e}`, true);
    } finally {
      this._setBusy(false);
    }
  }
  async _delete() {
    const name = this._loadedName;
    if (
      !name ||
      !window.confirm(
        `Delete the saved pattern “${name}”? The lights keep showing what they show now.`,
      )
    )
      return;
    this._setBusy(true, "Deleting…");
    try {
      await this._ws({
        type: "hello_fairy_ble/strings/delete_pattern",
        address: this._address,
        name,
      });
      this._loadedName = null;
      this._saved = "";
      await this._loadPatterns();
      await this._refreshLights();
      this._message(
        `Deleted “${name}”. The editor still holds it if you want to save it again.`,
      );
    } catch (e) {
      this._message(`Not deleted: ${e.message || e}`, true);
    } finally {
      this._setBusy(false);
    }
  }
  async _send() {
    const byName = this._loadedName && !this.dirty;
    const data = byName
      ? { address: this._address, pattern: this._loadedName }
      : {
          address: this._address,
          colors: colorsText(this._pixels),
          fill: "repeat",
          motion: this._motion,
          speed: this._speed,
          brightness: this._brightness,
        };
    this._setBusy(true, "Sending to the lights… this takes a few seconds.");
    try {
      await this._ws({
        type: "call_service",
        domain: "hello_fairy_ble",
        service: "set_string_pattern",
        service_data: data,
      });
      await this._refreshLights();
      this._message(
        byName
          ? `Sent “${this._loadedName}” to the lights.`
          : "Sent to the lights. Save it to keep it as an effect.",
      );
    } catch (e) {
      this._message(`Not sent: ${e.message || e}`, true);
    } finally {
      this._setBusy(false);
    }
  }

  // ------------------------------------------------------------- painting
  _cellIndex(event) {
    const el = this.shadowRoot
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest?.("[data-i]");
    return el && this._$("lights").contains(el) ? Number(el.dataset.i) : null;
  }
  _apply(i, from) {
    if (this._mode === "pick") {
      this._setColor(this._pixels[i]);
      this._setMode("paint");
      this._drag = null;
      return;
    }
    if (this._mode === "select") {
      const a = this._drag.anchor;
      this._sel = { start: Math.min(a, i), end: Math.max(a, i) };
      this._paintBulbs();
      this._updateState();
      return;
    }
    const next = this._drag.pixels;
    const lo = Math.min(from ?? i, i),
      hi = Math.max(from ?? i, i);
    for (let k = lo; k <= hi; k++) next[k] = this._color;
    this._pixels = next.slice();
    this._paintBulbs();
  }
  _startDrag(event) {
    const i = this._cellIndex(event);
    if (i === null || this._busy) return;
    event.preventDefault();
    this._$("lights").setPointerCapture?.(event.pointerId);
    this._drag = {
      anchor: i,
      last: i,
      before: this._pixels,
      pixels: this._pixels.slice(),
    };
    this._apply(i);
  }
  _moveDrag(event) {
    if (!this._drag) return;
    const i = this._cellIndex(event);
    if (i === null || i === this._drag.last) return;
    this._apply(i, this._drag.last);
    this._drag.last = i;
  }
  _endDrag() {
    if (!this._drag) return;
    const before = this._drag.before;
    this._drag = null;
    if (JSON.stringify(before) !== JSON.stringify(this._pixels)) {
      this._undo.push(before);
      if (this._undo.length > HISTORY) this._undo.shift();
      this._redo = [];
    }
    this._updateState();
  }
  _keyCell(event) {
    // Keyboard: Enter/Space on a focused light acts like a single click.
    if (event.detail !== 0) return;
    const i = Number(event.target.closest("[data-i]")?.dataset.i);
    if (Number.isNaN(i)) return;
    this._drag = {
      anchor: this._sel ? this._sel.start : i,
      last: i,
      before: this._pixels,
      pixels: this._pixels.slice(),
    };
    this._apply(i);
    this._endDrag();
  }
  _setColor(value) {
    this._color = value;
    this._showColor();
  }
  _setMode(mode) {
    this._mode = mode;
    for (const b of this.shadowRoot.querySelectorAll("[data-mode]"))
      b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
    this._$("modehelp").textContent = {
      paint:
        "Click a light, or drag across several, to paint them with the current colour.",
      select:
        "Drag across lights to select them. Fill, mirror, flip and shift then work on the selection only; Repeat copies it along the string.",
      pick: "Click a light to pick up its colour.",
    }[mode];
  }

  // ------------------------------------------------------------- rendering
  _render() {
    if (this._$) return;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div class="page"><header class="bar"><button id="menu" class="menu" aria-label="Open sidebar" hidden>☰</button><h1>String Studio</h1><small>Hello Fairy · string lights</small></header><main>
<section class="card" aria-labelledby="h-light"><h2 id="h-light">Light</h2><div class="row"><select id="light" aria-label="Light"></select><span id="ledinfo"></span></div><div id="ledset" class="row" hidden style="margin-top:8px"><label>LEDs <input id="ledcount" type="number" min="1" max="500" step="1"></label><button id="readled">Read from light</button></div><p id="lighthelp" class="help"></p></section>
<section class="card" aria-labelledby="h-pattern"><h2 id="h-pattern">Pattern</h2><div class="row"><select id="pattern" aria-label="Saved pattern to edit"></select><button id="new">New</button></div><div class="row" style="margin-top:8px"><input id="name" type="text" maxlength="64" placeholder="Pattern name" aria-label="Pattern name"><button id="save" class="primary">Save</button><button id="delete" class="danger">Delete</button></div><p class="help"><span id="dirty" class="dirty"></span> Saved patterns appear in the light's effect list and under Settings → Devices &amp; services → Hello Fairy → Configure.</p></section>
<section class="card" aria-labelledby="h-edit"><h2 id="h-edit">Lights</h2><div class="row"><span class="seg" role="group" aria-label="Tool"><button data-mode="paint">🖌 Paint</button><button data-mode="select">⬚ Select</button><button data-mode="pick">💧 Pick colour</button></span><span id="selinfo" class="help" style="margin:0"></span></div><p id="modehelp" class="help"></p><div class="strip" style="margin-top:10px"><div id="lights" class="lights" role="group" aria-label="LEDs along the string, first to last"></div></div>
<div class="colorbar"><div id="current" class="current" role="img"></div><div><label for="hue" class="help" style="margin:0;display:block">Hue <span id="colorlabel"></span></label><input id="hue" class="hue" type="range" min="0" max="180" step="1" aria-label="Hue"></div></div>
<div id="swatches" class="swatches" role="group" aria-label="Colour"></div>
<div class="sat" role="note"><span aria-hidden="true">ⓘ</span><span>These lights show only <strong>fully saturated colours</strong>, <strong>white</strong> or <strong>off</strong>. Pale or pastel tints aren't possible, so there is no saturation control. Use the brightness slider to dim the whole string.</span></div>
<div class="tools" role="group" aria-label="Edit tools"><button id="fill" title="Paint every light (or the selection) with the current colour">Fill all</button><button id="repeat" title="Repeat the selected lights along the whole string">Repeat selection</button><button id="mirror" title="Copy the first half onto the second half, reflected">Mirror</button><button id="flip" title="Reverse the order">Flip</button><button id="left" title="Move every colour one light toward the start" aria-label="Shift left">◀ Shift</button><button id="right" title="Move every colour one light toward the end" aria-label="Shift right">Shift ▶</button><button id="undo">↶ Undo</button><button id="redo">↷ Redo</button><button id="clearsel">Clear selection</button></div></section>
<section class="card" aria-labelledby="h-motion"><h2 id="h-motion">Motion and preview</h2><span id="motions" class="seg" role="group" aria-label="Motion"></span><div class="sliders"><label for="speed">Speed</label><input id="speed" type="range" min="0" max="100" step="1"><output id="speedv"></output><label for="brightness">Brightness</label><input id="brightness" type="range" min="0" max="100" step="1"><output id="brightv"></output></div>
<div class="strip preview" style="margin-top:14px" aria-label="Animated preview"><div id="preview" class="lights"></div></div><p class="help">Preview only: on the lights the speed and the direction of Forward and Backward may differ.</p>
<div class="send"><button id="send" class="primary">Send to lights</button><span class="help" style="margin:0">Uploads this pattern with its motion, speed and brightness.</span></div><div id="status" class="status" role="status" aria-live="polite"></div></section>
</main></div>`;
    this._$ = (id) => this.shadowRoot.getElementById(id);
    const $ = this._$;
    $("menu").hidden = !this._narrow;
    $("menu").onclick = () =>
      this.dispatchEvent(
        new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }),
      );
    $("light").onchange = () => this._selectLight($("light").value);
    $("ledcount").onchange = () =>
      this._setLedCount(Number($("ledcount").value));
    $("readled").onclick = () => this._readFromLight();
    $("pattern").onchange = () =>
      $("pattern").value
        ? this._loadPattern($("pattern").value)
        : this._newPattern();
    $("new").onclick = () => this._newPattern();
    $("save").onclick = () => this._save();
    $("delete").onclick = () => this._delete();
    $("name").oninput = () => this._updateState();
    for (const b of this.shadowRoot.querySelectorAll("[data-mode]"))
      b.onclick = () => this._setMode(b.dataset.mode);
    const lights = $("lights");
    lights.addEventListener("pointerdown", (e) => this._startDrag(e));
    lights.addEventListener("pointermove", (e) => this._moveDrag(e));
    lights.addEventListener("pointerup", () => this._endDrag());
    lights.addEventListener("pointercancel", () => this._endDrag());
    lights.addEventListener("click", (e) => this._keyCell(e));
    $("hue").oninput = () => this._setColor(Number($("hue").value));
    $("swatches").innerHTML = SWATCHES.map(
      ([name, v]) =>
        `<button class="swatch" data-color="${v}" style="--c:${cssColor(v)}"><i></i>${name}</button>`,
    ).join("");
    for (const b of this.shadowRoot.querySelectorAll("[data-color]"))
      b.onclick = () => this._setColor(Number(b.dataset.color));
    const tool = (id, fn) =>
      ($(id).onclick = () => this._edit(fn(this._pixels, this._sel)));
    tool("fill", (p, s) => fill(p, this._color, s));
    tool("repeat", repeatSelection);
    tool("mirror", mirror);
    tool("flip", flip);
    tool("left", (p, s) => shift(p, -1, s));
    tool("right", (p, s) => shift(p, 1, s));
    $("undo").onclick = () => this._history(this._undo, this._redo);
    $("redo").onclick = () => this._history(this._redo, this._undo);
    $("clearsel").onclick = () => {
      this._sel = null;
      this._paintBulbs();
      this._updateState();
    };
    $("motions").innerHTML = MOTIONS.map(
      (m) => `<button data-motion="${m}">${MOTION_LABELS[m]}</button>`,
    ).join("");
    for (const b of this.shadowRoot.querySelectorAll("[data-motion]"))
      b.onclick = () => {
        this._motion = b.dataset.motion;
        this._showMotion();
        this._updateState();
      };
    $("speed").oninput = () => {
      this._speed = Number($("speed").value);
      this._showMotion();
      this._updateState();
    };
    $("brightness").oninput = () => {
      this._brightness = Number($("brightness").value);
      this._showMotion();
      this._updateState();
    };
    $("send").onclick = () => this._send();
    this._setMode("paint");
    this._setColor(this._color);
    this._buildBulbs();
    this._showMotion();
    this._showPatterns();
    this._updateState();
  }
  _history(from, to) {
    if (!from.length) return;
    to.push(this._pixels);
    this._pixels = from.pop();
    this._paintBulbs();
    this._updateState();
  }
  _showLights() {
    if (!this._$) return;
    const $ = this._$;
    $("light").innerHTML = this._lights
      .map(
        (l) =>
          `<option value="${escape(l.address)}" ${l.address === this._address ? "selected" : ""}>${escape(l.name)}${l.profile === "other" ? " (not a string light)" : ""}</option>`,
      )
      .join("");
    $("light").disabled = this._lights.length < 2;
    const light = this._light();
    const known = Boolean(light?.led_count);
    $("ledinfo").textContent = known
      ? `${light.led_count} LEDs, reported by the light`
      : light
        ? "LED count not read yet"
        : "";
    $("ledset").hidden = !light || known;
    $("ledcount").value = this._ledCount;
    $("ledcount").max = this._maxLeds || 500;
    $("lighthelp").textContent =
      light?.profile === "other"
        ? "This light reports a curtain or other non-string profile. Use Curtain Studio for it."
        : light && !known
          ? "Home Assistant reads the LED count the first time it talks to the light. Set it here, or press Read from light (this connects to the light but changes nothing)."
          : light?.current_pattern
            ? `Showing now: “${light.current_pattern}”.`
            : "";
  }
  _showPatterns() {
    if (!this._$) return;
    const light = this._light();
    this._$("pattern").innerHTML =
      `<option value="">${this._loadedName ? "New pattern" : "New pattern (unsaved)"}</option>` +
      this._patterns
        .map(
          (p) =>
            `<option value="${escape(p.name)}" ${p.name === this._loadedName ? "selected" : ""}>${escape(p.name)}${p.name === light?.current_pattern ? " · showing now" : ""}${p.error ? " · can't be shown" : ""}</option>`,
        )
        .join("");
  }
  _buildBulbs() {
    if (!this._$) return;
    const cells = (small) =>
      this._pixels
        .map(
          (_, i) =>
            `<${small ? "span" : "button"} class="cell" data-i="${i}"${small ? "" : ` aria-label="LED ${i + 1}"`}><span class="bulb"></span><span class="n">${!small && (i === 0 || (i + 1) % 5 === 0) ? i + 1 : ""}</span></${small ? "span" : "button"}>`,
        )
        .join("");
    this._$("lights").innerHTML = cells(false);
    this._$("preview").innerHTML = cells(true);
    this._paintBulbs();
  }
  _paintBulb(cell, value, level = 1) {
    const bulb = cell.firstElementChild;
    const off = value === OFF || level <= 0;
    bulb.classList.toggle("off", off);
    bulb.style.setProperty("--c", off ? cssColor(OFF) : cssColor(value));
    bulb.style.setProperty(
      "--g",
      off
        ? "transparent"
        : value === WHITE
          ? "rgba(255,244,220,.55)"
          : `hsl(${value * 2} 100% 55% / .55)`,
    );
    bulb.style.opacity = off ? 1 : String(0.25 + 0.75 * level);
  }
  _paintBulbs() {
    if (!this._$) return;
    const cells = this._$("lights").children;
    this._pixels.forEach((v, i) => {
      const cell = cells[i];
      if (!cell) return;
      this._paintBulb(cell, v);
      const sel = this._sel && i >= this._sel.start && i <= this._sel.end;
      cell.classList.toggle("sel", Boolean(sel));
      cell.setAttribute(
        "aria-label",
        `LED ${i + 1}: ${colorName(v)}${sel ? ", selected" : ""}`,
      );
    });
  }
  _drawPreview(ms) {
    if (!this._$) return;
    const frame = previewFrame(
      this._pixels,
      this._motion,
      this._speed,
      this._brightness,
      ms,
    );
    const cells = this._$("preview").children;
    frame.pixels.forEach(
      (v, i) => cells[i] && this._paintBulb(cells[i], v, frame.level),
    );
  }
  _showColor() {
    if (!this._$) return;
    const v = this._color;
    const cur = this._$("current");
    cur.classList.toggle("off", v === OFF);
    cur.style.setProperty("--c", cssColor(v));
    cur.style.setProperty(
      "--g",
      v === OFF
        ? "transparent"
        : v === WHITE
          ? "rgba(255,244,220,.6)"
          : `hsl(${v * 2} 100% 55% / .6)`,
    );
    cur.setAttribute("aria-label", `Current colour: ${colorName(v)}`);
    this._$("colorlabel").textContent = `· current: ${colorName(v)}`;
    const hue = this._$("hue");
    if (v <= 180) hue.value = v;
    hue.classList.toggle("inactive", v > 180);
    for (const b of this.shadowRoot.querySelectorAll("[data-color]"))
      b.setAttribute("aria-pressed", String(Number(b.dataset.color) === v));
  }
  _showMotion() {
    if (!this._$) return;
    for (const b of this.shadowRoot.querySelectorAll("[data-motion]"))
      b.setAttribute("aria-pressed", String(b.dataset.motion === this._motion));
    this._$("speed").value = this._speed;
    this._$("brightness").value = this._brightness;
    this._$("speedv").textContent = this._speed;
    this._$("brightv").textContent = `${this._brightness}%`;
    this._$("speed").disabled = this._motion === "still";
  }
  _setBusy(busy, text) {
    this._busy = busy;
    if (text) this._message(text);
    this._updateState();
  }
  _message(text, error = false) {
    if (!this._$) return;
    const s = this._$("status");
    s.textContent = text;
    s.classList.toggle("notice", error);
  }
  _updateState() {
    if (!this._$) return;
    const $ = this._$;
    const light = this._light();
    const usable = Boolean(light) && light.profile !== "other";
    const busy = this._busy || this._loading;
    const name = $("name").value.trim();
    $("dirty").textContent = this.dirty
      ? "Unsaved changes."
      : this._loadedName
        ? `Saved as “${this._loadedName}”.`
        : "";
    $("dirty").classList.toggle("on", this.dirty);
    $("save").textContent =
      name && name === this._loadedName ? "Update" : "Save as new";
    $("save").disabled = busy || !usable || !name;
    $("delete").disabled = busy || !this._loadedName;
    $("send").disabled = busy || !usable;
    $("readled").disabled = busy || !light;
    $("new").disabled = busy;
    $("pattern").disabled = busy || !light;
    $("repeat").disabled = !this._sel;
    $("clearsel").disabled = !this._sel;
    $("undo").disabled = !this._undo.length;
    $("redo").disabled = !this._redo.length;
    $("fill").textContent = this._sel ? "Fill selection" : "Fill all";
    $("selinfo").textContent = this._sel
      ? `Selected LEDs ${this._sel.start + 1}–${this._sel.end + 1}`
      : "";
  }
}

if (!customElements.get("hello-fairy-string-studio-panel"))
  customElements.define(
    "hello-fairy-string-studio-panel",
    HelloFairyStringStudioPanel,
  );
