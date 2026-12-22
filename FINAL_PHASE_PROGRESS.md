# ParkRoute final phase · 22–23 December 2026 IST

Starting point 538d79a. The tracked tree was clean. Local checkpoint .tools/pre-final-538d79a.zip. No deployment, push or audit-folder changes.

## 1 · Baseline and providers

41 baseline tests passed. Existing operations.py already implements driver authentication and durable simulation state. The shared clock, manifest and delay regressions have tests. Outstanding issues included mixed feasibility cohorts, ambiguous work labels, synthetic-only routing and no live position path. Added backend/routing_provider.py, engine adapter and example environment entries. Provider fixtures cover traffic and WALK separation. Neither Google key was configured locally.

## 2 · Position and real coordinates

backend/live_dispatch.py, frontend/src/live.ts and LiveMap.tsx supply separate geographic validation, location authorization, matrix comparison, Google-only geometry and controls. Tested invalid, old and out-of-order fixes. Browser rehearsal used an emulated fix. Google connectivity was subsequently verified in a separate local check.

## 3 · Disruption workflow

Versioned live actions, one-use pairing, transient exclusions, lane waits, assistance and delivery confirmations are implemented. backend/test_live.py exercises changed rankings, closure, failed providers and preserved manifest. The browser demonstrated two consecutive changes to the original bay.

## 4 · Operational interfaces

Workspace.tsx, workspace.css and app/driver/LiveDriver.tsx provide the mode selector, dashboard, private QR, mobile actions and position controls. The original driver route remains available. TypeScript caught a missing event field. The mobile test caught a duplicate grid caption. Both were resolved. Updated synthetic work and coverage labels and paired benchmark comparisons.

## 5 · Historical research

backend/sample.py, amazon.py, research.py and Historical.tsx use the official small sample. scikit-learn 1.8.0 worked after 1.10.0 failed Windows library loading. Evaluated 2,038 stops across 13 routes. Lowest planned-time MAE was 46.09 seconds for count median. See [research](docs/ML_RESEARCH.md).

## 6 · Verification and handoff

58 backend tests passed. Frontend lint, types, production build and five browser scripts passed. backend/rehearsal.py and frontend/live-test.mjs reproduce the isolated run. Five local propagation times ranged from 355 to 1,153 ms. Zero OSM tiles loaded, offline grid tested. [Test report](docs/FINAL_TEST_REPORT.md) · [Architecture](docs/FINAL_ARCHITECTURE.md) · [Setup](docs/GOOGLE_MAPS_SETUP.md) · [Operations](docs/LIVE_OPERATIONS.md) · [Demo](docs/FINAL_DEMO_SCRIPT.md) · [30 jury answers](docs/FINAL_JURY_DEFENSE.md) · [Limits](docs/KNOWN_LIMITATIONS.md).

Field readiness remains conditional on an HTTPS phone test, observed loading sites and a verified deployment. Live mode supports one vehicle, four ordered stops, five candidate bays and one walking trip.

Additional regressions passed for restart privacy, revocation on re-pair and negative paired improvements. Local preview on 127.0.0.1 port 3378 uses the actual backend on port 8378. Dispatcher secret stays in .tools/field-preview/.env.admin. Dashboard and driver returned HTTP 200. Live dispatch starts empty.

## Local Google verification, 23 December 2026

The -Field launcher now reads both ignored env files. The client bundle contained the browser key only. The Google-backed two-browser run passed route selection, reassignment, parking and delivery. Timing and remaining physical tests are in the [report](docs/FINAL_TEST_REPORT.md).

## Mobile driver access

Added Connect Driver with one-use QR and six-digit code, remembered HttpOnly sessions, a phone-only HTTP gateway and a Cloudflare Quick Tunnel launcher. Run `./start-driver.ps1 -Mobile -Build` after stopping the previous preview. See [phone setup](docs/LIVE_OPERATIONS.md#temporary-phone-access). Local access and gateway isolation passed, including actual QR decoding in a test browser. 61 backend tests passed. After initial DNS failures the final public HTTPS link passed a mobile Edge check. Admin routes were blocked. Physical phone access remains unverified. No deployment or repository push.
