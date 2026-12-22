import { chromium } from "playwright";
const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1366, height: 768 },
  });
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.stack));
  page.on("response", (r) => {
    if (r.status() >= 400) errors.push(r.url());
  });
  page.on("console", (m) => {
    if (m.type() === "error" && !m.location().url.startsWith("https://tile.openstreetmap.org/")) errors.push(m.text());
  });
  await page.addInitScript(()=>localStorage.setItem("parkroute.map","grid"))
  await page.addInitScript(k=>sessionStorage.setItem("dispatcher",k),process.env.PARKROUTE_ADMIN_KEY)
  await page.request.post((process.env.DRIVER_TEST_URL||"http://127.0.0.1:3000")+"/api/scenarios/load",{headers:{Authorization:"Bearer "+process.env.PARKROUTE_ADMIN_KEY},data:{scenario:0}})
  await page.goto(process.env.DRIVER_TEST_URL||"http://127.0.0.1:3000");
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).first().click();
  const action = async (name) => {
    const res = page.waitForResponse((r) => r.request().method() === "POST");
    await click(name);
    const response = await res;
    if (!response.ok()) throw Error(await response.text());
    await page.waitForTimeout(350);
    return response.json();
  };
  await page.locator(".leaflet-container canvas").first().waitFor();
  await page.screenshot({ path: "../overview.png" });
  await action("Optimize routes");
  await click("Route Optimizer");
  await click("Live Simulation");
  await action("Load reservation conflict");
  let s = await action("Delay vehicle");
  if (s.runs[3].rows[0].start !== 180) throw Error("adaptive");
  s = await action("Block bay");
  if (s.runs[3].rows.some((x) => x.bay === "P01")) throw Error("closed");
  await action("Restore bay");
  const stepped=await action("Step");
  if(stepped.now!==30)throw Error("step");
  await action("Play or pause");
  const tick=await page.waitForResponse(r=>r.url().endsWith("/simulation/state")&&r.request().method()==="GET")
  if((await tick.json()).now<=stepped.now)throw Error("clock");
  await action("Play or pause");
  await click("Bay Reservations");
  await page.locator(".track button").first().click();
  await page.locator(".shade button").click();
  await click("Analytics");
  await page.locator(".recharts-surface").first().waitFor();
  await click("Research Lab");
  await action("Run M1 – M4");
  await page
    .getByText(/Finished/)
    .first()
    .waitFor();
  for(const type of ["CSV","JSON"]){
    const dl=page.waitForEvent("download")
    await click(type)
    if(await (await dl).failure())throw Error(type)
  }
  await click("Settings");
  await action("Restore defaults");
  await click("Overview");
  await page.setViewportSize({width:390,height:844})
  await page.locator(".leaflet-container").waitFor()
  if(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth))throw Error("mobile overflow")
  console.log("Smoke complete", errors);
  if (errors.length) process.exitCode = 1;
} finally {
  await browser.close();
}


