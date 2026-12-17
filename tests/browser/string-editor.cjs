// Hello Fairy Studio with string lights: the device picker chooses the editor;
// painting, tools, save/load/delete and send, against a mocked hass.
// Set SHOTS=<dir> to also write screenshots of the editor.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const assets = path.resolve(
  __dirname,
  "../../custom_components/hello_fairy_ble/frontend",
);
const html = `<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>html,body{margin:0;height:100%}</style><hello-fairy-studio-panel></hello-fairy-studio-panel><script type="module">
import '/panel.js?v=2.4.0';
import * as m from '/string-editor.js?v=2.4.0';window.m=m;
const A='AA:BB:CC:DD:EE:FF', T='AA:BB:CC:DD:EE:0F';
const expand=(text,n)=>{const unit=[];for(const part of text.split(',')){const [c,k]=part.trim().split('*');const v=c==='off'?254:c==='white'?255:c==='red'?0:c==='green'?60:Number(c.slice(1))/2;for(let i=0;i<(Number(k)||1);i++)unit.push(v);}return Array.from({length:n},(_,i)=>unit[i%unit.length]);};
window.store={'Red/Green':{colors:'red*5, green*5',fill:'repeat',motion:'forward',speed:30,brightness:80}};
window.requests=[];window.current='Red/Green';window.porchKind='unknown';
window.confirmAnswer=true;window.confirm=()=>confirmAnswer;
const snap={reported:null,last_upload:null,pixel_readback:false};
const devices=()=>[
 {name:'Left curtain',address:'AA:BB:CC:DD:EE:01',discovered:true,snapshot:snap,kind:'curtain',led_count:null,current_pattern:null},
 {name:'Deck string (Hello Fairy-EEFF)',address:A,discovered:true,snapshot:snap,kind:'string',led_count:50,current_pattern:current},
 {name:'Tree string',address:T,discovered:true,snapshot:snap,kind:'string',led_count:30,current_pattern:null},
 {name:'Porch',address:'AA:BB:CC:DD:EE:03',discovered:true,snapshot:snap,kind:porchKind,led_count:porchKind==='string'?20:null,current_pattern:null}];
const library={designs:[],playlist:{items:[],loop:false},status:{state:'stopped',message:'Playlist stopped'}};
const panel=document.querySelector('hello-fairy-studio-panel');window.panel=panel;
if(location.search.includes('alias'))panel.panel={config:{version:'2.4.0',initial_kind:'string'}};
panel.hass={user:{id:'test-admin'},services:{hello_fairy_ble:{}},callService:async()=>{throw new Error('curtain write');},callWS:async r=>{requests.push(structuredClone(r));
 if(r.type==='hello_fairy_ble/studio/devices')return {version:'2.4.0',curtains:devices()};
 if(r.type==='hello_fairy_ble/studio/library')return structuredClone(r.action==='status'?{status:library.status}:library);
 if(r.type==='hello_fairy_ble/studio/read_status'){porchKind='string';return snap;}
 if(r.type==='hello_fairy_ble/strings/patterns')return {patterns:(r.address===A?Object.keys(store).sort():[]).map(name=>({name,...store[name],pixels:expand(store[name].colors,r.led_count)}))};
 if(r.type==='hello_fairy_ble/strings/save_pattern'){const name=r.name.trim();if(store[name]&&!r.overwrite)throw new Error('exists');store[name]={colors:m.colorsText(r.pixels),fill:'repeat',motion:r.motion,speed:r.speed,brightness:r.brightness};return {name,patterns:Object.keys(store)};}
 if(r.type==='hello_fairy_ble/strings/delete_pattern'){delete store[r.name];return {patterns:Object.keys(store)};}
 if(r.type==='call_service'){current=r.service_data.pattern||null;return {};}
 throw new Error('unexpected '+r.type);}};
window.ed=()=>panel.shadowRoot.querySelector('hello-fairy-string-editor');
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
  const base = "http://127.0.0.1:" + server.address().port;
  await page.goto(base);
  const studio = page.locator("hello-fairy-studio-panel");
  const ui = page.locator("hello-fairy-string-editor");
  const pixels = () => page.evaluate(() => ed()._pixels.slice());
  const types = () => page.evaluate(() => requests.map((r) => r.type));
  const sends = () =>
    page.evaluate(
      () => requests.filter((r) => r.type === "call_service").length,
    );
  await page.waitForFunction(() => panel._loaded && panel._canvas);

  await check(
    "One Hello Fairy Studio panel: the picker lists curtains and string lights",
    async () => {
      assert.equal(
        await studio.locator("h1").textContent(),
        "Hello Fairy Studio",
      );
      assert.equal(await page.evaluate(() => panel._kind), "curtain");
      assert.equal(await studio.locator("#curtain-area").isVisible(), true);
      assert.equal(await ui.isVisible(), false);
      assert.equal(await studio.locator("[data-kind=curtain]").count(), 1);
      assert.equal(await studio.locator("[data-string]").count(), 2);
      // A device that has not reported its type yet can be read; it is not a string yet.
      assert.match(
        await studio.locator("#devices").textContent(),
        /Porch · type not read yet/,
      );
      assert.equal(await studio.locator("[data-identify]").count(), 1);
      assert.equal(
        await page.evaluate(() =>
          requests.some((r) => r.type.startsWith("hello_fairy_ble/strings/")),
        ),
        false,
      );
    },
  );

  await check(
    "Picking a string light shows only the string editor and never sends",
    async () => {
      await studio.locator(`[data-string="AA:BB:CC:DD:EE:FF"]`).check();
      await page.waitForFunction(
        () => ed()._patterns?.length === 1 && ed()._loadedName,
      );
      assert.equal(await page.evaluate(() => panel._kind), "string");
      assert.equal(await studio.locator("#curtain-area").isVisible(), false);
      assert.equal(await ui.isVisible(), true);
      assert.equal(
        await studio.locator("#orientation-settings").textContent(),
        "",
      );
      assert.match(
        await studio.locator("#summary").textContent(),
        /Editing string light: Deck string/,
      );
      assert.ok((await types()).includes("hello_fairy_ble/strings/patterns"));
      assert.equal(await sends(), 0);
      const p = await pixels();
      assert.equal(p.length, 50);
      assert.deepEqual(p.slice(0, 10), [0, 0, 0, 0, 0, 60, 60, 60, 60, 60]);
      assert.equal(await ui.locator("#lights .cell").count(), 50);
      assert.equal(await ui.locator("#name").inputValue(), "Red/Green");
      assert.equal(await page.evaluate(() => ed()._motion), "forward");
      assert.match(await ui.locator("#dirty").textContent(), /Saved as/);
      assert.match(
        await ui.locator("#lighthelp").textContent(),
        /50 LEDs · showing “Red\/Green”/,
      );
    },
  );

  if (process.env.SHOTS) {
    fs.mkdirSync(process.env.SHOTS, { recursive: true });
    await page.evaluate(() => {
      panel.style.height = "auto";
      panel.shadowRoot.querySelector(".page").style.height = "auto";
    });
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

  await check(
    "Unsaved edits stay when switching lights is cancelled",
    async () => {
      const before = await pixels();
      await page.evaluate(() => (confirmAnswer = false));
      await studio.locator(`[data-string="AA:BB:CC:DD:EE:0F"]`).click();
      assert.equal(
        await page.evaluate(() => panel._stringAddress),
        "AA:BB:CC:DD:EE:FF",
      );
      assert.equal(
        await studio.locator(`[data-string="AA:BB:CC:DD:EE:FF"]`).isChecked(),
        true,
      );
      assert.deepEqual(await pixels(), before);
      await page.evaluate(() => (confirmAnswer = true));
    },
  );

  await check(
    "Ticking a curtain switches to the curtain editor; the string edits wait",
    async () => {
      const before = await pixels();
      await studio.locator(`input[data-address="AA:BB:CC:DD:EE:01"]`).check();
      assert.equal(await page.evaluate(() => panel._kind), "curtain");
      assert.equal(await studio.locator("#curtain-area").isVisible(), true);
      assert.equal(await ui.isVisible(), false);
      await studio.locator(`[data-string="AA:BB:CC:DD:EE:FF"]`).check();
      assert.equal(await ui.isVisible(), true);
      assert.deepEqual(await pixels(), before);
      assert.equal(await sends(), 0);
    },
  );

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
      assert.deepEqual(await page.evaluate(() => ed()._sel), {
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
    assert.equal(await page.evaluate(() => ed()._color), 255);
    assert.equal(
      await ui.locator('[data-mode="paint"]').getAttribute("aria-pressed"),
      "true",
    );
  });

  await check("Send with unsaved changes sends the colours", async () => {
    await ui.locator('[data-motion="breathe"]').click();
    await ui.locator("#send").click();
    await page.waitForFunction(() => !ed()._busy);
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
      () => ed()._loadedName === "Deck blue" && !ed()._busy,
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
    await page.waitForFunction(() => !ed()._busy && !ed().dirty);
    save = await page.evaluate(() =>
      requests.filter((r) => r.type.endsWith("save_pattern")).at(-1),
    );
    assert.equal(save.overwrite, true);
    assert.equal(save.name, "Deck blue");
  });

  await check(
    "Unchanged saved pattern is sent by name; the picker shows it",
    async () => {
      await ui.locator("#send").click();
      await page.waitForFunction(() => !ed()._busy);
      const call = await page.evaluate(() =>
        requests.filter((r) => r.type === "call_service").at(-1),
      );
      assert.deepEqual(call.service_data, {
        address: "AA:BB:CC:DD:EE:FF",
        pattern: "Deck blue",
      });
      await page.waitForFunction(() =>
        panel.shadowRoot
          .querySelector("#devices")
          .textContent.includes("showing “Deck blue”"),
      );
    },
  );

  await check("Load another pattern and delete one", async () => {
    await ui.locator("#pattern").selectOption("Red/Green");
    assert.equal(await page.evaluate(() => ed()._loadedName), "Red/Green");
    assert.equal((await pixels())[5], 60);
    await ui.locator("#delete").click();
    await page.waitForFunction(() => !ed()._busy);
    assert.deepEqual(await page.evaluate(() => Object.keys(store)), [
      "Deck blue",
    ]);
    assert.equal(await page.evaluate(() => ed()._loadedName), null);
    assert.match(await ui.locator("#dirty").textContent(), /Unsaved/);
  });

  await check(
    "Saturation limit is stated and the preview frames move",
    async () => {
      assert.match(await ui.locator(".sat").textContent(), /fully saturated/);
      assert.match(
        await ui.locator(".sat").textContent(),
        /no saturation control/,
      );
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

  await check(
    "The preview only animates with motion, a visible tab and no reduced motion",
    async () => {
      const draws = (ms) =>
        page.evaluate(async (ms) => {
          const e = ed();
          const original = e._drawPreview;
          let n = 0;
          e._drawPreview = function (...args) {
            n++;
            return original.apply(this, args);
          };
          await new Promise((r) => setTimeout(r, ms));
          e._drawPreview = original;
          return n;
        }, ms);
      await ui.locator('[data-motion="still"]').click();
      assert.equal(await page.evaluate(() => ed()._raf), undefined);
      assert.equal(await draws(300), 0);
      await ui.locator('[data-motion="forward"]').click();
      assert.notEqual(await page.evaluate(() => ed()._raf), undefined);
      const moving = await draws(300);
      // Throttled to about 20 frames a second, not every animation frame.
      assert.ok(moving >= 2 && moving <= 9, `draws while moving: ${moving}`);
      await page.evaluate(() => {
        Object.defineProperty(document, "hidden", {
          configurable: true,
          get: () => true,
        });
        document.dispatchEvent(new Event("visibilitychange"));
      });
      assert.equal(await page.evaluate(() => ed()._raf), undefined);
      assert.equal(await draws(300), 0);
      await page.evaluate(() => {
        delete document.hidden;
        document.dispatchEvent(new Event("visibilitychange"));
      });
      assert.notEqual(await page.evaluate(() => ed()._raf), undefined);
      await page.emulateMedia({ reducedMotion: "reduce" });
      await page.waitForFunction(() => ed()._raf === undefined);
      assert.equal(await draws(300), 0);
      assert.match(
        await ui.locator("#previewnote").textContent(),
        /Reduced motion/,
      );
      await page.emulateMedia({ reducedMotion: "no-preference" });
      await page.waitForFunction(() => ed()._raf !== undefined);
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
        const scroller = root.querySelector(".page");
        const cells = [...ed().shadowRoot.querySelectorAll("#lights .cell")];
        const rows = new Set(
          cells.map((c) => Math.round(c.getBoundingClientRect().top)),
        );
        return {
          overflow: scroller.scrollWidth - scroller.clientWidth,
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
      await page.setViewportSize({ width: 1200, height: 1400 });
    },
  );

  await check(
    "Read device type turns an unread light into a pickable string light",
    async () => {
      await studio.locator(`input[data-address="AA:BB:CC:DD:EE:01"]`).check();
      await studio.locator("[data-identify]").click();
      await page.waitForFunction(
        () => panel.shadowRoot.querySelectorAll("[data-string]").length === 3,
      );
      const read = await page.evaluate(() =>
        requests.filter((r) => r.type === "hello_fairy_ble/studio/read_status"),
      );
      assert.deepEqual(read, [
        {
          type: "hello_fairy_ble/studio/read_status",
          address: "AA:BB:CC:DD:EE:03",
        },
      ]);
      assert.equal(await studio.locator("[data-identify]").count(), 0);
    },
  );

  await check("The string-lights alias opens on a string light", async () => {
    const alias = await browser.newPage();
    alias.on("pageerror", (error) => errors.push(error.message));
    await alias.goto(base + "/?alias");
    await alias.waitForFunction(
      () => panel._loaded && ed()._patterns?.length >= 1,
    );
    assert.equal(await alias.evaluate(() => panel._kind), "string");
    assert.equal(
      await alias.locator("hello-fairy-string-editor").isVisible(),
      true,
    );
    await alias.close();
  });

  await check("No page errors", async () => assert.deepEqual(errors, []));
  console.log(`${count} Hello Fairy Studio string checks passed`);
})()
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  })
  .finally(async () => {
    await browser?.close();
    server.close();
  });
