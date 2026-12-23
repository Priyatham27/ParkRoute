import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const host = process.env.DRIVER_TEST_URL;
assert(host === "http://127.0.0.1:3379" && process.env.PARKROUTE_ADMIN_KEY);

const shotDir = path.resolve("..", ".tools", "review-shots");
fs.mkdirSync(shotDir, { recursive: true });

const browser = await chromium.launch({
  channel: process.env.BROWSER || "chrome",
});

const adminPage = await browser.newPage({ viewport: { width: 1366, height: 768 } });
const driverPages = [];
const errors = [];

adminPage.on("pageerror", (e) => errors.push("admin:" + e.message));
adminPage.on("response", async (r) => {
  if (r.request().method() !== "GET" || r.status() >= 400) {
    try {
      console.log("HTTP", r.request().method(), r.status(), r.url());
      if (r.status() >= 400) console.log("BODY", await r.text());
    } catch {}
  }
});
adminPage.setDefaultTimeout(20000);

const click = (p, name) => p.getByRole("button", { name, exact: true }).first().click();
const nav = (name) => adminPage.locator(".fleet-sidebar button", { hasText: name }).first().click();
const text = (p, t) => p.getByText(t, { exact: false }).first().waitFor({ timeout: 25000 });

async function checkNoOverflow(page, sizes, label) {
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(150);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    assert(!overflow, `Horizontal overflow on ${label} at ${width}x${height}`);
  }
}

