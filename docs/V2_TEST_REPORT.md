# ParkRoute 2.0 Verification & Test Report (`docs/V2_TEST_REPORT.md`)

## 1. Environment & Isolation
- **OS**: Windows (Python 3.14.3 `.venv`, Node 24.13.0, OR-Tools `9.15.6755`, SQLAlchemy `2.1.10`, FastAPI `0.168.4`, Next.js `16.5.3`).
- **Isolation**: All backend tests ran against disposable temporary SQLite databases via `backend/conftest.py` and `tmp_path` fixtures. Browser tests ran against an isolated FastAPI + Next.js production build (`backend/rehearsal_v2.py`) using `LocalEstimateProvider` and disposable `fixture_v2.db`. Zero Google API credits were consumed.

## 2. Executed Commands & Observed Results

| Check | Command | Observed Result |
|---|---|---|
| **Baseline Backend** | `E:\ParkRoute\.venv\Scripts\python.exe -m pytest -q` | **63 passed**, 2 warnings in `11.11s` |
| **Baseline Frontend** | `cd frontend && npm run lint && npx tsc --noEmit && npm run build` | Passed (0 errors) |
| **Final Backend Suite** | `E:\ParkRoute\.venv\Scripts\python.exe -m pytest -q` | **77 passed**, 2 warnings in `98.47s` (63 existing + 14 new v2 tests) |
| **5-Driver 20-Stop Solver** | `E:\ParkRoute\.venv\Scripts\python.exe -m pytest backend/test_fleet_optimizer.py -k "twenty_stops" -v` | **1 passed** in `8.75s` (20/20 stops served across 5 drivers) |
| **Strategy Comparison Benchmark** | `compare_strategies` on Rushikonda demo (3 drivers, 15 stops, 5 bays, `LocalEstimateProvider`) | Wall time `9.6 s`; `EFFICIENCY`: `4050s` (+0.0%, gap 12, J=0.4902); `BALANCED`: `4454s` (+9.98%, gap 3, J=0.9259); `FAIRNESS`: `5039s` (+24.42%, gap 6, J=0.8065) |
| **Simulation Smoke, Theme & Mobile** | `E:\ParkRoute\.venv\Scripts\python.exe -m backend.rehearsal_v2 --sim` (prior to `fleet-e2e.mjs` text fix) | `smoke.mjs`: `Smoke complete []`; `display-test.mjs`: passed 5 widths, themes & QR PNG decode; `mobile.mjs`: `28 layouts []` |
| **5-Phone Multi-Driver E2E** | `E:\ParkRoute\.venv\Scripts\python.exe -m backend.rehearsal_v2` | **Passed**: `Multi-driver E2E passed (5 simultaneous phones, 0 errors)` (`57s` incl. build) |

## 3. Defects Discovered & Corrected During Verification
1. **OR-Tools `OnlyEnforceIf` list semantics**: `model.Add(sb == b_i).OnlyEnforceIf(bay_group_vars[b_i])` required ALL booleans in the list to be true, leaving `slot_bay` unconstrained when `len >= 2`. Replaced with explicit `is_b` sum-channeling boolean (`is_b == sum(bay_group_vars[b_i])`), restoring accurate inter-bay driving costs.
2. **OR-Tools `NewFixedIntervalVar` method name**: Renamed to `NewFixedSizeIntervalVar` for pre-existing occupied/locked reservations.
3. **Strategy budget divergence across independent Stage 2 runs**: Running Stage 2 separately under shorter time budgets caused `BALANCED`/`FAIRNESS` to compute different `E_ref` baselines. Fixed by sharing the `EFFICIENCY` reference cost and warm-start snapshot across strategies.
4. **Stage 1 timeout on 5 drivers × 20 stops**: Added greedy feasible warm-start hints, tightened `S` (`<= 5` for multi-driver), capped multi-stop candidates at 18/bay, and allocated up to 45% of solver budget to Stage 1.
5. **SQLAlchemy `try_me` & `try_pair` transaction boundaries**: Fixed implicit autobegin before `session.begin()` in `try_me`, committed `attempts += 1` before raising `HTTPException` in `try_pair` so 5-attempt numeric lockout persists, and added `session.flush()` after deleting draft orders in `load_demo_fleet`.
6. **ESLint `react-hooks/purity` in `FleetDashboard.tsx`**: Replaced `Date.now()` in render with formatted `formatISTTime(pairModal.expires)` IST timestamp.

## 4. Unverified / Out-of-Scope Areas
- **Physical mobile device over Cloudflare Quick Tunnel (`-Mobile`)**: Not executed inside this offline sandbox.
- **Live Google Routes API & Maps JS rendering with real API key**: Not executed during automated tests to avoid consuming API credits; verified with `LocalEstimateProvider` and `GoogleRoutingProvider` `MockTransport`.
- **Legacy `frontend/live-test.mjs`**: Written for the pre-v2 single-driver `Workspace.tsx` DOM labels (`"No dispatch yet"`, `"Create dispatch"`), which were upgraded to the ParkRoute 2.0 `FleetDashboard`; replaced for v2 UI verification by `frontend/fleet-e2e.mjs` while legacy `/api/admin/live*` backend endpoints remain tested by `backend/test_live.py`.
- **Ruff style warnings**: Pre-existing Ruff style lints remain across legacy files; `frontend` ESLint and TypeScript strict checks pass with 0 errors.
