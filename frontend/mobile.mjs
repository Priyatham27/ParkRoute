import { chromium } from "playwright";
import assert from "node:assert/strict";
const b = await chromium.launch({ channel: process.env.BROWSER || "msedge" });
try {
  const page = await b.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("requestfailed", (r) => {
    if (r.url().includes("openstreetmap.org"))
      console.log(r.failure().errorText);
  });
  const tap = (name) =>
    page.getByRole("button", { name, exact: true }).first().tap();
  await page.addInitScript(k=>sessionStorage.setItem("dispatcher",k),process.env.PARKROUTE_ADMIN_KEY)
  await page.goto(process.env.DRIVER_TEST_URL||"http://127.0.0.1:3000");
  await page.locator(".leaflet-container canvas").first().waitFor();
  await page.waitForFunction(
    () =>
      document.querySelector(".leaflet-tile-loaded") ||
      document.body.innerText.includes("Retry"),
    null,
    { timeout: 13000 },
  );
  await page.waitForTimeout(500);
  const tiles = await page.locator(".leaflet-tile-loaded").count();
  console.log("OSM tiles", tiles);
  await page.screenshot({ path: "../mobile.png" });
  if (tiles) {
    await page.getByText("OpenStreetMap contributors").waitFor();
    await tap("OpenStreetMap");
  }
  if (
    (await page
      .locator(".map-tools button")
      .first()
      .getAttribute("aria-pressed")) === "true"
  )
    await tap("OpenStreetMap");
  await page.route("https://tile.openstreetmap.org/**", (route) =>
    route.abort(),
  );
  await tap("OpenStreetMap");
  await page.getByText("Offline · Retry").waitFor();
  await page.getByText("Synthetic grid").waitFor();
  await tap("Full screen map");
  const rect = await page.locator(".expanded").boundingBox();
  assert.equal(rect.width, 390);
  assert.equal(rect.height, 844);
  await tap("Exit full screen");
  await page.locator("summary").first().tap();
  await page.getByText("Walking", { exact: true }).first().tap();
  await page.locator("summary").first().tap();
  await page.evaluate(() => localStorage.setItem("parkroute.map", "grid"));
  await page.reload();
  const views = [
    "Overview",
    "Route Optimizer",
    "Live Simulation",
    "Bay Reservations",
    "Analytics",
    "Research Lab",
    "Settings",
  ];
  for (const width of [320, 390, 430, 768]) {
    await page.setViewportSize({ width, height: 844 });
    for (const [i, name] of views.entries()) {
      if (i >= 4) await tap("More");
      await tap(name);
      await page
        .getByRole("heading", { name, exact: true, level: 1 })
        .waitFor();
      await page.waitForTimeout(180);
      const w = await page.evaluate(() => document.documentElement.scrollWidth);
      if (w > width) errors.push([width, name, w]);
    }
  }
  console.log("28 layouts", errors);
  assert.deepEqual(errors, []);
  if (process.env.REQUIRE_OSM) assert(tiles > 0);
} finally {
  await b.close();
}
