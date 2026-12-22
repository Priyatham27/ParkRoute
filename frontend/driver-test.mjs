import { chromium } from "playwright";
import assert from "node:assert/strict";
import jsQR from "jsqr";
import fs from "node:fs";
const host = process.env.DRIVER_TEST_URL;
assert(
  host && process.env.PARKROUTE_ADMIN_KEY,
  "Set DRIVER_TEST_URL and PARKROUTE_ADMIN_KEY on disposable test data",
);
const out = process.env.DRIVER_SHOTS || "../docs/driver";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
});
const admin = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const phone = await browser.newPage({
  viewport: { width: 390, height: 844 },
  isMobile: true,
  hasTouch: true,
});
const errors = [];
for (const p of [admin, phone]) {
  p.setDefaultTimeout(6000);
  p.on("pageerror", (e) => errors.push(e.message));
  await p.route("**://tile.openstreetmap.org/**", (r) => r.abort());
}
const btn = (p, name) => p.getByRole("button", { name, exact: true }).first();
const tap = async (name) => {
  await btn(phone, name).tap();
  await phone.waitForTimeout(290);
};
const click = async (name) => {
  await btn(admin, name).click();
  await admin.waitForTimeout(450);
};
const shot = async (n, p = phone) => {
  await p.waitForTimeout(400);
  await p.screenshot({ path: out + "/" + n + ".png" });
};
const pair = async () => {
  await click("Open Driver App");
  await admin.getByLabel("Pair vehicle").selectOption("V01");
  await admin.getByLabel("Phone origin").fill("http://192.168.1.50:3277");
  await click("Generate driver access");
  await admin.getByText("Copy link", { exact: true }).waitFor();
  const link = await admin
    .getByText("Open preview", { exact: true })
    .getAttribute("href");
  const pixels = await admin
    .locator("svg[width='178']")
    .evaluate(async (el) => {
      const im = new Image();
      im.src =
        "data:image/svg+xml;charset=utf-8," +
        encodeURIComponent(new XMLSerializer().serializeToString(el));
      await im.decode();
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 534;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(im, 0, 0, 534, 534);
      return Array.from(ctx.getImageData(0, 0, 534, 534).data);
    });
  const decoded = jsQR(new Uint8ClampedArray(pixels), 534, 534);
  assert(
    decoded?.data === "http://192.168.1.50:3277" + link,
    "Driver QR mismatch",
  );
  await phone.goto(host + link);
  await btn(phone, "Start Shift").waitFor();
  assert(!phone.url().includes("pair="));
  await click("Close driver panel");
};
try {
  await admin.addInitScript(() =>
    localStorage.setItem("parkroute.map", "grid"),
  );
  await admin.goto(host);
  await admin
    .getByLabel("Dispatcher key")
    .fill(process.env.PARKROUTE_ADMIN_KEY);
  await click("Open dashboard");
  await admin.getByLabel("Scenario", { exact: true }).selectOption("8");
  await admin.waitForTimeout(600);
  await click("Optimize routes");
  await pair();
  await phone.locator(".leaflet-container").waitFor();
  await shot("01-home");
  for (const [width, height] of [
    [360, 800],
    [375, 812],
    [390, 844],
    [412, 915],
    [430, 932],
    [768, 1024],
    [1366, 768],
    [1920, 1080],
  ]) {
    await phone.setViewportSize({ width, height });
    await phone.waitForTimeout(410);
    const [w, bottom, nav, h] = await phone.evaluate(() => [
      document.documentElement.scrollWidth,
      document.querySelector(".dr-primary").getBoundingClientRect().bottom,
      document.querySelector(".dr-nav").getBoundingClientRect().top,
      document.querySelector(".dm").clientHeight,
    ]);
    console.log(width, height, w, bottom, nav, h);
    assert(w <= width && bottom <= nav + 1 && h >= 175);
    if (width === 1366) await shot("desktop");
  }
  await phone.setViewportSize({ width: 390, height: 844 });
  await phone.context().setOffline(true);
  await phone.getByText(/Connection lost/).waitFor();
  assert(await btn(phone, "Start Shift").isDisabled());
  await phone.context().setOffline(false);
  await phone.getByText(/Connection lost/).waitFor({ state: "hidden" });
  await tap("Start Shift");
  await tap("Start Route");
  await shot("02-assigned");
  await tap("Parking unavailable?");
  await shot("04-report");
  await tap("Submit report");
  await btn(phone, "View Updated Route").waitFor();
  await shot("05-reassigned");
  await admin
    .getByText(/V01 .*Parking updated from P01 to P02/)
    .first()
    .waitFor();
  await tap("View Updated Route");
  await tap("Start Navigation");
  await shot("03-active");
  await tap("I’m safely stopped at the bay");
  await tap("Confirm Parking");
  await tap("View Packages");
  await shot("06-packages");
  await tap("Start Walking");
  await shot("07-walking");
  await tap("I’m at the customer");
  await tap("Confirm Delivery");
  await shot("08-confirm");
  await tap("Delivered successfully");
  await btn(phone, "Return to Vehicle").waitFor();
  await phone.reload();
  await btn(phone, "Return to Vehicle").waitFor();
  await click("Open Driver App");
  await admin.getByText("D01 · Completed", { exact: true }).waitFor();
  assert.match(await admin.locator(".fleet").first().innerText(), /1 left/);
  await shot("09-dispatch", admin);
  await click("Close driver panel");
  await tap("Return to Vehicle");
  await tap("I’m back at the vehicle");
  for (const a of [
    "Start Navigation",
    "I’m safely stopped at the bay",
    "Confirm Parking",
    "View Packages",
    "Start Walking",
    "I’m at the customer",
    "Report delivery issue",
    "Submit report",
    "Return to Vehicle",
    "I’m back at the vehicle",
    "End Shift",
  ])
    await tap(a);
  for (const t of [
    "History",
    "Deliveries",
    "Profile",
    "Notifications",
    "Home",
  ]) {
    await phone.getByRole("link", { name: t, exact: true }).tap();
    await phone.waitForTimeout(350);
    if (t === "History")
      assert.match(
        await phone.locator("body").innerText(),
        /Dispatch activity/,
      );
  }
  await admin.getByLabel("Scenario", { exact: true }).selectOption("7");
  await admin.waitForTimeout(400);
  await click("Live Simulation");
  await admin.getByLabel("Bay", { exact: true }).first().selectOption("P02");
  await click("Block bay");
  await pair();
  for (const a of [
    "Start Shift",
    "Start Route",
    "Parking unavailable?",
    "Submit report",
  ])
    await tap(a);
  await btn(phone, "Retry assignment").waitFor();
  await shot("10-blocked");
  await tap("Request assistance");
  await tap("Send request");
  await admin
    .getByText(/Dispatcher assistance requested/)
    .first()
    .waitFor();
  await admin.getByLabel("Scenario", { exact: true }).selectOption("0");
  await phone.getByText("Demo access").waitFor();
  assert.deepEqual(errors, []);
  console.log("Driver browser workflow passed");
} catch (e) {
  console.log((await phone.locator("body").innerText()).slice(0, 500));
  console.log(errors.slice(0, 3));
  throw e;
} finally {
  await browser.close();
}
