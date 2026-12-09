// First-time identification and restoring a saved curtain layout when reads fail.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const assets = path.resolve(
  __dirname,
  "../../custom_components/hello_fairy_ble/frontend",
);
// ?devices=<json> sets the devices; each has `actual` (what a read reports)
// and optionally `fail` (the read fails). Reads wait for window.release().
const html = `<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><hello-fairy-studio-panel></hello-fairy-studio-panel><script type="module">
import '/panel.js';
const params=new URLSearchParams(location.search);
window.devices=JSON.parse(params.get('devices'));
if(params.get('saved'))localStorage.setItem('hello_fairy_ble.studio.layout.test-admin',params.get('saved'));
if(params.get('editing'))localStorage.setItem('hello_fairy_ble.studio.editing.test-admin',params.get('editing'));
window.requests=[];window.confirm=()=>true;
let gate;window.release=()=>gate?.();
const snap={reported:null,last_upload:null,pixel_readback:false};
const panel=document.querySelector('hello-fairy-studio-panel');window.panel=panel;
panel.hass={user:{id:'test-admin'},services:{hello_fairy_ble:{set_frame:{}}},callService:async()=>{},callWS:async r=>{requests.push(structuredClone(r));
 if(r.type==='hello_fairy_ble/studio/devices')return {version:'test',curtains:devices.map(d=>({name:d.name,address:d.address,discovered:d.discovered!==false,snapshot:snap,kind:d.kind,led_count:d.kind==='string'?50:null,current_pattern:null}))};
 if(r.type==='hello_fairy_ble/studio/read_status'){await new Promise(resolve=>gate=resolve);const d=devices.find(d=>d.address===r.address);if(d.fail)throw new Error('No fresh report');d.kind=d.actual;return snap;}
 if(r.type==='hello_fairy_ble/studio/library')return {designs:[],playlist:{items:[],loop:false},status:{state:'stopped',message:'Playlist stopped'}};
 if(r.type==='hello_fairy_ble/strings/patterns')return {patterns:[]};
 throw new Error('unexpected '+r.type);}};
</script>`;
const server = http.createServer((req, res) => {
  const name = req.url.split("?")[0];
  if (
    /^\/[a-z-]+\.js$/.test(name) &&
    fs.existsSync(path.join(assets, name.slice(1)))
  ) {
    res.setHeader("Content-Type", "text/javascript");
    res.end(fs.readFileSync(path.join(assets, name.slice(1))));
  } else {
    res.setHeader("Content-Type", "text/html");
    res.end(html);
  }
});
const A = "AA:BB:CC:DD:EE:0A",
  B = "AA:BB:CC:DD:EE:0B",
  S = "AA:BB:CC:DD:EE:0C";
