# ParkRoute 2.0
Adaptive Multi-Driver Parking-Aware Fleet Optimization & Coordination Platform

**One curb. Multiple drivers. Fairer, smarter deliveries.**

Infinity Hackathon 2026 · Mind Stone — Transportation and Logistics · PS-TRANS-04

Select **Live Operations** for multi-driver fleet dispatch (1–5 drivers, up to 20 stops, OR-Tools CP-SAT optimization, shared parking calendar, and ₹40/stop demonstration earnings), **Historical Research** for the Amazon service lab, or **Simulation** for the synthetic Dwaraka Nagar fleet console and strategy allocation comparison.

![Dispatch console](overview.png)

## ParkRoute 2.0 Highlights
- **Multi-Driver Fleet Operations**: Manage 1–5 drivers and vehicles from a common depot with independent QR / 6-digit phone pairing at `/driver/live` or `/driver`. Simulation pairing still uses `/driver/access`.
- **Constrained Fleet Optimization (`EFFICIENCY`, `BALANCED`, `FAIRNESS`)**: OR-Tools CP-SAT solver pairing Google traffic-aware driving legs with closed walking loops (≤4 stops, payload vs walking carry limits, shared bay capacity, and Jain's fairness index).
- **Shared Parking Coordination & Replanning**: Fleet-wide multi-lane reservation calendar with overrun detection, bay closure replanning, and confirmed physical parcel handoff on driver dropout.
- **Demonstration Earnings Ledger**: Atomic transactional ₹40/stop credits (`(dispatch_id, delivery_id)` unique constraint), rate snapshots, and IST driver/admin breakdowns.
- **Rushikonda Demo Fleet**: One-click **Load Demo Fleet** (3 drivers, 15 stops, 5 fictional bays) plus CSV batch validation and template download.

Planning leaves 30 seconds between new reservations on the same lane. Drivers must still verify that the bay is free. When a comparison cannot find a qualifying Balanced or Fairness alternative, the dashboard identifies the validated Efficiency plan used as a fallback.

### Historical research data

The bundled `backend/fixtures/service_stops.json.gz` contains stop-level aggregates from the [Amazon Last Mile Routing Research Challenge 2021](https://registry.opendata.aws/amazon-last-mile-challenges/) model apply sample under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Route IDs were replaced and coordinates, package identifiers and travel matrices omitted. The evaluation uses the same package dimensions, time windows and planned service times as the raw sample. Deployments without raw downloads use this file. Set `PARKROUTE_AMAZON_DIR` to use a separate complete dataset.

## Run locally

For the Google-enabled laptop preview run `./start-driver.ps1 -Field -Build` with the two local environment files described in [Google setup](docs/GOOGLE_MAPS_SETUP.md). Open [the field preview](http://127.0.0.1:3378/) for automatic local access. For phone access run `./start-driver.ps1 -Mobile -Build` and follow the [mobile setup](docs/LIVE_OPERATIONS.md#temporary-phone-access).

Use Node 24 with npm and Python 3.12–3.14. The verified environment used Windows, Python 3.14.3 and Node 24.13.0. From this folder on Windows, run `./setup.ps1` once, then `./start.ps1`. On macOS or Linux use `sh setup.sh` and `sh start.sh`.

### Manual development
```
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```
cd frontend
npm ci
npm run dev -- -H 127.0.0.1
```

For production use `npm run build` and `npm start -- -H 127.0.0.1` in `frontend`.

## Vercel and Railway
Set the Vercel project root to `frontend`. In Production, set `BACKEND_URL=https://parkroute-production.up.railway.app` without an API path. Leave `NEXT_PUBLIC_API_URL` unset or set it to `/api/` so the browser uses the same-origin Next.js proxy.

On Railway, run a single Uvicorn worker (`uvicorn backend.main:app --host 0.0.0.0 --port $PORT`) because volatile GPS fixes, Google polylines, and `state_version` coordination live alongside SQLite. Attach persistent storage if operational dispatch and earnings records must survive container redeployments.

## Verification
- Backend tests: `python -m pytest -q`
- Frontend lint, typecheck & build: `cd frontend && npm run lint && npx tsc --noEmit && npm run build`
- Multi-driver E2E rehearsal (isolated fixture): `python -m backend.rehearsal_v2`
- Simulation smoke & theme checks (isolated fixture): `python -m backend.rehearsal`

## ParkRoute 2.0 Documentation
- [V2 Architecture](docs/V2_ARCHITECTURE.md)
- [V2 Optimization Specification](docs/V2_OPTIMIZATION.md)
- [V2 Admin Guide](docs/V2_ADMIN_GUIDE.md)
- [V2 Driver Guide](docs/V2_DRIVER_GUIDE.md)
- [V2 Demo Script](docs/V2_DEMO_SCRIPT.md)
- [V2 Jury Defense](docs/V2_JURY_DEFENSE.md)
- [V2 Test Report](docs/V2_TEST_REPORT.md)

## Legacy Technical Guides
[Architecture](docs/ARCHITECTURE.md) · [Algorithms](docs/ALGORITHMS.md) · [API](docs/API.md) · [Research](docs/RESEARCH.md) · [Data](docs/DATA_SOURCES.md) · [Measured results](docs/BENCHMARKS.md) · [Jury Q&A](docs/JURY_DEFENSE.md) · [Limitations](docs/LIMITATIONS.md)
