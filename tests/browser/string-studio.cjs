// String Studio: painting, tools, save/load/delete and send, against a mocked hass.
// Set SHOTS=<dir> to also write screenshots of the editor.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const asset = path.resolve(
  __dirname,
  "../../custom_components/hello_fairy_ble/frontend/string-studio.js",
);
const html = `<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>html,body{margin:0;height:100%}</style><hello-fairy-string-studio-panel></hello-fairy-string-studio-panel><script type="module">
import * as m from '/string-studio.js';window.m=m;
const A='AA:BB:CC:DD:EE:FF';
const expand=(text,n)=>{const unit=[];for(const part of text.split(',')){const [c,k]=part.trim().split('*');const v=c==='off'?254:c==='white'?255:c==='red'?0:c==='green'?60:Number(c.slice(1))/2;for(let i=0;i<(Number(k)||1);i++)unit.push(v);}return Array.from({length:n},(_,i)=>unit[i%unit.length]);};
window.store={'Red/Green':{colors:'red*5, green*5',fill:'repeat',motion:'forward',speed:30,brightness:80}};
window.requests=[];window.current='Red/Green';
window.confirm=()=>true;
const panel=document.querySelector('hello-fairy-string-studio-panel');window.panel=panel;
panel.hass={callWS:async r=>{requests.push(structuredClone(r));
 if(r.type==='hello_fairy_ble/strings/devices')return {lights:[{address:A,name:'Deck string (Hello Fairy-EEFF)',profile:'string',led_count:50,patterns:Object.keys(store),current_pattern:current}],max_leds:500,motions:m.MOTIONS};
 if(r.type==='hello_fairy_ble/strings/patterns')return {patterns:Object.keys(store).sort().map(name=>({name,...store[name],pixels:expand(store[name].colors,r.led_count)}))};
 if(r.type==='hello_fairy_ble/strings/save_pattern'){const name=r.name.trim();if(store[name]&&!r.overwrite)throw new Error('exists');store[name]={colors:m.colorsText(r.pixels),fill:'repeat',motion:r.motion,speed:r.speed,brightness:r.brightness};return {name,patterns:Object.keys(store)};}
 if(r.type==='hello_fairy_ble/strings/delete_pattern'){delete store[r.name];return {patterns:Object.keys(store)};}
 if(r.type==='call_service'){current=r.service_data.pattern||null;return {};}
 throw new Error('unexpected '+r.type);}};
</script>`;
const server = http.createServer((req, res) => {
  const js = req.url.startsWith("/string-studio.js");
  res.setHeader("Content-Type", js ? "text/javascript" : "text/html");
  res.end(js ? fs.readFileSync(asset) : html);
});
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
  const page = await browser.newPage({
    viewport: { width: 1200, height: 1400 },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("http://127.0.0.1:" + server.address().port);
  const ui = page.locator("hello-fairy-string-studio-panel");
  const pixels = () => page.evaluate(() => panel._pixels.slice());
  const types = () => page.evaluate(() => requests.map((r) => r.type));
  await page.waitForFunction(
    () => panel._patterns?.length === 1 && panel._loadedName,
  );

  await check("Opening loads the showing pattern and never sends", async () => {
    assert.deepEqual(await types(), [
      "hello_fairy_ble/strings/devices",
      "hello_fairy_ble/strings/patterns",
    ]);
    const p = await pixels();
    assert.equal(p.length, 50);
    assert.deepEqual(p.slice(0, 10), [0, 0, 0, 0, 0, 60, 60, 60, 60, 60]);
    assert.equal(await ui.locator("#lights .cell").count(), 50);
    assert.equal(await ui.locator("#name").inputValue(), "Red/Green");
    assert.equal(await page.evaluate(() => panel._motion), "forward");
    assert.match(await ui.locator("#dirty").textContent(), /Saved as/);
  });

  const unclip = () =>
    page.evaluate(() => {
      panel.style.height = "auto";
      panel.shadowRoot.querySelector(".page").style.height = "auto";
    });
  if (process.env.SHOTS) {
    await unclip();
    fs.mkdirSync(process.env.SHOTS, { recursive: true });
    await page.screenshot({
      path: path.join(process.env.SHOTS, "desktop-loaded.png"),
      fullPage: true,
    });
  }

  await check("Click paints one light, drag paints a run", async () => {
    await ui.locator('[data-color="120"]').click();
    await ui.locator('#lights [data-i="0"]').click();
    let p = await pixels();
    assert.equal(p[0], 120);
    const box = async (i) =>
      ui.locator(`#lights [data-i="${i}"]`).boundingBox();
    const a = await box(2),
      b = await box(8);
    await page.mouse.move(a.x + a.width / 2, a.y + 10);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width / 2, b.y + 10, { steps: 2 });
    await page.mouse.up();
    p = await pixels();
    assert.deepEqual(p.slice(2, 9), Array(7).fill(120));
    assert.equal(p[1], 0);
    assert.match(await ui.locator("#dirty").textContent(), /Unsaved/);
  });

  await check("Undo and redo", async () => {
    await ui.locator("#undo").click();
    assert.equal((await pixels())[2], 0);
    await ui.locator("#redo").click();
    assert.equal((await pixels())[2], 120);
  });

  await check("Pure tools: fill, repeat, mirror, flip, shift", async () => {
    const r = await page.evaluate(() => {
      const p = [1, 2, 3, 4, 5, 6];
      return {
        fill: m.fill(p, 9, { start: 1, end: 2 }),
        fillAll: m.fill(p, 9, null),
        repeat: m.repeatSelection(p, { start: 2, end: 3 }),
        mirror: m.mirror(p, null),
        mirrorOdd: m.mirror([1, 2, 3, 4, 5], null),
        flip: m.flip(p, { start: 0, end: 2 }),
        right: m.shift(p, 1, null),
        left: m.shift(p, -1, { start: 3, end: 5 }),
        text: m.colorsText([0, 0, 255, 254, 60]),
      };
    });
    assert.deepEqual(r.fill, [1, 9, 9, 4, 5, 6]);
    assert.deepEqual(r.fillAll, [9, 9, 9, 9, 9, 9]);
    assert.deepEqual(r.repeat, [3, 4, 3, 4, 3, 4]);
    assert.deepEqual(r.mirror, [1, 2, 3, 3, 2, 1]);
    assert.deepEqual(r.mirrorOdd, [1, 2, 3, 2, 1]);
    assert.deepEqual(r.flip, [3, 2, 1, 4, 5, 6]);
    assert.deepEqual(r.right, [6, 1, 2, 3, 4, 5]);
    assert.deepEqual(r.left, [1, 2, 3, 5, 6, 4]);
    assert.equal(r.text, "h0*2, white, off, h120");
  });

  await check(
    "Select then repeat, fill and shift through the buttons",
    async () => {
      await ui.locator('[data-mode="select"]').click();
      const a = await ui.locator('#lights [data-i="0"]').boundingBox();
      const b = await ui.locator('#lights [data-i="3"]').boundingBox();
      await page.mouse.move(a.x + 5, a.y + 10);
      await page.mouse.down();
      await page.mouse.move(b.x + 5, b.y + 10, { steps: 3 });
      await page.mouse.up();
      assert.deepEqual(await page.evaluate(() => panel._sel), {
        start: 0,
        end: 3,
      });
      assert.match(await ui.locator("#selinfo").textContent(), /1–4/);
      const before = await pixels();
      await ui.locator("#repeat").click();
      let p = await pixels();
      for (let i = 0; i < 50; i++) assert.equal(p[i], before[i % 4]);
      await ui.locator('[data-color="255"]').click();
      assert.equal(await ui.locator("#fill").textContent(), "Fill selection");
      await ui.locator("#fill").click();
      p = await pixels();
      assert.deepEqual(p.slice(0, 5), [255, 255, 255, 255, before[0]]);
      await ui.locator("#clearsel").click();
      await ui.locator('[aria-label="Shift right"]').click();
      assert.equal((await pixels())[1], 255);
      await ui.locator('[data-mode="paint"]').click();
    },
  );

  await check("Pick colour takes a light's colour", async () => {
    await ui.locator('[data-mode="pick"]').click();
    await ui.locator('#lights [data-i="1"]').click();
    assert.equal(await page.evaluate(() => panel._color), 255);
    assert.equal(
      await ui.locator('[data-mode="paint"]').getAttribute("aria-pressed"),
      "true",
    );
  });

  await check("Send with unsaved changes sends the colours", async () => {
    await ui.locator('[data-motion="breathe"]').click();
    await ui.locator("#send").click();
    await page.waitForFunction(() => !panel._busy);
    const call = await page.evaluate(() =>
      requests.filter((r) => r.type === "call_service").at(-1),
    );
    assert.equal(call.domain, "hello_fairy_ble");
    assert.equal(call.service, "set_string_pattern");
    assert.equal(call.service_data.address, "AA:BB:CC:DD:EE:FF");
    assert.equal(call.service_data.motion, "breathe");
    assert.equal(call.service_data.fill, "repeat");
    assert.equal(call.service_data.pattern, undefined);
    const expanded = await page.evaluate((text) => {
      const out = [];
      for (const part of text.split(", ")) {
        const [c, k] = part.split("*");
        const v =
          c === "off" ? 254 : c === "white" ? 255 : Number(c.slice(1)) / 2;
        for (let i = 0; i < (Number(k) || 1); i++) out.push(v);
      }
      return out;
    }, call.service_data.colors);
    assert.deepEqual(expanded, await pixels());
  });

  await check("Save as new, then update in place", async () => {
    await ui.locator("#name").fill("Deck blue");
    assert.equal(await ui.locator("#save").textContent(), "Save as new");
    await ui.locator("#save").click();
    await page.waitForFunction(
      () => panel._loadedName === "Deck blue" && !panel._busy,
    );
    let save = await page.evaluate(() =>
      requests.filter((r) => r.type.endsWith("save_pattern")).at(-1),
    );
    assert.equal(save.overwrite, false);
    assert.equal(save.pixels.length, 50);
    assert.equal(save.motion, "breathe");
    assert.equal(await ui.locator("#pattern option").count(), 3);
    assert.equal(await ui.locator("#save").textContent(), "Update");
    await ui.locator('#lights [data-i="49"]').click();
    await ui.locator("#save").click();
    await page.waitForFunction(() => !panel._busy && !panel.dirty);
    save = await page.evaluate(() =>
      requests.filter((r) => r.type.endsWith("save_pattern")).at(-1),
    );
    assert.equal(save.overwrite, true);
    assert.equal(save.name, "Deck blue");
  });

  await check("Unchanged saved pattern is sent by name", async () => {
    await ui.locator("#send").click();
    await page.waitForFunction(() => !panel._busy);
    const call = await page.evaluate(() =>
      requests.filter((r) => r.type === "call_service").at(-1),
    );
    assert.deepEqual(call.service_data, {
      address: "AA:BB:CC:DD:EE:FF",
      pattern: "Deck blue",
    });
  });

  await check("Load another pattern and delete one", async () => {
    await ui.locator("#pattern").selectOption("Red/Green");
    assert.equal(await page.evaluate(() => panel._loadedName), "Red/Green");
    assert.equal((await pixels())[5], 60);
    await ui.locator("#delete").click();
    await page.waitForFunction(() => !panel._busy);
    assert.deepEqual(await page.evaluate(() => Object.keys(store)), [
      "Deck blue",
    ]);
    assert.equal(await page.evaluate(() => panel._loadedName), null);
    assert.match(await ui.locator("#dirty").textContent(), /Unsaved/);
  });

  await check(
    "Saturation limit is stated and the preview animates",
    async () => {
      assert.match(await ui.locator(".sat").textContent(), /fully saturated/);
      assert.match(
        await ui.locator(".sat").textContent(),
        /no saturation control/,
      );
      await ui.locator('[data-motion="forward"]').click();
      const frames = await page.evaluate(() => [
        m.previewFrame([1, 2, 3, 4], "forward", 100, 100, 0).pixels,
        m.previewFrame([1, 2, 3, 4], "forward", 100, 100, 100).pixels,
        m.previewFrame([1, 2, 3, 4], "backward", 100, 100, 100).pixels,
        m.previewFrame([1], "blink", 0, 100, 4100).level,
      ]);
      assert.deepEqual(frames[0], [1, 2, 3, 4]);
      assert.deepEqual(frames[1], [4, 1, 2, 3]);
      assert.deepEqual(frames[2], [2, 3, 4, 1]);
      assert.equal(frames[3], 0);
    },
  );

  if (process.env.SHOTS) {
    await ui.locator("#pattern").selectOption("Deck blue");
    await page.screenshot({
      path: path.join(process.env.SHOTS, "desktop-editing.png"),
      fullPage: true,
    });
  }

  await check(
    "Phone width wraps the lights without horizontal scroll",
    async () => {
      await page.setViewportSize({ width: 375, height: 900 });
      await page.waitForTimeout(50);
      const r = await page.evaluate(() => {
        const root = panel.shadowRoot;
        const page = root.querySelector(".page");
        const cells = [...root.querySelectorAll("#lights .cell")];
        const rows = new Set(
          cells.map((c) => Math.round(c.getBoundingClientRect().top)),
        );
        return {
          overflow: page.scrollWidth - page.clientWidth,
          rows: rows.size,
          width: cells[0].getBoundingClientRect().width,
        };
      });
      assert.ok(r.overflow <= 0, `horizontal overflow ${r.overflow}`);
      assert.ok(r.rows >= 4, `rows ${r.rows}`);
      assert.ok(r.width >= 28, `cell width ${r.width}`);
      if (process.env.SHOTS)
        await page.screenshot({
          path: path.join(process.env.SHOTS, "phone.png"),
          fullPage: true,
        });
    },
  );

  await check("No page errors", async () => assert.deepEqual(errors, []));
  console.log(`${count} String Studio browser checks passed`);
})()
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  })
  .finally(async () => {
    await browser?.close();
    server.close();
  });
