/** Integration-owned Hello Fairy Studio panel, v2.5.1.
 * One sidebar panel for every device type: the device picker chooses the editor.
 * Curtains get the canvas editor, library and native controls; a string light
 * gets the string editor (string-editor.js).
 * Generated with aurora@aurora-smart-home (ha-integration-dev skill)
 * https://github.com/tonylofgren/aurora-smart-home
 */
import { normalizeConfig } from "./editor.js?v=2.5.1";
import "./device-status.js?v=2.5.1";
import "./library.js?v=2.5.1";
import "./native-controls.js?v=2.5.1";
import "./string-editor.js?v=2.5.1";

const escape = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );

// Studio artwork needs a square curtain.
const studioBlocked = (snapshot) =>
  snapshot?.device_info &&
  (!snapshot.diy_supported ||
    snapshot.device_info.columns !== snapshot.device_info.rows);

export class HelloFairyStudioPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._selected = [];
    this._devices = [];
    this._loaded = false;
    this._loading = false;
    this._orientations = {};
    this._savingOrientation = false;
    // What the picker chose: "curtain" (the selected curtains), "string", or
    // "unknown" (a device whose type isn't read yet).
    this._kind = null;
    this._stringAddress = null;
    this._unknownAddress = null;
    // Devices this page has already tried to identify on its own.
    this._autoTried = new Set();
  }
  connectedCallback() {
    this._render();
    if (this._hass && !this._loaded) this._load();
  }
  set hass(hass) {
    this._hass = hass;
    if (this._canvas) this._canvas.hass = hass;
    if (this._$) {
      this._$("library").hass = hass;
      this._$("native-controls").hass = hass;
      this._$("string-editor").hass = hass;
    }
    if (this.isConnected && !this._loaded && !this._loading) this._load();
  }
  set narrow(value) {
    this._narrow = value;
    if (this._$) this._$("menu").hidden = !value;
  }
  set panel(value) {
    this._panel = value;
    // The /hello-fairy-strings alias opens the Studio on a string light.
    this._initialKind = value?.config?.initial_kind;
  }
  _render() {
    if (this._$) return;
    this.shadowRoot.innerHTML = `<style>
      :host{display:block;height:100%;background:var(--primary-background-color,#eef2f4);color:var(--primary-text-color,#172536);font:14px/1.5 var(--paper-font-body1_-_font-family,system-ui,sans-serif)}*{box-sizing:border-box}.page{height:100%;overflow:auto}.bar{display:flex;align-items:center;gap:14px;height:64px;padding:0 24px;background:var(--app-header-background-color,var(--primary-color,#087f73));color:var(--app-header-text-color,#fff)}h1{font-size:20px;font-weight:500;margin:0}.bar small{margin-left:auto}main{max-width:1120px;margin:auto;padding:24px}.layout{background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#dce5e7);border-radius:14px;padding:14px 18px;margin-bottom:18px}summary{font-weight:600;cursor:pointer;min-height:28px}.help{color:var(--secondary-text-color,#526373);font-size:13px;margin:8px 0 12px}.devices{display:grid;gap:8px}.device{display:flex;align-items:center;gap:8px;flex-wrap:wrap;border-bottom:1px solid var(--divider-color,#dce5e7);padding:7px 0}label{display:flex;align-items:center;gap:8px;flex:1;min-width:180px;min-height:44px}input{width:20px;height:20px}button{font:inherit;min-height:44px;padding:7px 12px;border-radius:8px;color:inherit;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#dce5e7);cursor:pointer}button:disabled{opacity:.45;cursor:default}button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #3998df;outline-offset:2px}.orientation-row{gap:10px 16px}.orientation-name{flex:1 1 220px;min-width:0;overflow-wrap:anywhere}.orientation-controls{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap}.orientation-field{flex:0 0 auto;min-width:0;white-space:nowrap}.orientation-field input[type=number]{width:56px;height:36px;font:inherit;padding:4px 6px;border-radius:8px;color:inherit;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#dce5e7)}.hidden-edges{flex-basis:100%}.orientation-field select{font:inherit;min-height:36px;padding:4px 8px;border-radius:8px;color:inherit;background:var(--card-background-color,#fff);border:1px solid var(--divider-color,#dce5e7)}.position{font-size:12px;color:var(--secondary-text-color,#526373)}.move{display:flex;gap:6px}#refresh{margin-top:12px}.notice{color:var(--error-color,#b42318);font-size:13px}a{color:var(--primary-color,#087f73)}.empty{padding:24px;background:var(--card-background-color,#fff);border-radius:14px}.menu{color:inherit;background:transparent;border:0;font-size:24px;padding:0 8px}[hidden]{display:none!important}.group{font-weight:600;margin:10px 0 0}.group label{font-weight:600}.identify{min-height:36px;padding:4px 10px}#identifying h2{font-size:16px;margin:0}#connection{margin:8px 0 18px;color:var(--secondary-text-color,#526373)}
      @media(max-width:600px){main{padding:12px}.bar{padding:0 12px}.bar small{display:none}.layout{padding:12px}.move button{padding:7px 10px}}
    </style><div class="page"><header class="bar"><button id="menu" class="menu" aria-label="Open sidebar" hidden>☰</button><h1>Hello Fairy Studio</h1><small>Hello Fairy · 2.5.1</small></header><main><details class="layout"><summary id="summary">Your Hello Fairy devices</summary><p class="help">Pick what to edit. The editor below follows your choice. Curtains: tick the curtains to use together; their numbered order is left to right, and changing it starts a blank canvas. String lights: pick one.</p><div id="devices" class="devices"></div><button id="refresh">Refresh devices</button><div id="orientation-settings"></div><p class="help">To add another light, use <a href="/config/integrations">Settings → Devices &amp; services</a> and add Hello Fairy Bluetooth Lights.</p><div id="layout-message" class="notice" role="alert"></div></details><div id="connection" role="status" aria-live="polite">Finding your Hello Fairy devices…</div><section id="identifying" class="layout" hidden aria-labelledby="identifying-title"><h2 id="identifying-title">Identifying device…</h2><p class="help">The editor opens once the light reports whether it is a curtain or a string light. Reading the type changes nothing on the light.</p><div id="identify-devices" class="devices"></div><div id="identify-message" class="help" role="status" aria-live="polite"></div></section><div id="curtain-area"><hello-fairy-device-status id="device-status"></hello-fairy-device-status><hello-fairy-native-controls id="native-controls"></hello-fairy-native-controls><div id="editor"></div><hello-fairy-design-library id="library"></hello-fairy-design-library></div><hello-fairy-string-editor id="string-editor" hidden></hello-fairy-string-editor></main></div>`;
    this._$ = (id) => this.shadowRoot.getElementById(id);
    this._$("refresh").onclick = () => this._load();
    this._$("menu").hidden = !this._narrow;
    this._$("menu").onclick = () =>
      this.dispatchEvent(
        new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }),
      );
    this.addEventListener("studio-library-updated", (event) => {
      this._orientations = structuredClone(event.detail?.orientations || {});
      if (this._canvas) this._canvas._orientations = this._orientations;
      if (!this._savingOrientation) this._showOrientations();
      this._updateBusy();
    });
    this.addEventListener("studio-library-busy", (event) => {
      this._libraryImportBusy = Boolean(event.detail?.busy);
      if (this._canvas) this._canvas.externalBusy = this._libraryImportBusy;
      this._$("device-status").externalBusy = this._libraryImportBusy;
      this._updateBusy();
    });
    this.addEventListener("studio-busy", () => this._updateBusy());
    this.addEventListener("studio-apply-layout", (event) =>
      this._applySavedLayout(event.detail),
    );
    this.addEventListener("studio-sent", () => {
      this._load();
      this._$("library").refresh();
    });
    this.addEventListener("studio-devices-changed", () => this._load());
  }
  _storageKey() {
    return `hello_fairy_ble.studio.layout.${this._hass?.user?.id || "user"}`;
  }
  _kindKey() {
    return `hello_fairy_ble.studio.editing.${this._hass?.user?.id || "user"}`;
  }
  /** Curtains, plus devices not identified yet (so saved layouts survive a restart). */
  _curtains() {
    return this._devices.filter((d) => d.kind !== "string");
  }
  _kindOf(address) {
    return this._devices.find((d) => d.address === address)?.kind;
  }
  /** Chosen devices whose type isn't known yet. */
  _pending() {
    const chosen =
      this._kind === "string"
        ? [this._stringAddress]
        : this._kind === "unknown"
          ? [this._unknownAddress]
          : this._kind === "curtain"
            ? this._selected
            : [];
    return chosen.filter((a) => a && this._kindOf(a) === "unknown");
  }
  _strings() {
    return this._devices.filter((d) => d.kind === "string");
  }
  _savedEditing() {
    try {
      const saved = JSON.parse(localStorage.getItem(this._kindKey()) || "null");
      if (saved && typeof saved === "object") return saved;
    } catch {}
    return {};
  }
  /** Curtains or a string light: decided by the picker, remembered per user. */
  _chooseKind() {
    const strings = this._strings();
    const saved = this._loaded ? {} : this._savedEditing();
    const wanted = this._loaded
      ? this._kind
      : this._initialKind || saved.kind || null;
    const address = this._stringAddress || saved.string;
    // A remembered string light may not be identified yet after a restart.
    const kind = this._kindOf(address);
    this._stringAddress =
      kind === "string" || kind === "unknown"
        ? address
        : strings[0]?.address || null;
    if (wanted === "string" && this._stringAddress) return "string";
    if (this._selected.length || !this._stringAddress) return "curtain";
    return "string";
  }
  _savedSelection() {
    try {
      const saved = JSON.parse(
        localStorage.getItem(this._storageKey()) || "null",
      );
      if (Array.isArray(saved))
        return saved
          .filter(
            (address, i) =>
              typeof address === "string" &&
              saved.indexOf(address) === i &&
              this._curtains().some((d) => d.address === address),
          )
          .slice(0, 8);
    } catch {}
    return [];
  }
  _remember() {
    try {
      localStorage.setItem(this._storageKey(), JSON.stringify(this._selected));
      localStorage.setItem(
        this._kindKey(),
        JSON.stringify({ kind: this._kind, string: this._stringAddress }),
      );
    } catch {
      /* Layout still works if browser storage is unavailable. */
    }
  }
  async _load() {
    if (this._loading || this._canvas?._busy || this._canvas?._loading) return;
    this._loading = true;
    this._updateBusy();
    try {
      const result = await this._hass.callWS({
        type: "hello_fairy_ble/studio/devices",
      });
      if (!Array.isArray(result.curtains))
        throw new Error("The integration returned an invalid device list.");
      this._devices = result.curtains.map((d) => ({
        ...normalizeConfig({ curtains: [d] }).curtains[0],
        discovered: Boolean(d.discovered),
        snapshot: d.snapshot,
        kind: ["string", "curtain"].includes(d.kind) ? d.kind : "unknown",
        led_count: d.led_count ?? null,
        current_pattern: d.current_pattern ?? null,
      }));
      const curtains = this._curtains();
      const next = (
        this._loaded ? this._selected : this._savedSelection()
      ).filter((a) => curtains.some((d) => d.address === a));
      if (!this._loaded) this._restoredCurtainLayout = next.length > 0;
      this._selected = next.length
        ? next
        : [
            ...curtains.filter((d) => d.kind === "curtain"),
            ...curtains.filter((d) => d.kind !== "curtain"),
          ]
            .slice(0, 1)
            .map((d) => d.address);
      this._kind =
        this._loaded && this._kind === "unknown"
          ? "unknown"
          : this._chooseKind();
      this._resolveKind();
      this._loaded = true;
      this._remember();
      this._showLayout();
      this._showEditor();
    } catch (e) {
      this._$("connection").textContent =
        `Devices could not be loaded: ${e.message || String(e)}. Check that the updated integration is loaded and you are signed in as an administrator, then press Refresh devices.`;
    } finally {
      this._loading = false;
      this._updateBusy();
    }
    this._autoIdentify();
  }
  /** Once devices report their type, move each choice to the editor it needs. */
  _resolveKind() {
    if (this._kind === "unknown") {
      const kind = this._kindOf(this._unknownAddress);
      if (kind === "string") {
        this._kind = "string";
        this._stringAddress = this._unknownAddress;
      } else if (kind === "curtain") {
        this._kind = "curtain";
        this._selected = [this._unknownAddress];
      } else if (!kind) {
        this._kind = this._chooseKind();
      }
    }
    if (
      this._kind === "string" &&
      this._kindOf(this._stringAddress) === "curtain"
    ) {
      this._kind = "curtain";
      this._selected = [this._stringAddress];
      this._stringAddress = this._strings()[0]?.address || null;
    }
    if (this._kind === "curtain") {
      // A device in the layout turned out to be a string light: it leaves the layout.
      const strings = this._selected.filter(
        (a) => this._kindOf(a) === "string",
      );
      this._selected = this._selected.filter(
        (a) => this._kindOf(a) && this._kindOf(a) !== "string",
      );
      if (!this._selected.length && (strings[0] || this._stringAddress)) {
        this._kind = "string";
        this._stringAddress = strings[0] || this._stringAddress;
      }
    }
  }
  /** Read the type of chosen, discoverable devices once per page load. */
  _autoIdentify() {
    if (this._isBusy() || this._loading) return;
    const address = this._pending().find(
      (a) =>
        !this._autoTried.has(a) &&
        this._devices.find((d) => d.address === a)?.discovered,
    );
    if (!address) return;
    this._autoTried.add(address);
    this._identify(address);
  }
  _showLayout() {
    const strings = this._strings();
    const curtains = this._curtains();
    const both =
      strings.length > 0 && curtains.some((d) => d.kind === "curtain");
    const stringLight = strings.find((d) => d.address === this._stringAddress);
    const names = this._selected.map(
      (a) => this._devices.find((d) => d.address === a)?.name || a,
    );
    const pending = this._pending();
    const restored = this._kind === "curtain" && this._restoredCurtainLayout;
    this._$("summary").textContent =
      pending.length && !restored
        ? `Identifying: ${pending.map((a) => this._devices.find((d) => d.address === a)?.name || a).join(", ")}`
        : this._kind === "string" && stringLight
          ? `Editing string light: ${stringLight.name}`
          : names.length
            ? `Display layout: ${names.join(" → ")}`
            : "Your Hello Fairy devices";
    // Open the picker while there is a choice of editors to make.
    if (both && !this._pickerShown) {
      this._$("summary").parentElement.open = true;
      this._pickerShown = true;
    }
    // Selected curtains are listed in their physical order, followed by unused devices.
    const known = curtains.filter((d) => d.kind === "curtain");
    const unknown = curtains.filter(
      (d) => d.kind !== "curtain" && !(restored && pending.includes(d.address)),
    );
    const order = [
      ...this._selected.filter(
        (a) => restored || this._kindOf(a) === "curtain",
      ),
      ...known
        .filter((d) => !this._selected.includes(d.address))
        .map((d) => d.address),
    ];
    const curtainRows = order
      .map((address) => {
        const d = this._devices.find((d) => d.address === address),
          i = this._selected.indexOf(address);
        const note = studioBlocked(d.snapshot)
          ? ' <span class="position">· DIY unavailable for this device type</span>'
          : !d.discovered
            ? ' <span class="position">· waiting for Bluetooth discovery</span>'
            : d.kind === "unknown"
              ? ' <span class="position">· type not read yet</span>'
              : "";
        return `<div class="device"><label><input type="checkbox" data-address="${escape(address)}" ${i >= 0 && this._kind === "curtain" ? "checked" : ""}><span>${escape(d.name)}${note}</span></label>${i >= 0 && this._kind === "curtain" ? `<span class="position">${i + 1}${i === 0 ? " · leftmost" : ""}</span><div class="move"><button data-move="-1" data-address="${escape(address)}" aria-label="Move ${escape(d.name)} left" ${i === 0 ? "disabled" : ""}>←</button><button data-move="1" data-address="${escape(address)}" aria-label="Move ${escape(d.name)} right" ${i === this._selected.length - 1 ? "disabled" : ""}>→</button></div>` : ""}</div>`;
      })
      .join("");
    const stringRows = strings
      .map(
        (d) =>
          `<div class="device"><label><input type="radio" name="editing" data-string="${escape(d.address)}" ${this._kind === "string" && d.address === this._stringAddress ? "checked" : ""}><span>${escape(d.name)} <span class="position">· ${d.led_count ? `${d.led_count} LEDs` : "string light"}${d.current_pattern ? ` · showing “${escape(d.current_pattern)}”` : ""}</span></span></label></div>`,
      )
      .join("");
    const unknownRows = unknown
      .map(
        (d) =>
          `<div class="device"><label><input type="radio" name="editing" data-unknown="${escape(d.address)}" ${pending.includes(d.address) ? "checked" : ""}><span>${escape(d.name)} <span class="position">· ${d.discovered ? "type not read yet" : "waiting for Bluetooth discovery"}</span></span></label>${this._identifyButton(d)}</div>`,
      )
      .join("");
    this._$("devices").innerHTML =
      (order.length
        ? `${both ? `<div class="group"><label><input type="radio" name="editing" data-kind="curtain" ${this._kind === "curtain" && !pending.length ? "checked" : ""}>Curtains</label></div>` : ""}${curtainRows}`
        : "") +
      (strings.length
        ? `<div class="group">String lights</div>${stringRows}`
        : "") +
      (unknown.length
        ? `<div class="group">Not identified yet</div>${unknownRows}`
        : "");
    for (const checkbox of this.shadowRoot.querySelectorAll(
      "input[data-address]",
    ))
      checkbox.onchange = () => {
        const a = checkbox.dataset.address;
        if (this._kind !== "curtain") {
          // Ticking a curtain switches the editor to curtains with that layout.
          const layout = this._selected.includes(a) ? this._selected : [a];
          if (!this._setKind("curtain", layout)) this._showLayout();
          return;
        }
        this._requestLayout(
          checkbox.checked
            ? [...this._selected, a]
            : this._selected.filter((v) => v !== a),
        );
      };
    for (const b of this.shadowRoot.querySelectorAll("[data-move]"))
      b.onclick = () => {
        const next = this._selected.slice(),
          i = next.indexOf(b.dataset.address),
          j = i + Number(b.dataset.move);
        [next[i], next[j]] = [next[j], next[i]];
        this._requestLayout(next);
      };
    const curtainRadio = this.shadowRoot.querySelector("[data-kind=curtain]");
    if (curtainRadio)
      curtainRadio.onchange = () => {
        const layout = this._selected.length
          ? this._selected
          : known.slice(0, 1).map((d) => d.address);
        if (!this._setKind("curtain", layout)) this._showLayout();
      };
    for (const radio of this.shadowRoot.querySelectorAll("[data-string]"))
      radio.onchange = () => {
        if (!this._setKind("string", null, radio.dataset.string))
          this._showLayout();
      };
    for (const radio of this.shadowRoot.querySelectorAll("[data-unknown]"))
      radio.onchange = () => {
        if (!this._setKind("unknown", null, radio.dataset.unknown))
          this._showLayout();
      };
    this._bindIdentify();
    this._showOrientations();
    this._updateBusy();
  }
  _identifyButton(d) {
    return d.discovered
      ? `<button class="identify" data-identify="${escape(d.address)}" title="Asks the light for its type. Changes nothing on the light.">Read device type</button>`
      : "";
  }
  _bindIdentify() {
    for (const b of this.shadowRoot.querySelectorAll("[data-identify]"))
      b.onclick = () => this._identify(b.dataset.identify);
  }
  /** Switch the editor area; returns false when it can't switch right now. */
  _setKind(kind, layout = null, address = null) {
    if (this._isBusy()) return false;
    if (kind === "unknown") {
      if (this._kindOf(address) !== "unknown") return false;
      this._unknownAddress = address;
      this._kind = "unknown";
      this._remember();
      this._showLayout();
      this._showEditor();
      // Picking the device is a request to identify it, even after a failed try.
      this._autoTried.delete(address);
      this._autoIdentify();
      return true;
    }
    if (kind === "string") {
      const light = this._strings().find((d) => d.address === address);
      if (!light || !this._$("string-editor").setLight(light)) return false;
      this._stringAddress = address;
      this._kind = "string";
    } else {
      const previous = this._kind;
      this._kind = "curtain";
      if (
        layout &&
        JSON.stringify(layout) !== JSON.stringify(this._selected) &&
        !this._requestLayout(layout)
      ) {
        this._kind = previous;
        return false;
      }
    }
    this._remember();
    this._showLayout();
    this._showEditor();
    return true;
  }
  async _identify(address) {
    if (this._isBusy()) return;
    this._identifying = true;
    this._updateBusy();
    const name =
      this._devices.find((d) => d.address === address)?.name || address;
    const message = this._$(
      this._pending().includes(address) ? "identify-message" : "layout-message",
    );
    const say = (text) => {
      message.textContent = text;
    };
    say(`Asking ${name} for its type…`);
    try {
      await this._hass.callWS({
        type: "hello_fairy_ble/studio/read_status",
        address,
      });
      say(`${name}: device type read. Nothing on the light was changed.`);
    } catch (e) {
      say(
        `${name} could not be read: ${e.message || String(e)}. Check that it is powered and in Bluetooth range, then press Read device type.`,
      );
    } finally {
      this._identifying = false;
      await this._load();
    }
  }
  _applySavedLayout(detail) {
    const addresses = detail?.addresses;
    if (
      !Array.isArray(addresses) ||
      addresses.some((a) => typeof a !== "string")
    ) {
      this._$("library")._message("This saved layout is invalid.");
      return false;
    }
    const next = addresses.map((a) => a.trim().toUpperCase());
    if (
      new Set(next).size !== next.length ||
      next.some((a) => !this._devices.some((d) => d.address === a))
    ) {
      this._$("library")._message(
        "This layout contains duplicate or unloaded curtains. Load its devices in HA first.",
      );
      return false;
    }
    const applied = this._requestLayout(next);
    this._$("library")._message(
      applied
        ? `Layout “${detail.name || "saved layout"}” selected. Nothing was sent to the lights.`
        : "Layout unchanged.",
    );
    return applied;
  }
  _requestLayout(next) {
    if (this._isBusy()) {
      this._showLayout();
      return false;
    }
    if (!next.length || next.length > 8) {
      this._$("layout-message").textContent =
        "Choose between one and eight curtains.";
      this._showLayout();
      return false;
    }
    const sizes = new Set(
      next.map((a) => {
        const d = this._devices.find((item) => item.address === a);
        return `${d?.columns || 20}x${d?.rows || 20}`;
      }),
    );
    if (sizes.size > 1) {
      this._$("layout-message").textContent =
        "Curtains in one layout must have the same LED dimensions.";
      this._showLayout();
      return false;
    }
    if (JSON.stringify(next) === JSON.stringify(this._selected)) return true;
    if (
      (this._canvas?._pixels.some((p) => p !== 254) ||
        this._canvas?._animationFrames?.some(Boolean)) &&
      !window.confirm(
        "Changing the curtain layout clears this preview and saved animation pictures. Save your pictures first if you want to keep them. Continue?",
      )
    ) {
      this._showLayout();
      return false;
    }
    this._selected = next;
    this._$("layout-message").textContent = "";
    this._remember();
    this._showLayout();
    this._showEditor();
    return true;
  }
  _isBusy() {
    return Boolean(
      this._libraryImportBusy ||
        this._identifying ||
        this._canvas?._busy ||
        this._canvas?._loading ||
        this._$("device-status")?._busy ||
        this._$("native-controls")?._busy ||
        this._$("string-editor")?.busy,
    );
  }
  /** Show the editor for what the picker chose; the other one keeps its state. */
  _showEditor() {
    const pending = this._pending();
    const restored = this._kind === "curtain" && this._restoredCurtainLayout;
    this._$("identifying").hidden = !pending.length;
    if (pending.length) {
      this._$("identifying").querySelector(".help").textContent = restored
        ? "You can edit your saved layout below. Read the device types, or remove unread lights from the layout, to send a design."
        : "The editor opens once the light reports whether it is a curtain or a string light. Reading the type changes nothing on the light.";
      this._$("identify-devices").innerHTML = pending
        .map((a) => {
          const d = this._devices.find((d) => d.address === a);
          return `<div class="device"><span>${escape(d.name)} <span class="position">· ${d.discovered ? "type not read yet" : "waiting for Bluetooth discovery"}</span></span>${d.discovered ? this._identifyButton(d) : '<button class="identify" data-recheck title="Looks again for lights Home Assistant has discovered.">Check again</button>'}</div>`;
        })
        .join("");
      this._bindIdentify();
      for (const b of this.shadowRoot.querySelectorAll("[data-recheck]"))
        b.onclick = () => this._load();
      if (!restored) {
        this._$("curtain-area").hidden = true;
        this._$("string-editor").hidden = true;
        this._$("connection").textContent = "";
        this._showOrientations();
        return;
      }
    } else {
      this._$("identify-message").textContent = "";
    }
    const strings = this._kind === "string";
    this._$("curtain-area").hidden = strings;
    this._$("string-editor").hidden = !strings;
    if (strings) {
      const light = this._strings().find(
        (d) => d.address === this._stringAddress,
      );
      const editor = this._$("string-editor");
      editor.hass = this._hass;
      editor.setLight(light);
      this._$("connection").textContent =
        "Paint the lights, choose motion, speed and brightness, then Send to lights or Save.";
      this._showOrientations();
      return;
    }
    this._showCanvas();
    this._$("connection").textContent = pending.length
      ? ""
      : this._devices.length
        ? "Choose Picture or Animation, pick a pattern or image, set movement and speed, then Send design."
        : "No loaded Hello Fairy devices. Add or enable the integration, then press Refresh devices.";
    this._showOrientations();
  }
  _showCanvas() {
    if (!this._selected.length) {
      this._canvas?.remove();
      this._canvas = null;
      this._layoutSignature = null;
      this._$("native-controls").devices = [];
      this._$("library").addresses = [];
      this._$("library").editor = null;
      this._$("editor").innerHTML =
        '<div class="empty">Your image editor will appear here when a Hello Fairy curtain is loaded.</div>';
      return;
    }
    if (!this._canvas) {
      this._$("editor").replaceChildren();
      this._canvas = document.createElement("hello-fairy-canvas-editor");
      this._$("editor").append(this._canvas);
    }
    const curtains = this._selected.map((a) =>
      this._devices.find((d) => d.address === a),
    );
    const identified = curtains.filter((d) => d.kind === "curtain");
    const signature = JSON.stringify(
      curtains.map(({ address, name, columns, rows }) => ({
        address,
        name,
        columns: columns || 20,
        rows: rows || 20,
      })),
    );
    if (signature !== this._layoutSignature) {
      this._canvas.setConfig({ title: "Curtain editor", curtains });
      this._layoutSignature = signature;
    }
    this._canvas._capabilityBlocked = curtains.some((c) =>
      studioBlocked(c.snapshot),
    );
    this._canvas._animationMaxFrames =
      curtains.length === 1
        ? (curtains[0].snapshot?.animation_max_frames ?? 2)
        : 2;
    this._canvas._orientations = this._orientations;
    this._canvas.hass = this._hass;
    this._$("device-status").hass = this._hass;
    this._$("device-status").devices = identified;
    this._$("device-status").hidden = !identified.length;
    this._$("native-controls").hass = this._hass;
    this._$("native-controls").devices = identified;
    this._$("native-controls").hidden = !identified.length;
    const library = this._$("library");
    library.hass = this._hass;
    library.editor = this._canvas;
    library.addresses = this._selected.slice();
    library.disabled =
      this._canvas._capabilityBlocked || identified.length !== curtains.length;
  }
  _showOrientations() {
    if (!this._$) return;
    this._$("orientation-settings").innerHTML =
      this._selected.length &&
      this._kind === "curtain" &&
      !this._pending().length
        ? `<p class="help"><strong>Installation corrections</strong> are saved in Home Assistant per curtain. They apply to future Studio uploads, favorites, playlists, messages and clocks. The canvas stays in artwork coordinates; hidden edges are counted on the canvas and shaded there. Native movement directions are not remapped.</p>${this._selected
            .map((address) => {
              const device = this._devices.find((d) => d.address === address);
              const name = device?.name || address;
              const cols = device?.columns || 20;
              const rows = device?.rows || 20;
              const o = this._orientations[address] || {};
              return `<div class="device orientation-row"><span class="orientation-name">${escape(name)}</span><div class="orientation-controls"><label class="orientation-field">Rotate <select data-orientation="rotation" data-curtain="${escape(address)}" aria-label="Rotate ${escape(name)}">${[0, 90, 180, 270].map((v) => `<option value="${v}" ${v === (o.rotation || 0) ? "selected" : ""}>${v}° clockwise</option>`).join("")}</select></label><label class="orientation-field"><input type="checkbox" data-orientation="flip_h" data-curtain="${escape(address)}" ${o.flip_h ? "checked" : ""}>Flip left/right</label><label class="orientation-field"><input type="checkbox" data-orientation="flip_v" data-curtain="${escape(address)}" ${o.flip_v ? "checked" : ""}>Flip up/down</label></div><div class="orientation-controls hidden-edges" title="Columns and rows that cannot be seen (a shortened curtain or a window frame), counted on the editor canvas. Hidden LEDs stay off; pictures, messages and clocks fit the rest."><span class="orientation-field">Hidden edges</span>${[
                ["hide_left", "Left"],
                ["hide_right", "Right"],
                ["hide_top", "Top"],
                ["hide_bottom", "Bottom"],
              ]
                .map(
                  ([key, label]) =>
                    `<label class="orientation-field">${label} <input type="number" min="0" max="${key === "hide_left" || key === "hide_right" ? cols - 1 : rows - 1}" step="1" data-orientation="${key}" data-curtain="${escape(address)}" aria-label="${label} hidden ${key === "hide_left" || key === "hide_right" ? "columns" : "rows"} on ${escape(name)}" value="${o[key] || 0}"></label>`,
                )
                .join("")}</div></div>`;
            })
            .join("")}`
        : "";
    for (const field of this.shadowRoot.querySelectorAll("[data-orientation]"))
      field.onchange = () => this._saveOrientation(field.dataset.curtain);
    this._updateBusy();
  }
  async _saveOrientation(address) {
    if (this._savingOrientation) return;
    const fields = Array.from(
      this.shadowRoot.querySelectorAll("[data-orientation]"),
    ).filter((el) => el.dataset.curtain === address);
    const value = { address };
    for (const field of fields)
      value[field.dataset.orientation] =
        field.type === "checkbox" ? field.checked : Number(field.value);
    this._savingOrientation = true;
    this._updateBusy();
    try {
      const result = await this._hass.callWS({
        type: "hello_fairy_ble/studio/library",
        action: "save_orientation",
        payload: value,
      });
      this._orientations = result.orientations || {};
      if (this._canvas) this._canvas._orientations = this._orientations;
      if (this._$("library")._data)
        this._$("library")._data.orientations = this._orientations;
      this._$("layout-message").textContent =
        "Installation correction saved. Nothing was sent to the lights.";
      await this._$("library").refresh();
    } catch (e) {
      this._$("layout-message").textContent = e.message || String(e);
    } finally {
      this._savingOrientation = false;
      this._showOrientations();
      this._updateBusy();
    }
  }
  _updateBusy() {
    if (!this._$) return;
    this._$("identifying-title").textContent = this._identifying
      ? "Identifying device…"
      : "Device types needed";
    this._$("library").editorBusy = Boolean(
      this._canvas?._busy ||
        this._canvas?._loading ||
        this._$("device-status")?._busy ||
        this._$("native-controls")?._busy,
    );
    const busy = this._loading || this._savingOrientation || this._isBusy();
    const nativeBusy = Boolean(this._$("native-controls")?._busy);
    if (this._canvas)
      this._canvas.externalBusy = Boolean(
        this._libraryImportBusy || nativeBusy || this._pending().length,
      );
    this._$("device-status").externalBusy = Boolean(
      this._libraryImportBusy || nativeBusy,
    );
    this._$("native-controls").externalBusy = Boolean(
      this._libraryImportBusy ||
        this._canvas?._busy ||
        this._canvas?._loading ||
        this._$("device-status")?._busy,
    );
    this._$("refresh").disabled = Boolean(busy);
    for (const input of this.shadowRoot.querySelectorAll("[data-orientation]"))
      input.disabled = Boolean(busy || this._$("library").running);
    for (const input of this.shadowRoot.querySelectorAll(
      "input[data-address], input[name=editing], [data-identify], [data-recheck]",
    ))
      input.disabled = Boolean(busy);
    for (const b of this.shadowRoot.querySelectorAll("[data-move]")) {
      const i = this._selected.indexOf(b.dataset.address),
        j = i + Number(b.dataset.move);
      b.disabled = Boolean(busy) || j < 0 || j >= this._selected.length;
    }
  }
}
if (!customElements.get("hello-fairy-studio-panel"))
  customElements.define("hello-fairy-studio-panel", HelloFairyStudioPanel);