let browser;
let count = 0;
async function check(name, fn) {
  await fn();
  count++;
  console.log("PASS", name);
}
(async () => {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  browser = await chromium.launch({
    headless: true,
    channel: process.env.PW_CHANNEL || undefined,
  });
  const base = "http://127.0.0.1:" + server.address().port;
  const errors = [];
  async function open(devices, extra = {}) {
    const page = await browser.newPage({
      viewport: { width: 1100, height: 900 },
    });
    page.on("pageerror", (error) => errors.push(error.message));
    const query = new URLSearchParams({
      devices: JSON.stringify(devices),
      ...extra,
    });
    await page.goto(`${base}/?${query}`);
    const studio = page.locator("hello-fairy-studio-panel");
    await studio.locator("#identifying, #string-editor").first().waitFor({
      state: "attached",
    });
    await page.waitForFunction(() => panel._loaded);
    return { page, studio };
  }
  const shown = (studio) =>
    studio.evaluate((el) => ({
      identifying: !el.shadowRoot.getElementById("identifying").hidden,
      curtain: !el.shadowRoot.getElementById("curtain-area").hidden,
      string: !el.shadowRoot.getElementById("string-editor").hidden,
    }));
  const reads = (page) =>
    page.evaluate(
      () =>
        requests.filter((r) => r.type === "hello_fairy_ble/studio/read_status")
          .length,
    );

  await check(
    "An unread string light shows neither editor, is read on its own, then opens the string editor",
    async () => {
      const { page, studio } = await open([
        { name: "Deck", address: S, kind: "unknown", actual: "string" },
      ]);
      await page.waitForFunction(() =>
        requests.some((r) => r.type.endsWith("/read_status")),
      );
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: false,
        string: false,
      });
      const card = studio.locator("#identifying");
      assert.match(await card.textContent(), /Identifying device…/);
      assert.match(await card.textContent(), /Deck/);
      assert.ok(await card.locator("[data-identify]").isVisible());
      assert.match(await card.textContent(), /Asking Deck for its type/);
      assert.match(
        await studio.locator("#summary").textContent(),
        /Identifying: Deck/,
      );
      await page.evaluate(() => release());
      await page.waitForFunction(
        () => !panel.shadowRoot.getElementById("string-editor").hidden,
      );
      assert.deepEqual(await shown(studio), {
        identifying: false,
        curtain: false,
        string: true,
      });
      assert.equal(await reads(page), 1);
      await page.close();
    },
  );

  await check(
    "A failed type read keeps a saved curtain layout editable and blocks sending until the last curtain is identified",
    async () => {
      const { page, studio } = await open(
        [
          { name: "Left", address: A, kind: "unknown", actual: "curtain" },
          {
            name: "Right",
            address: B,
            kind: "unknown",
            actual: "curtain",
            fail: true,
          },
        ],
        { saved: JSON.stringify([B, A]) },
      );
      await page.waitForFunction(() =>
        requests.some((r) => r.type.endsWith("/read_status")),
      );
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: true,
        string: false,
      });
      const canvas = studio.locator("hello-fairy-canvas-editor");
      assert.ok(await canvas.locator("#send").isDisabled());
      assert.ok(await canvas.locator("#preview-play").isEnabled());
      assert.match(
        await studio.locator("#summary").textContent(),
        /Right → Left/,
      );
      assert.equal(
        await studio.locator("#identifying [data-identify]").count(),
        2,
      );
      await page.evaluate(() => release());
      await page.waitForFunction(
        () =>
          requests.filter((r) => r.type.endsWith("/read_status")).length === 2,
      );
      await page.evaluate(() => release());
      await page.waitForFunction(() => !panel._loading && !panel._identifying);
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: true,
        string: false,
      });
      assert.ok(await canvas.locator("#send").isDisabled());
      assert.equal(
        await page.evaluate(() => panel._$("library").disabled),
        true,
      );
      assert.deepEqual(
        await page.evaluate(() =>
          panel._$("native-controls")._devices.map((d) => d.address),
        ),
        [A],
      );
      assert.deepEqual(await page.evaluate(() => panel._selected), [B, A]);
      assert.deepEqual(
        await page.evaluate(() =>
          requests
            .filter((r) => r.type.endsWith("/read_status"))
            .map((r) => r.address),
        ),
        [B, A],
      );
      assert.match(
        await studio.locator("#summary").textContent(),
        /Right → Left/,
      );
      await page.evaluate(() => {
        devices.find((d) => d.fail).fail = false;
      });
      await studio.locator("#identifying [data-identify]").click();
      await page.waitForFunction(
        () =>
          requests.filter((r) => r.type.endsWith("/read_status")).length === 3,
      );
      await page.evaluate(() => release());
      await page.waitForFunction(() => panel._$("identifying").hidden);
      assert.ok(await canvas.locator("#send").isEnabled());
      assert.deepEqual(await page.evaluate(() => panel._selected), [B, A]);
      await page.close();
    },
  );

  await check(
    "Removing an unread curtain lets the verified curtains send without another type read",
    async () => {
      const { page, studio } = await open(
        [
          { name: "Left", address: A, kind: "curtain" },
          { name: "Right", address: B, kind: "unknown", discovered: false },
        ],
        { saved: JSON.stringify([A, B]) },
      );
      const send = studio.locator("hello-fairy-canvas-editor #send");
      assert.ok(await send.isDisabled());
      await studio.locator("#summary").click();
      await studio.locator(`input[data-address="${B}"]`).click();
      assert.equal(await reads(page), 0);
      assert.deepEqual(await page.evaluate(() => panel._selected), [A]);
      assert.ok(await send.isEnabled());
      assert.equal(
        await page.evaluate(() => panel._$("library").disabled),
        false,
      );
      await page.close();
    },
  );

  await check(
    "A light not discovered yet is not read; the button appears once it is",
    async () => {
      const { page, studio } = await open([
        {
          name: "Deck",
          address: S,
          kind: "unknown",
          actual: "string",
          discovered: false,
        },
      ]);
      await page.waitForTimeout(200);
      assert.equal(await reads(page), 0);
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: false,
        string: false,
      });
      assert.match(
        await studio.locator("#identifying").textContent(),
        /waiting for Bluetooth discovery/,
      );
      assert.equal(
        await studio.locator("#identifying [data-identify]").count(),
        0,
      );
      await page.evaluate(() => {
        devices[0].discovered = true;
      });
      await studio.locator("#identifying [data-recheck]").click();
      await page.waitForFunction(() =>
        requests.some((r) => r.type.endsWith("/read_status")),
      );
      await page.evaluate(() => release());
      await page.waitForFunction(
        () => !panel.shadowRoot.getElementById("string-editor").hidden,
      );
      await page.close();
    },
  );

  await check(
    "A failed read says why, keeps the button and is not retried on its own",
    async () => {
      const { page, studio } = await open([
        {
          name: "Deck",
          address: S,
          kind: "unknown",
          actual: "string",
          fail: true,
        },
      ]);
      await page.waitForFunction(() =>
        requests.some((r) => r.type.endsWith("/read_status")),
      );
      await page.evaluate(() => release());
      await page.waitForFunction(() =>
        /could not be read/.test(
          panel.shadowRoot.getElementById("identify-message").textContent,
        ),
      );
      await page.waitForFunction(() => !panel._identifying && !panel._loading);
      await page.waitForTimeout(200);
      assert.equal(await reads(page), 1);
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: false,
        string: false,
      });
      const button = studio.locator("#identifying [data-identify]");
      assert.ok(await button.isEnabled());
      await page.evaluate(() => {
        devices[0].fail = false;
      });
      await button.click();
      await page.waitForFunction(
        () =>
          requests.filter((r) => r.type.endsWith("/read_status")).length === 2,
      );
      await page.evaluate(() => release());
      await page.waitForFunction(
        () => !panel.shadowRoot.getElementById("string-editor").hidden,
      );
      await page.close();
    },
  );

  await check(
    "Picking an unread light from the list identifies it instead of opening the curtain editor",
    async () => {
      const { page, studio } = await open([
        { name: "Left", address: A, kind: "curtain" },
        { name: "Porch", address: B, kind: "unknown", actual: "curtain" },
      ]);
      assert.deepEqual(await shown(studio), {
        identifying: false,
        curtain: true,
        string: false,
      });
      assert.equal(await reads(page), 0); // not chosen, so not read
      await studio.locator("#summary").click();
      const rows = await studio.locator("#devices").textContent();
      assert.match(rows, /Not identified yet.*Porch.*type not read yet/);
      // The unread light is not offered as a curtain checkbox.
      assert.equal(
        await studio.locator(`input[data-address="${B}"]`).count(),
        0,
      );
      await studio.locator(`input[data-unknown="${B}"]`).click();
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: false,
        string: false,
      });
      await page.waitForFunction(() =>
        requests.some((r) => r.type.endsWith("/read_status")),
      );
      await page.evaluate(() => release());
      await page.waitForFunction(
        () => panel._selected.join() === "AA:BB:CC:DD:EE:0B",
      );
      assert.deepEqual(await shown(studio), {
        identifying: false,
        curtain: true,
        string: false,
      });
      await page.close();
    },
  );

  await check(
    "A remembered string light that is unread after a restart is identified, not shown as a curtain",
    async () => {
      const { page, studio } = await open(
        [
          { name: "Left", address: A, kind: "curtain" },
          { name: "Deck", address: S, kind: "unknown", actual: "string" },
        ],
        { editing: JSON.stringify({ kind: "string", string: S }) },
      );
      assert.deepEqual(await shown(studio), {
        identifying: true,
        curtain: false,
        string: false,
      });
      await page.waitForFunction(() =>
        requests.some((r) => r.type.endsWith("/read_status")),
      );
      await page.evaluate(() => release());
      await page.waitForFunction(
        () => !panel.shadowRoot.getElementById("string-editor").hidden,
      );
      assert.equal(await page.evaluate(() => panel._stringAddress), S);
      await page.close();
    },
  );

  await check("No page errors", async () => {
    assert.deepEqual(errors, []);
  });
  console.log(`${count} identify checks passed`);
  await browser.close();
  server.close();
})().catch(async (error) => {
  console.error(error);
  await browser?.close();
  server.close();
  process.exit(1);
});
