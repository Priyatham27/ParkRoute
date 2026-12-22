# ParkRoute 2.1 Correction & Validation Progress (`PARKROUTE_V21_PROGRESS.md`)

## Baseline State
- **Original Git Commit**: `de11f2e46402ede92c00870d9a7806bbccc9ff36` (`main`, ParkRoute 2.0 working-tree preserved)
- **Baseline Before V2.1 Edits**:
  - `pytest -q`: **77 passed**, 2 warnings in `85.45s`
  - `frontend`: `npm run lint` (0 errors), `npx tsc --noEmit` (0 errors)

## Final Verification Results (After Final Edits)
- **Backend Unit & Regression Suite (`pytest -q`)**: **94 passed**, 2 warnings in `127.04s` (`test_api.py`, `test_core.py`, `test_driver.py`, `test_fleet.py`, `test_fleet_optimizer.py`, `test_fleet_v21.py`, `test_live.py`, `test_provider.py`, `test_research.py`, `test_shared.py`).
- **Frontend Lint & Type Check**: `npm run lint` (0 errors), `npx tsc --noEmit` (0 errors).
- **Production Next.js Build & 5-Phone Playwright E2E Rehearsal**:
  - `python -m backend.rehearsal_v2 --public-demo`: **Passed** (5 simultaneously paired mobile Chrome contexts, public-demo warning verified, zero console/page errors).
  - `python -m backend.rehearsal_v2 --sim`: **Passed** (`smoke.mjs`, `display-test.mjs` across 5 widths, `mobile.mjs` across 28 layouts, `fleet-e2e.mjs` 5 simultaneous paired phones, Light/Dark/System theme persistence, desktop 1366/1440/1920 & mobile 360/390/412/430 zero horizontal overflow, M1–M4 + CP-SAT Simulation Comparison).
- **Deterministic Benchmarks (`.tools/bench_v21.py`, `LocalEstimateProvider`)**:
  - `1d/4s`: Optimal (`4/4`), `solver_ms=200.6`, `total_ms=202.6`
  - `2d/8s`: Optimal (`8/8`), `solver_ms=3344.2`, `total_ms=3346.4`
  - `3d/15s`: Feasible (`15/15`), `solver_ms=5551.2`, `total_ms=5567.1`
  - `5d/20s`: Feasible (`20/20`), `solver_ms=4613.3`, `total_ms=4670.9`
  - `limited_cap1`: Optimal (`6/9`), `solver_ms=900.9`, `total_ms=902.4`
  - `closed_bay`: Optimal (`7/9`), `solver_ms=1584.6`, `total_ms=1587.6`

## Defect Lifecycle Ledger — Final Status