try {
  if (process.env.PARKROUTE_PUBLIC_DEMO !== "true") {
    await adminPage.addInitScript(
      (key) => sessionStorage.setItem("dispatcher", key),
      process.env.PARKROUTE_ADMIN_KEY,
    );
  }
  await adminPage.goto(host);
  await adminPage.getByLabel("Operational mode").selectOption({ label: "Live Operations" });
  await text(adminPage, "Fleet Command");
  if (process.env.PARKROUTE_PUBLIC_DEMO === "true") {
    await text(adminPage, "Public");
  }

  await adminPage.getByLabel("Operational mode").selectOption({ label: "Historical Research" });
  await click(adminPage, "Load historical evaluation");
  await text(adminPage, "Held-out route errors");
  await adminPage.getByLabel("Operational mode").selectOption({ label: "Live Operations" });

  // 1. Load Rushikonda demonstration fleet
  await click(adminPage, "Load Demo Fleet");
  await text(adminPage, "Loaded Rushikonda demonstration fleet");
  await adminPage.getByRole("button", { name: /Driver A/ }).first().waitFor();

  for (const panel of ["Parking", "Optimization", "Earnings", "Analytics"]) {
    await nav(panel);
    await checkNoOverflow(adminPage, [[320, 780], [390, 844], [1366, 768]], panel);
  }

  // 2. Cap DR01..DR03 payloads at 12 kg and register DR04 & DR05 (12 kg each)
  // so 4*12=48 < 48.6 kg guarantees ALL 5 drivers receive feasible assignments
  await nav("Drivers");
  const editButtons = adminPage.getByRole("button", { name: "Edit", exact: true });
  for (let i = 0; i < 3; i++) {
    await editButtons.nth(i).click();
    await adminPage.locator("#drv-payload").fill("12");
    await click(adminPage, "Save Driver Changes");
    await text(adminPage, "Updated driver");
  }
  for (const [id, name, veh] of [
    ["DR04", "Driver D", "AP31GH1111"],
    ["DR05", "Driver E", "AP31IJ2222"],
  ]) {
    await adminPage.locator("#drv-id").fill(id);
    await adminPage.locator("#drv-name").fill(name);
    await adminPage.locator("#drv-veh").fill(veh);
    await adminPage.locator("#drv-payload").fill("12");
    await click(adminPage, "Add Driver");
    await text(adminPage, veh);
  }

  // 3. Optimize under FAIRNESS so all 5 drivers reliably receive assignments
  await nav("Optimization");
  const driverChecks = adminPage.locator(".fleet-card input[type=checkbox]");
  assert.equal(await driverChecks.count(), 5);
  for (const box of await driverChecks.all()) await box.uncheck();
  assert(await adminPage.getByRole("button", {name: "Compare Efficiency vs Balanced vs Fairness"}).isDisabled());
  for (const box of await driverChecks.all()) await box.check();
  await adminPage.getByLabel("Optimization strategy").selectOption("FAIRNESS");
  // Exercise the expiry UI without waiting two real minutes. The backend
  // clock and reservation expiry are independently covered by API tests.
  await adminPage.route("**/api/admin/fleet/optimize/preview", async (route) => {
    const response = await route.fetch();
    await route.fulfill({response, json: {...await response.json(), expires_at: 1}});
  }, {times: 1});
  await click(adminPage, "Run FAIRNESS Optimization");
  await text(adminPage, "Allocation preview expired");
  assert(await adminPage.getByRole("button", {name: "Confirm FAIRNESS Allocation"}).isDisabled());
  await driverChecks.first().uncheck();
  assert.equal(await adminPage.getByRole("button", {name: "Confirm FAIRNESS Allocation"}).count(), 0);
  await driverChecks.first().check();
  await click(adminPage, "Compare Efficiency vs Balanced vs Fairness");
  await text(adminPage, "Allocation Preview");
  await text(adminPage, "Provider-Validated");
  await adminPage.getByText("Allocation preview expired", {exact:false}).waitFor({state:"hidden"});
  await click(adminPage, "Confirm FAIRNESS Allocation");
  await text(adminPage, "Confirmed FAIRNESS fleet allocation");

  // 4. Pair ALL 5 independent mobile driver browser contexts
  await nav("Drivers");
  const pairButtons = adminPage.getByRole("button", { name: "Pair Phone" });
  const pairCount = await pairButtons.count();
  assert.equal(pairCount, 5, `Expected exactly 5 pairable drivers, got ${pairCount}`);

  const seenCodes = new Set();
  for (let i = 0; i < 5; i++) {
    await pairButtons.nth(i).click();
    const codeEl = adminPage.locator('[data-testid^="pair-code-"]').first();
    await codeEl.waitFor();
    const code = (await codeEl.innerText()).trim();
    assert(/^\d{6}$/.test(code), `Invalid 6-digit code: ${code}`);
    assert(!seenCodes.has(code), `Duplicate pairing code detected: ${code}`);
    seenCodes.add(code);

    const ctx = await browser.newContext({
      isMobile: true,
      hasTouch: true,
      viewport: { width: 390, height: 844 },
      permissions: ["geolocation"],
      geolocation: { latitude: 17.7812 + i * 0.0005, longitude: 83.3759, accuracy: 8 },
    });
    const dPage = await ctx.newPage();
    dPage.on("pageerror", (e) => errors.push(`driver${i}:${e.message}`));
    dPage.setDefaultTimeout(15000);
    await dPage.goto(host + (i === 0 ? "/driver" : "/driver/live"));
    await dPage.getByLabel("Driver code").fill(code);
    await click(dPage, "Connect");
    await dPage.getByRole("button", { name: "Start Shift" }).waitFor();
    driverPages.push({ ctx, page: dPage });

    // Close pairing modal on admin
    await adminPage.locator(".fleet-modal button").first().click();
  }

  // Verify all 5 paired phones remain independently connected after pairing the others
  for (let i = 0; i < driverPages.length; i++) {
    const dp = driverPages[i].page;
    await click(dp, "Start Shift");
    await dp.getByRole("button", { name: "Start Route" }).waitFor();
    await click(dp, "Enable location sharing");
    await click(dp, "Start Route");
  }

  // 5. Pick the earliest chronologically reserved driver to park & complete a delivery
  // (respecting strict P0-06 early-arrival future-reservation protection)
  const fleetJson = await adminPage.evaluate(async () => {
    const hdr = {};
    const k = sessionStorage.getItem("dispatcher");
    if (k) hdr["Authorization"] = "Bearer " + k;
    const r = await fetch("/api/admin/fleet", { headers: hdr });
    return await r.json();
  });
  const earliestRes = [...(fleetJson.reservations || [])]
    .filter((r) => r.status === "Reserved")
    .sort((a, b) => a.reserved_start - b.reserved_start)[0];
  const firstIdx = Math.max(
    0,
    (fleetJson.drivers || [])
      .filter((d) => d.assigned_count > 0)
      .findIndex((d) => d.id === earliestRes?.driver_id),
  );
  const p0 = driverPages[firstIdx].page;
  const p1 = driverPages[(firstIdx + 1) % driverPages.length].page;
  await click(p0, "Start Navigation");
  await click(p0, "I’m safely stopped at the bay");
  await click(p0, "Confirm Parking");
  await click(p0, "View Packages");
  await click(p0, "Start Walking");
  await click(p0, "I’m at the customer");
  await click(p0, "Confirm Delivery");
  await click(p0, "Mark delivered");

  // Driver 1 requests assistance independently while remaining phones stay online
  await click(p1, "Request assistance");
  await p1.getByLabel("Reason").selectOption("Dispatcher assistance");
  await click(p1, "Send report");
  await nav("Activity");
  const groups = adminPage.locator("details.fleet-activity");
  const assistance = groups.filter({ hasText: "Dispatcher assistance" });
  await assistance.locator("summary").waitFor();
  assert.equal(await assistance.count(), 1);
  assert.equal(await groups.count(), 6);
  assert.equal(await adminPage.locator(".fleet-activity[open]").count(), 0);
  await assistance.locator("summary").click();
  await text(adminPage, "Dispatcher assistance");
  const delivered = groups.filter({ hasText: "delivered by" });
  await delivered.locator("summary").click();
  assert.equal(await adminPage.locator(".fleet-activity[open]").count(), 2);
  await checkNoOverflow(adminPage, [[320, 720], [390, 844], [1366, 768]], "Activity");
  await delivered.locator("summary").click();
  await assistance.getByRole("button", { name: "Acknowledge" }).first().click();
  await text(adminPage, "Issue acknowledged.");
  assert.equal(await assistance.getAttribute("open"), "");

  // Check mobile Earnings tab on Driver 0 & Driver 1
  await click(p0, "Earnings");
  await text(p0, "₹40");
  await click(p1, "Earnings");
  await text(p1, "₹0");

  // Check Admin Earnings tab
  await nav("Earnings");
  await text(adminPage, "₹40");

  // 6. Verify Themes (Light / Dark / System) & Responsive viewports + capture screenshots in Git-ignored .tools/review-shots/
  await nav("Overview");
  await click(adminPage, "Choose theme");
  await click(adminPage, "light");
  assert.equal(
    await adminPage.evaluate(() => document.documentElement.dataset.theme),
    "light",
  );
  await adminPage.waitForTimeout(250);
  await checkNoOverflow(
    adminPage,
    [
      [1366, 768],
      [1440, 900],
      [1920, 1080],
    ],
    "Admin Desktop",
  );
  await adminPage.setViewportSize({ width: 1440, height: 900 });
  await adminPage.screenshot({ path: path.join(shotDir, "admin-desktop-light.png") });

  await click(adminPage, "Choose theme");
  await click(adminPage, "dark");
  assert.equal(
    await adminPage.evaluate(() => document.documentElement.dataset.theme),
    "dark",
  );
  await adminPage.waitForTimeout(250);
  await adminPage.screenshot({ path: path.join(shotDir, "admin-desktop-dark.png") });

  await click(adminPage, "Choose theme");
  await click(adminPage, "system");
  assert.equal(
    await adminPage.evaluate(() => localStorage.getItem("parkroute.theme") || ""),
    "system",
  );
  assert(
    ["light", "dark"].includes(
      await adminPage.evaluate(() => document.documentElement.dataset.theme),
    ),
  );

  await checkNoOverflow(
    p0,
    [
      [360, 800],
      [390, 844],
      [412, 915],
      [430, 932],
    ],
    "Driver Mobile",
  );
  await p0.setViewportSize({ width: 390, height: 844 });
  await p0.screenshot({ path: path.join(shotDir, "mobile-earnings.png") });

  // Drop one non-parked driver. Increase the fixture vehicles' spare capacity
  // after the initial allocation so there is room to accept those parcels.
  await nav("Drivers");
  const source = fleetJson.drivers[(firstIdx + 1) % driverPages.length].id;
  const oldIds = fleetJson.deliveries.filter(o => o.assigned_driver_id === source).map(o => o.delivery_id);
  assert(oldIds.length > 0);
  const rows = adminPage.locator(".fleet-driver-row");
  for (const d of fleetJson.drivers.filter(d => d.id !== source && d.id !== earliestRes.driver_id)) {
    await rows.filter({hasText:d.id}).getByRole("button", {name:"Edit",exact:true}).click();
    await adminPage.locator("#drv-payload").fill("50");
    await click(adminPage, "Save Driver Changes");
    await rows.filter({hasText:d.id}).getByText(/Payload 50 kg/).waitFor();
  }
  adminPage.once("dialog", dialog => dialog.accept());
  await rows.filter({hasText:source}).getByRole("button",{name:"Mark Unavailable"}).click();
  const review = adminPage.getByRole("region", {name: "Parcel handoff for " + source});
  await review.getByRole("button", {name:"Review handoff"}).click();
  const expected = (await adminPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll("[data-recipient]"));
    return rows.length ? rows.map(r => [r.dataset.recipient, r.querySelector("strong").textContent]) : null;
  },null,{timeout:30000}));
  const recipients = await expected.jsonValue();
  const confirm = review.getByRole("button", {name:"Confirm parcel handoff"});
  assert(await confirm.isDisabled());
  await review.getByRole("checkbox",{name:/verified physical transfer/}).check();
  const published = adminPage.waitForResponse(r => r.url().endsWith("/"+source+"/handoff"));
  await confirm.click();
  const response = await published;
  assert.equal(response.status(),200);
  const after = await response.json();
  for (const id of oldIds) {
    const order = after.deliveries.find(o => o.delivery_id === id);
    assert.equal(order.status,"ASSIGNED");
    assert(recipients.some(([owner,list]) => owner === order.assigned_driver_id && list.includes(id)));
  }
  assert.equal(after.drivers.find(d => d.id === earliestRes.driver_id).earned_paise,4000);
  await review.waitFor({state:"detached"});
  console.log("Expired preview, reviewed parcel handoff and existing earnings verified");

  // 7. Verify Simulation M1-M4 + CP-SAT Allocation Comparison + Historical Research remain intact
  await adminPage.getByLabel("Operational mode").selectOption({ label: "Simulation" });
  await text(adminPage, "Fleet status");
  await adminPage.getByRole("button", { name: "Research Lab" }).first().click();
  await text(adminPage, "CP-SAT Shared Parking");
  const comparison = adminPage.waitForResponse(
    r => r.url().endsWith("/api/simulation/allocation/compare") && r.request().method() === "POST",
    { timeout: 60000 },
  );
  await click(adminPage, "Compare Allocation Strategies");
  const simulation = await comparison;
  assert.equal(simulation.status(), 200, "Simulation comparison request failed");
  await text(adminPage, "Operational Time Breakdown by Strategy");
  await adminPage.screenshot({ path: path.join(shotDir, "simulation-comparison.png") });

  // Rehearse a presenter reset and both CSV paths on this disposable instance.
  await adminPage.getByLabel("Operational mode").selectOption({label:"Live Operations"});
  const resetWorkspace = async () => {
    await nav("Settings");
    await click(adminPage, "Reset Demo Workspace");
    await adminPage.getByLabel("Presenter key").fill(process.env.PARKROUTE_ADMIN_KEY);
    await adminPage.getByLabel("Type RESET to confirm").fill("RESET");
    const pending = adminPage.waitForResponse(r => r.url().endsWith("/fleet/demo/reset"));
    await click(adminPage, "Archive and reset");
    const result = await pending;
    assert.equal(result.status(), 200);
    const fresh = await result.json();
    for (const k of ["drivers","bays","deliveries","reservations","events"]) assert.equal(fresh[k].length, 0);
    assert.equal(fresh.earnings.daily_earned_paise, 0);
    await text(adminPage, "Demo reset.");
  };
  await resetWorkspace();
  await nav("Deliveries");
  const directory = path.resolve("public/demo");
  const allOrders = path.join(directory, "parkroute-15.csv");
  for (const row of fs.readFileSync(allOrders, "utf8").split("\n").slice(1,4)) {
    const [id,label,lat,lng,pkgs,wt,svc,notes,priority] = row.split(",");
    for (const [key,value] of Object.entries({id,label,lat,lng,pkgs,wt,svc,notes}))
      await adminPage.locator("#del-"+key).fill(value);
    await adminPage.locator("#del-prio").selectOption(priority);
    await click(adminPage, "Add Delivery Stop");
    await text(adminPage, "Added delivery " + id);
  }
  const importBatch = async (file, count) => {
    await adminPage.locator("#csv-upload").setInputFiles(file);
    const submit = adminPage.getByRole("button",{name:"Confirm Import ("+count+" stops)"});
    await submit.waitFor();
    const pending = adminPage.waitForResponse(r => r.url().endsWith("/deliveries/import"));
    await submit.click();
    const result = await pending;
    assert.equal(result.status(),200);
    assert.equal((await result.json()).snapshot.deliveries.length,15);
    await text(adminPage,"Imported "+count+" delivery stops.");
  };
  await importBatch(path.join(directory,"parkroute-remaining-12.csv"),12);
  await resetWorkspace();
  await nav("Deliveries");
  await importBatch(allOrders,15);
  await click(adminPage,"Preview default CSV");
  const confirmDefault = adminPage.getByRole("button",{name:"Confirm Import (6 stops)"});
  await confirmDefault.waitFor();
  assert(await confirmDefault.isDisabled());
  await adminPage.getByLabel(/Replace 15 existing stops/).check();
  const imported = adminPage.waitForResponse(r => r.url().endsWith("/deliveries/import"));
  await confirmDefault.click();
  const replacement = await (await imported).json();
  assert.equal(replacement.snapshot.deliveries.length,6);
  assert.equal(replacement.imported,6);
  console.log("Six-stop default preview and explicit replacement passed");
  await nav("Parking");
  await adminPage.locator("#parking-csv").setInputFiles(path.join(directory, "parkroute-parking-3.csv"));
  await text(adminPage, "P03 \u00b7 West Bay");
  await checkNoOverflow(adminPage, [[320, 720], [390, 844], [1366, 768]], "Parking preview");
  await click(adminPage, "Confirm parking import");
  await text(adminPage, "Imported 3 parking bays.");
  await click(adminPage, "Preview 3 demo bays");
  const updateBays = adminPage.getByLabel(/Replace settings for 3 matching bays/);
  await updateBays.waitFor();
  assert(await adminPage.getByRole("button", {name: "Confirm parking import"}).isDisabled());
  await updateBays.check();
  await click(adminPage, "Confirm parking import");
  await updateBays.waitFor({state: "hidden"});
  await nav("Deliveries");
  await click(adminPage, "Preview balanced CSV");
  const eight = adminPage.getByRole("button", {name: "Confirm Import (8 stops)"});
  await eight.waitFor();
  await adminPage.getByLabel(/Replace 6 existing stops/).check();
  await eight.click();
  await text(adminPage,"Imported 8 delivery stops.");
  console.log("Parking CSV upload, updates and balanced import passed");
  console.log("Presenter reset, manual entry, CSV append and full batch passed");
  assert.deepEqual(errors, []);
  console.log(`Multi-driver v2.1 E2E passed (${driverPages.length} simultaneous phones, 0 errors).`);
} catch (err) {
  try {
    console.log("ADMIN_BODY_SNAPSHOT:\n", (await adminPage.locator("body").innerText()).slice(0, 1500));
  } catch {}
  throw err;
} finally {
  for (const { ctx } of driverPages) {
    await ctx.close();
  }
  await browser.close();
}
