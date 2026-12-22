# Final test report

Local verification on Windows, 22–23 December 2026 IST. Python 3.14.3, scikit-learn 1.8.0, Next.js 16.5.3 and headless Edge. Starting revision 538d79a.

## Automated results

| Check | Result |
|---|---|
| Baseline python -m pytest -q | 41 passed |
| Before mobile access changes, python -m pytest -q | 58 passed, one Starlette TestClient deprecation warning |
| npm run lint and npx tsc --noEmit in frontend | Passed |
| npm run build in isolated frontend copy | Passed |
| python -m backend.research | 13 route folds, 2,038 labeled stops, count median selected |
| live-test.mjs | Passed two isolated browser contexts, emulated geolocation and fixture costs, historical inspection and estimate |
| mobile.mjs | Passed 28 layouts including the offline fallback. Zero downloaded OSM tiles |
| smoke.mjs | Passed grid simulation actions |
| display-test.mjs | Passed themes, system changes, URL checks, PNG QR decoding and five widths |
| driver-test.mjs | Passed legacy simulation pairing, workflow, disruption and assistance |

The mobile suite initially found a duplicate grid label. Renaming the mode caption resolved it. Windows blocked a native module from scikit-learn 1.10.0. Version 1.8.0 loaded and completed the grouped evaluation.

Provider tests use HTTP fixtures for traffic preferences, field masks, walking legs, malformed coordinates, missing key, quota, authorization, server failures and fallback handling. Live tests exercise paired access, rejected positions, manual location, policy limits, altered traffic, expired reports, repeated commands, stale versions, capacity waits, occupied reports, closure, blocked states and manifest preservation. Additional regressions check volatile GPS and geometry on restart, old-phone revocation and a negative paired benchmark delta. Existing tests cover synthetic holds, vehicle loads, shared clock, snapshots and concurrent confirmation.

## Local action-to-visible measurements

One run of `python -m backend.rehearsal --all` timed from just before a browser action until the other page rendered the expected text. The driver saw the reassignment after dispatch closed the first replacement. A fixture supplies durations without drawing invented route geometry. The real FastAPI decision logic selected B, then C, then A.

| Observed action | Elapsed |
|---|---:|
| Enable geolocation to laptop fix | 969 ms |
| Driver issue to laptop replacement | 1,146 ms |
| Dispatcher closure to phone reassignment | 862 ms |
| Parking confirmation to laptop | 355 ms |
| Completed handoff to laptop | 1,153 ms |

The test checked horizontal fit and map container height at 360×800, 390×844, 412×915 and 430×932 on the driver view and 1366×768, 1440×900 and 1920×1080 on the dashboard. It followed the pairing link directly. No camera scan, GPS hardware, Google map pixels, genuine provider latency or public deployment was verified. These measurements describe one local run, without a production latency guarantee.

## Reproduce

Install backend/requirements.txt and run npm ci in frontend. Install Edge or specify an installed Playwright browser channel via BROWSER. Run the following in the project environment with ports 3377 and 8377 free.

```
python -m backend.sample
python -m pytest -q
python -m backend.rehearsal --all
```

The rehearsal builds a temporary copy using local node_modules, a disposable database and private random dispatcher key. It clears Google credentials for its child processes. Omit --all to run only the live and historical browser workflow. For a separate authorized field check use [Google setup](GOOGLE_MAPS_SETUP.md).

## Separate Google-backed check, 23 December 2026

The Windows -Field launcher rebuilt the local site on port 3378. The authenticated proxy returned configured true and an empty dispatch. Scanning the release static files confirmed the browser key was present and the server key absent.

A separate Edge check used this frontend and redirected API calls to a disposable local instance of the same FastAPI app with real Routes credentials. It used an emulated position, two test bays and one test stop in Visakhapatnam. Test observations do not describe real curb conditions. Both browser contexts loaded Google tiles and attached the Google traffic layer. The test observed nonempty drive and walk polylines on the admin map and the corresponding lines during the driver workflow. It checked horizontal fit and map height at the seven dimensions listed above.

The initial traffic-aware plan returned a feasible alternative. An occupied report changed the assigned bay on both screens. The test completed parking, handoff, return and shift end. Emulated GPS appeared on the laptop after 1.383 seconds. Start Route to admin display took 4.520 seconds and reporting to updated admin display took 2.610 seconds. These two times include external routing and exceeded two seconds. This run does not isolate polling delay or verify the accuracy of displayed traffic. Physical phone permissions, a camera QR scan and deployment remain to be tested.

## Mobile pairing and driver gateway

The updated backend passed 61 tests. Lint, TypeScript, the isolated Next production build, the four legacy browser suites and the expanded driver rehearsal passed. One Starlette TestClient deprecation warning remains. Run `node frontend/mobile-gateway-test.mjs` for the gateway allowlist checks and `python -m backend.rehearsal` for the end-to-end browser flow.

The rehearsal used two separate loopback origins. The driver browser opened the gateway root and followed its redirect. It entered a formatted six-digit code, reopened the session in another tab, signed out, decoded a second invitation from the rendered QR and paired through that URL. The browser test substituted a reserved HTTPS hostname for the QR and mapped the decoded origin back to the local gateway. It used emulated GPS and fixture routes. The shift ended after two parking changes and a delivery confirmation.

Backend tests cover leading zeros, five failed attempts, expiry, replacement, single-use exchange, HttpOnly sessions and logout. Local gateway checks blocked admin routes, documentation and simulation, stripped privileged headers and rejected an unpaired driver request. The gate serves only the live driver page, required static assets and four live driver API paths.

Cloudflare Quick Tunnel registered connections locally, but repeated temporary hostnames returned NXDOMAIN in public DNS. After the longer verification window, the final hostname resolved. Mobile Edge followed the public HTTPS redirect and rendered Connect to Dispatch in a secure context. The public gateway returned 404 for both admin API paths, simulation driver and docs, and 401 for the unauthenticated live driver. The dashboard waits for an actual successful HTTPS response before offering the remote URL. Physical phone QR scanning, Google Maps website authorization on this temporary origin and GPS hardware still need verification.
