import { chromium } from "playwright";
import assert from "node:assert/strict";
import jsQR from "jsqr";
import { readFile } from "node:fs/promises";
const b = await chromium.launch({ channel: process.env.BROWSER || "msedge" });
try {
  const p = await b.newPage({
    viewport: { width: 1366, height: 768 },
    colorScheme: "light",
  });
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(6000);
  await p.addInitScript(() => localStorage.setItem("parkroute.map", "grid"));
  await p.addInitScript(k=>sessionStorage.setItem("dispatcher",k),process.env.PARKROUTE_ADMIN_KEY)
  await p.goto(process.env.DRIVER_TEST_URL||"http://127.0.0.1:3000");
  const button = (name) => p.getByRole("button", { name, exact: true }).first();
  const click = (name) => button(name).click();
  const check = (theme) =>
    p.waitForFunction(
      (t) => document.documentElement.dataset.theme === t,
      theme,
    );
  const theme = async (name) => {
    await click("Choose theme");
    await click(name.toLowerCase());
  };
  await button("Choose theme").waitFor();
  await check("dark");
  await theme("Light");
  await check("light");
  await p.reload();
  await check("light");
  await p.locator(".district").first().waitFor();
  await p.waitForTimeout(450);
  if (process.env.PREVIEW) await p.screenshot({ path: "../.tools/light.png" });
  await click("Analytics");
  await p.locator(".recharts-surface").first().waitFor();
  await theme("System");
  await p.emulateMedia({ colorScheme: "dark" });
  await check("dark");
  await p.emulateMedia({ colorScheme: "light" });
  await check("light");
  await click("Overview");
  for (const width of [320, 390, 768, 1024, 1366]) {
    await p.setViewportSize({ width, height: 844 });
    await click("Judge QR code");
    const field = p.getByLabel("Dashboard URL");
    await field.fill("http://127.0.0.1:3000");
    assert.equal(await p.locator(".judge canvas").count(), 0);
    const address = "https://parkroute.example.org/";
    await field.fill(address);
    await p.locator(".judge canvas").waitFor();
    assert(
      await p.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth &&
          document.querySelector(".judge").scrollWidth <=
            document.querySelector(".judge").clientWidth,
      ),
    );
    if (width === 390) {
      if (process.env.PREVIEW) await p.screenshot({ path: "../.tools/qr.png" });
      const dl = p.waitForEvent("download");
      await click("Save PNG");
      const bytes = await readFile(await (await dl).path());
      const img = await p.evaluate(async (data) => {
        const im = new Image();
        im.src = "data:image/png;base64," + data;
        await im.decode();
        const c = document.createElement("canvas");
        c.width = im.width;
        c.height = im.height;
        const ctx = c.getContext("2d");
        ctx.drawImage(im, 0, 0);
        return {
          width: c.width,
          height: c.height,
          data: Array.from(ctx.getImageData(0, 0, c.width, c.height).data),
        };
      }, bytes.toString("base64"));
      assert.equal(
        jsQR(new Uint8ClampedArray(img.data), img.width, img.height)?.data,
        address,
      );
    }
    await click("Close QR");
    await theme("Dark");
    await check("dark");
    await theme("Light");
    await check("light");
  }
  await p.route("https://demo.example.org/**", async (route) => {
    const url = new URL(route.request().url());
    await route.fulfill({
      response: await p.request.fetch(
        (process.env.DRIVER_TEST_URL||"http://127.0.0.1:3000") + url.pathname + url.search,{headers:route.request().headers()},
      ),
    });
  });
  await p.goto("https://demo.example.org/?preview=private#id");
  await click("Judge QR code");
  assert.equal(
    await p.getByLabel("Dashboard URL").inputValue(),
    "https://demo.example.org/",
  );
  assert.deepEqual(errors, []);
  console.log(
    "Passed theme persistence, system changes, URL checks, PNG decoding and 5 widths",
  );
} finally {
  await b.close();
}
