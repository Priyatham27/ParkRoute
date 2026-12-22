# ParkRoute 2.1 Completion & Technical Review (`PARKROUTE_V21_REVIEW.md`)

## 1. Readiness Verdict
**Classification: `READY FOR CONTROLLED FIELD TESTING`**

All P0 correctness defects, P1 mathematical/concurrency/data-integrity/simulation findings, and P2 UI/dark-mode/5-phone E2E findings from the ParkRoute 2.0 independent technical review have been reproduced, fixed, regression-tested, and verified locally. Live Google Cloud Routes API billing validation and physical cellular multi-phone field testing remain manual steps before open external traffic (`READY FOR DEMONSTRATION` is intentionally withheld while automated routing verification relies on `LocalEstimateProvider` and `httpx.MockTransport` fixtures).

## 2. Summary of Independent Evidence Collected
| Verification Check | Observed Result | Scope & Conditions |
|---|---|---|
| `pytest -q` (full backend suite) | **94 passed**, 2 warnings (`127.04s`) | Covers v1, v2, Experiment A (`P0-01`), Experiment B (`P0-02`), and `test_fleet_v21.py` (`R01`–`R32`) using isolated SQLite DBs & local/mocked providers. |
| Frontend `npm run lint` & `npx tsc --noEmit` | **0 errors / 0 warnings** | Verified after final dark-mode CSS & TypeScript edits. |
| `python -m backend.rehearsal_v2 --public-demo` | **Passed** (`Multi-driver v2.1 E2E passed (5 simultaneous phones, 0 errors).`) | Next.js production webpack build + Uvicorn backend + 5 independent paired Chrome mobile contexts (`DR01`–`DR05`) under `PARKROUTE_PUBLIC_DEMO=true`. |
| `python -m backend.rehearsal_v2 --sim` | **Passed** (`Smoke complete []`, `28 layouts []`, `5 simultaneous phones, 0 errors`) | Authenticated private mode running `smoke.mjs`, `display-test.mjs` (Light/Dark/System + 5 widths), `mobile.mjs` (28 layouts), and `fleet-e2e.mjs`. |
| Deterministic Solver Benchmarks (`.tools/bench_v21.py`) | 0.20s (`1d/4s` Optimal) to 5.57s (`3d/15s` Feasible) & 4.67s (`5d/20s` Feasible) | Monotonic solver budget `<= 10.0s` enforced excluding provider time; `LocalEstimateProvider`. |
| Visual UI Screenshot Inspection | Light, Dark, Mobile Earnings, Sim Comparison inspected (`read_file`) | Caught & fixed `#ops` CSS dark-mode specificity bleed on `.fleet-driver-row` & sidebar transition in `workspace.css` / `fleet.css`. |

## 3. Critical Defects Resolved (P0 Verification Proof)
1. **P0-01 (Unvalidated Live Routes)**: Fixed refinement loop + `_assemble_result` + `confirm_optimization` / `replan` validation gates. Experiment A (`NoWalkProvider` with 5 candidate bays & 3 rounds) now returns `served_count=0`, `visits=[]`, `all_routes_validated=False`, `Validation budget exhausted` instead of `Optimal`.
2. **P0-02 (Duplicated Parking Intervals)**: `_build_canonical_protected_intervals()` deduplicates overlapping reservation/locked-visit pairs without conflating distinct vehicles, preserves overdue `Occupied` commitments, ignores expired future reservations/external occupancy, and pairs cleanly with `_assert_lane_capacity_commit()`.
3. **P0-03 (Stale Replanning Lost Updates)**: Separated operational `ops_revision` from GPS telemetry (`ops=False`), guarded replan publication with `replan_publish_lock`, `(dispatch.id, ops_revision)` checks, material origin drift checks (`>250m`), and post-commit `volatile_polylines` updates.
4. **P0-04 (Physical Parcel Custody & Handoff)**: Distinguished `ASSIGNED_UNSTARTED` / `HANDOFF_PENDING` from `IN_PROGRESS` (`INTERRUPTED_CUSTODY`), enforced two-step proposal validation (`propose_handoff` + `confirm_handoff`) with onboard payload + route feasibility checks, and locked departed drivers' `ASSIGNED` parcel ownership during ordinary `replan()`.
5. **P0-05 (Unsuccessful Replan Route Preservation)**: Failed/unvalidated/unconfirmed-partial replans preserve existing valid routes and transition only closed/invalid bay shifts to `BLOCKED`.
6. **P0-06 (Parking Confirmation Safety)**: Validated opening hours, `restricted_vehicle`, reservation expiry, active `busy_until > now`, and full intended `[now, now + occ]` interval non-overlap on early arrival.

## 4. Residual Risks & Operational Caveats
- **Manual Live API & Phone Check Needed**: Real Google Routes v2 traffic calls (`GOOGLE_ROUTES_API_KEY`) and physical mobile GPS over HTTPS/Cloudflare tunnel were not run automatically per zero-credit policy.
- **Process-Local Volatile State on Railway**: Must run with `PARKROUTE_DATABASE=sqlite:////data/parkroute.db`, Railway persistent `/data` volume, and strictly 1 Uvicorn worker/replica (see [V21_DEPLOYMENT_READINESS.md](file:///e:/ParkRoute/docs/V21_DEPLOYMENT_READINESS.md)).
- **Code Style Lints**: `ruff check` reports non-functional style suggestions (`SIM117`, `RUF059`, etc.) in existing and test code; `pytest`, `eslint`, and `tsc` are completely green.
