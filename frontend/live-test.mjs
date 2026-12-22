import jsQR from "jsqr";
import { gateway } from "./mobile-preview.mjs";
import { once } from "node:events"; // Disposable local fixture only. Never point this script at deployed data.
import { chromium } from "playwright";
import assert from "node:assert/strict";
const host = process.env.DRIVER_TEST_URL;
assert(host === "http://127.0.0.1:3377" && process.env.PARKROUTE_ADMIN_KEY);
const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
});
const mobile = gateway(3377, 8377);
mobile.listen(0, "127.0.0.1");
await once(mobile, "listening");
const mobileOrigin = "http://127.0.0.1:" + mobile.address().port;
const admin = await browser.newPage({ viewport: { width: 1366, height: 768 } });
const phoneContext = await browser.newContext({
  isMobile: true,
  hasTouch: true,
  viewport: { width: 390, height: 844 },
  permissions: ["geolocation"],
  geolocation: { latitude: 17.7, longitude: 83.3, accuracy: 8 },
});
const phone = await phoneContext.newPage();
const errors = [];
for (const page of [admin, phone]) {
  page.on("pageerror", (e) => errors.push(e.message));
  page.setDefaultTimeout(8000);
}
const click = (p, name) =>
  p.getByRole("button", { name, exact: true }).first().click();
