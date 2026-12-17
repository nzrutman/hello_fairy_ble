// Studio installation correction checks (ha-integration-dev skill).
// https://github.com/tonylofgren/aurora-smart-home
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const root = path.resolve(__dirname, "../..");
const assets = path.join(root, "custom_components/hello_fairy_ble/frontend");
const artifacts = path.join(root, "test-results/browser");
fs.mkdirSync(artifacts, { recursive: true });
const html = `<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0}</style><hello-fairy-studio-panel></hello-fairy-studio-panel><script type="module">
import '/panel.js';window.panel=document.querySelector('hello-fairy-studio-panel');window.writes=[];window.requests=[];
window.state={designs:[],playlist:{items:[],loop:false},playlists:[],favorites:[],orientations:{},status:{state:'stopped',message:'Stopped'}};
panel.hass={user:{id:'admin'},services:{hello_fairy_ble:{set_frame:{},set_two_picture_animation:{},set_diy_playback:{}}},
callWS:async r=>{requests.push(r);if(r.type.endsWith('/devices'))return {curtains:[{address:'AA:BB:CC:DD:EE:01',name:'Xmas-Curtains-04 (Hello Fairy-0A4BPPPP)',discovered:true,kind:'curtain',snapshot:{}}]};
if(r.action==='save_orientation'){const {address,...correction}=r.payload;state.orientations[address]=correction;}return structuredClone(state);},
callService:async(...args)=>writes.push(args)};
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
let browser;
const checks = [];
async function check(name, fn) {
  await fn();
  checks.push(name);
  console.log("PASS", name);
}
(async () => {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  browser = await chromium.launch({
    headless: true,
    channel: process.env.PW_CHANNEL || undefined,
  });
  const page = await browser.newPage({
      viewport: { width: 1000, height: 1000 },
    }),
    errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("http://127.0.0.1:" + server.address().port);
  await page.waitForFunction(
    () =>
      panel._canvas?._pixels?.length === 400 &&
      panel.shadowRoot.querySelector("#library")._data,
  );
  const p = page.locator("hello-fairy-studio-panel"),
    e = p.locator("hello-fairy-canvas-editor");
  await p.locator("#summary").click();
  await check("Opening installation settings sends no BLE commands", async () =>
    assert.equal(await page.evaluate(() => writes.length), 0),
  );
  await check("Installation correction controls do not overlap", async () => {
    const boxes = async () =>
      Promise.all(
        [
          p.locator("#orientation-settings .orientation-name"),
          p.locator('#orientation-settings [data-orientation="rotation"]'),
          p.locator(
            '#orientation-settings label:has([data-orientation="flip_h"])',
          ),
          p.locator(
            '#orientation-settings label:has([data-orientation="flip_v"])',
          ),
        ].map((loc) => loc.boundingBox()),
      );
    for (const viewport of [
      { width: 720, height: 900 },
      { width: 390, height: 844 },
      { width: 1000, height: 1000 },
    ]) {
      await page.setViewportSize(viewport);
      const list = await boxes();
      for (const box of list) assert.ok(box && box.width > 0 && box.height > 0);
      for (let i = 0; i < list.length; i++)
        for (let j = i + 1; j < list.length; j++) {
          const a = list[i],
            b = list[j];
          const overlaps =
            a.x < b.x + b.width &&
            a.x + a.width > b.x &&
            a.y < b.y + b.height &&
            a.y + a.height > b.y;
          assert.equal(overlaps, false, `overlap at ${viewport.width}px`);
        }
    }
  });
  await check(
    "Saving rotation preserves the draft and only writes HA settings",
    async () => {
      await page.evaluate(() => {
        panel._canvas._pixels.fill(254);
        panel._canvas._pixels[0] = 0;
        panel._canvas._draw();
      });
      await p.locator('[data-orientation="rotation"]').selectOption("90");
      await page.waitForFunction(
        () =>
          !panel._savingOrientation &&
          state.orientations["AA:BB:CC:DD:EE:01"]?.rotation === 90,
      );
      assert.equal(await page.evaluate(() => panel._canvas._pixels[0]), 0);
      assert.equal(await page.evaluate(() => panel._canvas._pixels[19]), 254);
      assert.equal(await page.evaluate(() => writes.length), 0);
    },
  );
  await check(
    "Manual picture upload applies correction once at transport",
    async () => {
      await e.locator("#send").click();
      await page.waitForFunction(() => !panel._canvas._busy);
      const sent = await page.evaluate(
        () => writes.find((c) => c[1] === "set_frame")[2].pixels,
      );
      assert.equal(sent[19], 0);
      assert.equal(sent[0], 254);
      assert.equal(sent.filter((v) => v === 0).length, 1);
      assert.equal(
        await page.evaluate(() => panel._canvas.exportDesign().frames[0][0]),
        0,
      );
    },
  );
  await check(
    "Orientation reload retains logical canvas and saved installation",
    async () => {
      await page.evaluate(async () => {
        await panel.shadowRoot.querySelector("#library").refresh();
        await panel._load();
      });
      assert.equal(
        await p.locator('[data-orientation="rotation"]').inputValue(),
        "90",
      );
      assert.equal(await page.evaluate(() => panel._canvas._pixels[0]), 0);
    },
  );
  await check(
    "Browser and Python transform conventions match known corners",
    async () => {
      const result = await page.evaluate(async () => {
        const { transformCurtain } = await import("/orientation.js");
        const f = Array(400).fill(254);
        f[0] = 0;
        return [0, 90, 180, 270].map((rotation) =>
          transformCurtain(f, { rotation }).indexOf(0),
        );
      });
      assert.deepEqual(result, [0, 19, 399, 380]);
    },
  );
  await check(
    "Hidden edges shade the canvas and select the visible area",
    async () => {
      const before = await page.evaluate(() => writes.length);
      await p.locator('[data-orientation="rotation"]').selectOption("0");
      await page.waitForFunction(
        () =>
          !panel._savingOrientation &&
          state.orientations["AA:BB:CC:DD:EE:01"]?.rotation === 0,
      );
      for (const [key, value] of [
        ["hide_left", "2"],
        ["hide_bottom", "6"],
      ]) {
        await p.locator(`[data-orientation="${key}"]`).fill(value);
        await p.locator(`[data-orientation="${key}"]`).dispatchEvent("change");
        await page.waitForFunction(
          ([k, v]) =>
            !panel._savingOrientation &&
            state.orientations["AA:BB:CC:DD:EE:01"]?.[k] === v,
          [key, Number(value)],
        );
      }
      assert.match(
        await e.locator("#size-badge").textContent(),
        /1 curtain · 20 × 20 · 18 × 14 visible/,
      );
      assert.equal(await e.locator("#region-target").inputValue(), "visible");
      assert.deepEqual(await page.evaluate(() => panel._canvas._region), {
        x: 2,
        y: 0,
        width: 18,
        height: 14,
      });
      assert.equal(await page.evaluate(() => writes.length), before);
    },
  );
  await check("Hidden LEDs stay off at transport", async () => {
    await page.evaluate(() => {
      panel._canvas._pixels.fill(0);
      panel._canvas._draw();
    });
    await e.locator("#send").click();
    await page.waitForFunction(() => !panel._canvas._busy);
    const sent = await page.evaluate(
      () => writes.filter((c) => c[1] === "set_frame").at(-1)[2].pixels,
    );
    assert.equal(sent.filter((v) => v === 0).length, 18 * 14);
    assert.equal(sent[1], 254);
    assert.equal(sent[2], 0);
    assert.equal(sent[13 * 20 + 19], 0);
    assert.equal(sent[14 * 20 + 19], 254);
  });
  await check("Hidden edge controls fit a phone width", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = await page.evaluate(() => {
      const box = panel.shadowRoot.querySelector("#orientation-settings");
      return box.scrollWidth - box.clientWidth;
    });
    assert.ok(overflow <= 0, `overflow ${overflow}px`);
    await page.setViewportSize({ width: 1000, height: 1000 });
  });
  await check(
    "Browser and Python visible areas match for several curtains",
    async () => {
      const area = await page.evaluate(async () => {
        const { visibleArea } = await import("/orientation.js");
        return [
          visibleArea([
            { hide_left: 2, hide_top: 1 },
            { hide_right: 3, hide_bottom: 6 },
          ]),
          visibleArea([{ hide_right: 2 }, {}]),
          visibleArea([{ hide_bottom: 12 }, { hide_top: 12 }]),
          visibleArea([{}, { hide_right: 5 }, {}]),
        ];
      });
      assert.deepEqual(area, [
        { x: 2, y: 1, width: 35, height: 13 },
        { x: 20, y: 0, width: 20, height: 20 },
        { x: 0, y: 0, width: 20, height: 8 },
        { x: 0, y: 0, width: 35, height: 20 },
      ]);
    },
  );
  await check(
    "30x30 transforms and hidden edges match Python conventions",
    async () => {
      const result = await page.evaluate(async () => {
        const { transformCurtain, visibleArea } = await import(
          "/orientation.js"
        );
        const f = Array(900).fill(254);
        f[0] = 0;
        const corners = [0, 90, 180, 270].map((rotation) =>
          transformCurtain(f, { rotation }).indexOf(0),
        );
        const lit = Array(900).fill(0);
        const masked = transformCurtain(lit, {
          flip_h: true,
          hide_left: 2,
          hide_bottom: 6,
        });
        const area = visibleArea(
          [
            { hide_left: 2, hide_top: 1 },
            { hide_right: 3, hide_bottom: 6 },
          ],
          30,
          30,
        );
        return {
          corners,
          litCount: masked.filter((v) => v === 0).length,
          firstOff: masked[28],
          row24Off: masked[24 * 30],
          area,
        };
      });
      assert.deepEqual(result.corners, [0, 29, 899, 870]);
      assert.equal(result.litCount, 28 * 24);
      assert.equal(result.firstOff, 254);
      assert.equal(result.row24Off, 254);
      assert.deepEqual(result.area, { x: 2, y: 1, width: 55, height: 23 });
    },
  );
  assert.deepEqual(errors, []);
  fs.writeFileSync(
    path.join(artifacts, "orientation-results.json"),
    JSON.stringify({ checks, physical_test: false }, null, 2),
  );
  console.log("ALL", checks.length, "ORIENTATION CHECKS PASSED");
})()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    await browser?.close();
    server.close();
  });
