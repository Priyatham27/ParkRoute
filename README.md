# ParkRoute
Adaptive Multi-Carrier Parking-Aware Delivery Optimization

**One curb. Multiple carriers. Smarter deliveries.**

Infinity Hackathon 2026 · Mind Stone — Transportation and Logistics · PS-TRANS-04

Select **Live Operations** for one active dispatch, **Historical Research** for the Amazon service lab, or **Simulation** for the original fleet console. Pair the live phone from the assigned vehicle. Drivers can enter a six-digit code at `/driver/live` or scan the private QR. For phone access run `./start-driver.ps1 -Mobile -Build` and follow the [mobile setup](docs/LIVE_OPERATIONS.md#temporary-phone-access). Read the [field guide](docs/LIVE_OPERATIONS.md), [key setup](docs/GOOGLE_MAPS_SETUP.md), [rehearsal](docs/FINAL_DEMO_SCRIPT.md) and [verification report](docs/FINAL_TEST_REPORT.md). Run `python -m backend.sample` for the optional historical inputs.

In Simulation, ParkRoute runs a local fleet simulation in a synthetic district inspired by Dwaraka Nagar, Visakhapatnam. It compares a driving baseline, independent grouping, protected slots and adaptive scheduling.

![Dispatch console](overview.png)

## Run locally

For the Google-enabled laptop preview run `./start-driver.ps1 -Field -Build` with the two local environment files described in [Google setup](docs/GOOGLE_MAPS_SETUP.md). Open [the field preview](http://127.0.0.1:3378/) for automatic local access.

Use Node 24 with npm and Python 3.12–3.14. The verified environment used Windows, Python 3.14.3 and Node 24.13.0. Python 3.12 was blocked by local Windows application control. Other Python versions and Unix scripts have not been run here.

From this folder on Windows, run `./setup.ps1` once, then `./start.ps1`. On macOS or Linux use `sh setup.sh` and `sh start.sh`. Setup downloads packages and builds the frontend. This workspace already has the environment and production build. Stop existing instances before starting another pair. Ctrl+C stops the launcher.

Open [the console](http://127.0.0.1:3000) and [API explorer](http://127.0.0.1:8000/docs). Sign in with the backend's local `.env.admin` value or configured `PARKROUTE_ADMIN_KEY`. Simulation works without Google credentials. OpenStreetMap loads by default in Simulation. Tap the map source to switch to the synthetic grid. A missing tile service triggers the local schematic. Retry from the map when connected. Keep this prototype private.

### Manual development
Create a venv with `python -m venv .venv`. Activate with `.venv\Scripts\Activate.ps1` or `source .venv/bin/activate`. Run the following in two shells.

```
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.main:app
```

```
cd frontend
npm ci
npm run dev -- -H 127.0.0.1
```

For production use `npm run build` and `npm start -- -H 127.0.0.1` in frontend. Rebuild after frontend edits or changes to frontend/.env.local. Use the trailing slash from frontend/.env.example.

## Vercel and Railway
Set the Vercel project root to `frontend`. In Production, set `BACKEND_URL=https://parkroute-production.up.railway.app` without an API path. Leave `NEXT_PUBLIC_API_URL` unset or set it to `/api/` so the browser uses the same-origin Next.js proxy. Redeploy after changing these variables. Sign in and check the dashboard. Protected API requests require a bearer token. Local builds default to FastAPI on port 8000 when `BACKEND_URL` is unset.

## Appearance and judge access
Use the header theme icon to choose Dark (default), Light or System. System follows the device while the page is open. Preferences stay in this browser.

Open **Judge QR** in the header to share the dashboard. On a hosted site it uses the current origin without query strings or fragments. On localhost, paste the deployed frontend URL or a reachable LAN URL. Confirm that the address opens on a phone before printing. Use **Save PNG** for slides or **Copy link** to share directly. QR generation runs in the browser. Everyone using one backend shares the same simulation and controls.

Run `node display-test.mjs` from frontend with both local services running to check themes, mobile layout and QR decoding. The test simulates a hosted origin locally.

## Phone layout
The dashboard uses a bottom navigation bar on narrow screens. More opens Analytics, Research Lab and Settings. Tap the expand icon for a full-screen map. Select a vehicle to keep it in view as simulated playback advances. OpenStreetMap supplies the background. Routes and vehicle positions still come from the simulator.

The default launchers listen only on this computer. To test on a physical phone over a **trusted private Wi-Fi network**, run the backend on 127.0.0.1 as usual. From frontend, use `npm start -- -H YOUR_PC_LAN_IP` in place of the loopback frontend. Open `http://YOUR_PC_LAN_IP:3000` on the phone. Substitute the computer's Wi-Fi IPv4 address from ipconfig. The browser uses same-origin /api requests forwarded by Next.js, so only the web port needs to be reachable. Use disposable test state. Plain HTTP on the LAN is unsuitable for credentials or phone GPS. Stop that listener after testing. Avoid public networks and port forwarding.

Run `node mobile.mjs` in frontend with both default servers active for mobile viewport checks. Set REQUIRE_OSM=1 to require downloaded tiles as well. The desktop smoke test uses the local grid.

## Demo
Choose Live Simulation, load the reservation conflict, leave playback paused and delay V01 by 12 minutes. Compare the two calendars under Bay Reservations. Reload the conflict for a separate P01 closure. See [demo script](docs/DEMO_SCRIPT.md).

## Verification
With the environment active run `python -m pytest -q`, `python -m backend.measure` and `python -m backend.amazon backend/fixtures` from the root. In frontend run `npm run lint`, `npx tsc --noEmit` and `npm run build`. With both services running, `node smoke.mjs` uses installed Edge, modifies demo state, runs a benchmark and saves overview.png. Set BROWSER=chrome to use installed Chrome.

## Troubleshooting
Check /health on port 8000 if the map is absent. Keep both servers on loopback ports 3000 and 8000. Inspect server logs with the manual commands. If a bay is missing, clear vehicle filters and reset the scenario. Reset discards edits. Restore defaults in Settings clears saved preferences. Use one active tab because each running console advances the same server clock. After a code update restart both processes. SQLite is created in the working directory.

## Technical guide
[Architecture](docs/ARCHITECTURE.md) · [Algorithms](docs/ALGORITHMS.md) · [API](docs/API.md) · [Research](docs/RESEARCH.md) · [Data](docs/DATA_SOURCES.md) · [Measured results](docs/BENCHMARKS.md) · [Jury Q&A](docs/JURY_DEFENSE.md) · [Limitations](docs/LIMITATIONS.md)