| ID | Priority | Title | Final Status | Summary of Fix & Proof |
|---|---|---|---|---|
| P0-01 | P0 | Invalid live routes accepted as Optimal/Feasible | VERIFIED | Separated `validated_best` from preliminary solver solutions, keyed by full route identity, eliminated fallback to preliminary Haversine estimates, enforced `all_routes_validated` check in `confirm_optimization` & `replan`. Reproduced & verified in `test_p0_01_experiment_a...` and `test_fleet_v21.py`. |
| P0-02 | P0 | Duplicated parking reservation intervals in CP-SAT | VERIFIED | Added `_build_canonical_protected_intervals()` normalizing statuses, deduplicating reservation/locked-visit pairs without collapsing distinct drivers, preserving overdue `Occupied` blocks, sharing `_assert_lane_capacity_commit()`. Reproduced & verified in `test_p0_02_experiment_b...` and `test_fleet_v21.py`. |
| P0-03 | P0 | Stale replanning results & lost updates | VERIFIED | Added `ops_revision` separated from GPS telemetry (`ops=False`), serialized `replan_publish_lock`, verified dispatch/ops_revision & material origin drift (`>250m`) on commit (`409` if stale), updated `volatile_polylines` post-commit only. Verified with threading barriers in `test_p0_03...`. |
| P0-04 | P0 | Physical parcel custody & validated handoff | VERIFIED | Added `DeliveryOrder.custody_state`, isolated `ASSIGNED -> HANDOFF_PENDING` from `IN_PROGRESS -> INTERRUPTED_CUSTODY` (requiring `recover_in_progress=True`), upgraded `propose_handoff` / `confirm_handoff` with capacity & routing feasibility validation, locked departed driver `ASSIGNED` ownership during ordinary `replan`. |
| P0-05 | P0 | Unsuccessful replanning destroys valid routes | VERIFIED | Protected existing valid routes on `INFEASIBLE` / `TIMEOUT` / `NO_ROUTE` / `VALIDATION_EXHAUSTED` / unconfirmed partial reductions; transitioned only closed/blocked bay shifts to `BLOCKED`. |
| P0-06 | P0 | Parking confirmation & reservation safety | VERIFIED | Enforced bay opening hours (`_bay_is_open_at`), `restricted_vehicle`, reservation expiry (`now <= reserved_end`), active `busy_until > now` external lanes, and full intended-interval `[now, now + occ]` overlap check on `park`. |
| P1-01 | P1 | Shared monotonic deadline & API telemetry | VERIFIED | Added monotonic solver budget splitting (`round_budget_s`), shared `_RequestRoutingCache` in `compare_strategies`, and stage telemetry (`candidate_gen_ms`, `solver_ms`, `provider_ms`, `routing_requests`, `matrix_elements`). |
| P1-02 | P1 | Mathematical bounds, Jain's index & brute-force oracle | VERIFIED | Added independent exhaustive brute-force verifier (`_brute_force_best`), verified Jain's `[40,40,40]->1.0`, `[120,0,0]->0.3333`, `[0,0,0]->None` & post-validation `1.10x`/`1.25x` caps. |
| P1-03 | P1 | Simulation research integrity & M4 labeling | VERIFIED | Relabeled `fleet_sim.py` & `SimulationAllocation.tsx` honestly as CP-SAT shared parking scheduler on the 315-node synthetic graph; verified Scenario 7 12-min delay M4 vs M3 and live ledger isolation. |
| P1-04 | P1 | Earnings atomicity rollback & exact formula | VERIFIED | Injected SQLAlchemy cursor failure before `EarningsEntry` insert -> verified atomic rollback; checked `8/5/1/2 @ ₹40 -> ₹200 / ₹80 / ₹280 / ₹320`. |
| P1-05 | P1 | Five-driver pairing uniqueness & E2E isolation | VERIFIED | Prevented active 6-digit pairing code collisions; verified 5 deterministic drivers + 5 Chrome mobile contexts connected simultaneously in `fleet-e2e.mjs`. |
| P1-06 | P1 | Observable migration errors, restart & Railway docs | VERIFIED | Raised explicit `RuntimeError` on corrupt `live_dispatch` without marking `SchemaMigration` applied; added Railway `/data` volume + single-worker docs in `docs/V21_DEPLOYMENT_READINESS.md`. |
| P1-07 | P1 | Google Routes edge cases & validated badges | VERIFIED | Handled omitted default `destinationIndex=0` & optional `staticDuration` cleanly in `GoogleRoutingProvider`; added `Provider-Validated` vs `Unvalidated Routes` UI status. |
| P1-08 | P1 | Public demo safeguards & concurrency deduplication | VERIFIED | Added bounded concurrency (`<= 2` public demo, `429 Retry-After`) and 3s post-completion deduplication in `preview_optimization()`. |
| P2-01 | P2 | Dark-mode contrast fix & visual verification | VERIFIED | Isolated `#ops` CSS rules in `workspace.css` from `.fleet-shell` & styled `.fleet-driver-row` contrast; inspected Light/Dark/Mobile/Sim screenshots in `.tools/review-shots/`. |
| P2-02 | P2 | Strengthened E2E rehearsal (`fleet-e2e.mjs`) | VERIFIED | Verified both `--public-demo` and `--sim` Playwright rehearsals with 5 simultaneous paired drivers and 0 console/page errors. |
| P2-03 | P2 | V2.1 review & regression documentation | VERIFIED | Created `PARKROUTE_V21_PROGRESS.md`, `PARKROUTE_V21_REVIEW.md`, `docs/V21_CORRECTIONS.md`, `docs/V21_REGRESSION_TESTS.md`, `docs/V21_OPTIMIZATION_VALIDATION.md`, `docs/V21_DEPLOYMENT_READINESS.md`. |

## Files Modified / Created in V2.1
- Modified: `backend/fleet_optimizer.py`, `backend/fleet_db.py`, `backend/fleet_schemas.py`, `backend/fleet_service.py`, `backend/fleet_sim.py`, `backend/routing_provider.py`, `backend/test_fleet.py`, `backend/test_fleet_optimizer.py`, `frontend/src/SimulationAllocation.tsx`, `frontend/src/fleet/types.ts`, `frontend/src/fleet/FleetPanels.tsx`, `frontend/src/fleet/fleet.css`, `frontend/src/workspace.css`, `frontend/fleet-e2e.mjs`.
- Created: `PARKROUTE_V21_PROGRESS.md`, `PARKROUTE_V21_REVIEW.md`, `backend/test_fleet_v21.py`, `docs/V21_CORRECTIONS.md`, `docs/V21_REGRESSION_TESTS.md`, `docs/V21_OPTIMIZATION_VALIDATION.md`, `docs/V21_DEPLOYMENT_READINESS.md`.
- Git-ignored scratch screenshots/bench artifacts: `.tools/review-shots/*.png`, `.tools/bench_v21.py`.

## Remaining External / Manual Dependencies
- Live Google Cloud billing smoke test with a real `GOOGLE_ROUTES_API_KEY` (automated tests used `LocalEstimateProvider` and `httpx.MockTransport`).
- Physical 5-phone Cloudflare tunnel field test (`start-driver.ps1 -Mobile`).
- Production Vercel / Railway deployment intentionally withheld pending user review.