const tap = (name) => click(phone, name);
const fill = async (values) => {
  for (const [k, v] of Object.entries(values))
    await admin.locator('[name="' + k + '"]').fill(String(v));
};
const text = (page, t) => page.getByText(t, { exact: false }).first().waitFor();
const measure = async (name, start, finish) => {
  const t = Date.now();
  await start();
  await finish();
  console.log(name, Date.now() - t, "ms");
};
async function size(page, sizes) {
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(150);
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const box = await page.locator(".geoMap").boundingBox();
    assert(box.height > 120);
    console.log(width, height, box.height);
  }
}
try {
  if (process.env.PARKROUTE_PUBLIC_DEMO !== "true")
    await admin.addInitScript(
      (key) => sessionStorage.setItem("dispatcher", key),
      process.env.PARKROUTE_ADMIN_KEY,
    );
  await admin.goto(host);
  await admin
    .getByLabel("Operational mode")
    .selectOption({ label: "Live Operations" });
  await text(admin, "No dispatch yet");
  if (process.env.PARKROUTE_PUBLIC_DEMO === "true") {
    assert.equal(
      await admin.evaluate(() => sessionStorage.getItem("dispatcher")),
      null,
    );
    assert.equal(await admin.getByLabel("Dispatcher key").count(), 0);
  }
  for (const [i, id] of ["A", "B", "C"].entries()) {
    await click(admin, "Parking");
    await fill({
      ref0: id,
      lat0: 17.702 + i * 0.001,
      lng0: 83.3,
      name: "Bay " + id,
      access: "Test access",
      max_minutes: 30,
      search: 10,
    });
    await admin.locator("[name=permitted]").check();
    await admin.locator("[name=status]").selectOption("AVAILABLE_REPORTED");
    await click(admin, "Save observation");
    await text(admin, "Edit " + id);
  }
  await click(admin, "Create dispatch");
  await fill({
    ref0: "D1",
    lat0: 17.703,
    lng0: 83.304,
    count0: 2,
    weight0: 4,
    service0: 60,
    vehicle: "V1",
    payload: 200,
    kg: 12,
    packages: 6,
    meters: 900,
  });
  await click(admin, "Add stop");
  await fill({
    ref1: "D1",
    lat1: 17.704,
    lng1: 83.305,
    count1: 1,
    weight1: 17,
    service1: 30,
    payload: 20,
  });
  await click(admin, "Assign deliveries");
  await text(admin, "Stops 1 and 2 share reference D1");
  assert.equal(await admin.locator(":focus").getAttribute("name"), "ref1");
  await fill({ ref1: "D2" });
  await click(admin, "Assign deliveries");
  await text(admin, "Total weight 21 kg exceeds vehicle payload 20 kg");
  assert.equal(await admin.locator(":focus").getAttribute("name"), "payload");
  assert.equal(await admin.locator("[name=ref1]").inputValue(), "D2");
  await click(admin, "Remove last");
  await fill({ payload: 200, weight0: 0 });
  await click(admin, "Assign deliveries");
  await text(admin, "Stop 1 weight");
  await fill({ weight0: 4 });
  await click(admin, "Assign deliveries");
  // Exercise HTTPS QR generation with a reserved test hostname. Stay on loopback.
  const testOrigin = "https://phone.example.invalid";
  await admin.route(host + "/api/admin/live/pair", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), origin: testOrigin },
    });
  });
  await click(admin, "Connect Driver");
  const pin = await admin.getByTestId("pair-code").innerText();
  const firstLink = await admin.getByText("Open driver").getAttribute("href");
  assert(/^\d{6}$/.test(pin));
  await phone.goto(mobileOrigin + "/");
  await phone
    .getByLabel("Driver code")
    .fill(pin.slice(0, 3) + " " + pin.slice(3));
  await tap("Connect");
  await phone.getByText("Start Shift").first().waitFor();
  const reopened = await phone.context().newPage();
  await reopened.goto(mobileOrigin + "/driver/live");
  await reopened.getByText("Start Shift").first().waitFor({ timeout: 6000 });
  await reopened.close();
  await tap("Profile");
  await tap("Sign out");
  await text(phone, "Connect to Dispatch");
  await click(admin, "Connect Driver");
  await admin.waitForFunction(
    (old) =>
      document.querySelector('a[href*="#live="]')?.href &&
      document.querySelector('a[href*="#live="]').href !== old,
    firstLink,
  );
  const url = await admin.getByText("Open driver").getAttribute("href");
  const pixels = await admin.locator(".connectBox svg").evaluate(async (el) => {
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
    decoded?.data === url && url.startsWith(testOrigin + "/driver/live#live="),
    "Pairing QR mismatch",
  );
  await phone.goto(decoded.data.replace(testOrigin, mobileOrigin));
  await tap("Start Shift");
  await measure(
    "GPS → admin",
    () => tap("Enable location sharing"),
    () => text(admin, "GPS ±"),
  );
  await tap("Start Route");
  await text(admin, "Reserved · B");
  await size(admin, [
    [1366, 768],
    [1440, 900],
    [1920, 1080],
  ]);
  await size(phone, [
    [360, 800],
    [390, 844],
    [412, 915],
    [430, 932],
  ]);
  await tap("Parking unavailable?");
  await measure(
    "report → admin",
    () => tap("Send report"),
    () => text(admin, "Reserved · C"),
  );
  await text(phone, "Parking location updated");
  await tap("View Updated Route");
  await click(admin, "Edit C");
  await admin.locator("[name=status]").selectOption("CLOSED");
  await measure(
    "closure → driver",
    () => click(admin, "Save observation"),
    () => text(phone, "Parking location updated"),
  );
  await text(phone, "Bay A (A)");
  await tap("View Updated Route");
  await tap("Start Navigation");
  await tap("I’m safely stopped at the bay");
  await measure(
    "park → admin",
    () => tap("Confirm Parking"),
    () => text(admin, "Parked · A"),
  );
  for (const label of [
    "View Packages",
    "Start Walking",
    "I’m at the customer",
    "Confirm Delivery",
  ])
    await tap(label);
  await measure(
    "delivery → admin",
    () => tap("Mark delivered"),
    () => text(admin, "D1 · Delivered"),
  );
  await tap("Return to Vehicle");
  await tap("I’m back at the vehicle");
  await tap("End Shift");
  await text(phone, "Shift finished");
  await text(admin, "Shift ended");
  await admin
    .getByLabel("Operational mode")
    .selectOption({ label: "Historical Research" });
  await click(admin, "Load historical evaluation");
  await admin.getByText("46.09").first().waitFor({ timeout: 60000 });
  await admin.getByLabel("Historical route").selectOption({ index: 1 });
  await text(admin, "s planned");
  await fill({ count: 2, depth_cm: 20, height_cm: 10, width_cm: 20 });
  await click(admin, "Estimate");
  await text(admin, "planned seconds");
  assert.deepEqual(errors, []);
  console.log("Fixture workflow passed");
} catch (e) {
  for (const p of [admin, phone])
    console.log((await p.locator("body").innerText()).slice(0, 700));
  throw e;
} finally {
  mobile.close();
  mobile.closeAllConnections();
  await browser.close();
}
