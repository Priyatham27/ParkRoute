# ParkRoute 2.1 Regression Test Matrix (`docs/V21_REGRESSION_TESTS.md`)

Maps every P0, P1, and P2 verification requirement (`R01`–`R35`) to deterministic automated regression tests without calling live billable Google APIs.

| ID | Category | Test / Verification | Target Module & Function |
|---|---|---|---|
| R01 | P0-01 | Experiment A: All `WALK` directions return `None` across 5 candidate bays (> 3 rounds) -> `served_count == 0`, status != `Optimal` | `test_fleet_optimizer.py::test_p0_01_experiment_a_all_walk_directions_none_cannot_return_optimal` |
| R02 | P0-01 | All `DRIVE` directions return `None` -> `SOLVER_STATUS_NO_ROUTE`, `all_routes_validated=False` | `test_fleet_v21.py::test_p0_01_all_drive_none_and_walk_exceeds_distance_and_max_stay` |
| R03 | P0-01 | Validated walk distance > `max_walk_m` rejected / split cleanly | `test_fleet_optimizer.py::test_provider_failure_and_bounded_reoptimization` & `test_fleet_v21.py::test_p0_01_all_drive_none_and_walk_exceeds_distance_and_max_stay` |
| R04 | P0-01 | Validated walk duration causes parking occupancy `> max_minutes * 60` | `test_fleet_v21.py::test_p0_01_all_drive_none_and_walk_exceeds_distance_and_max_stay` |
| R05 | P0-01 | Driving duration increase pushes arrival into fixed reservation -> bay re-selected | `test_fleet_v21.py::test_p0_01_drive_delta_invalidates_reservation_and_stale_identity` |
| R06 | P0-01 | Route identity keying (`_drive_route_key` / `_walk_route_key`) prevents stale `(drv_id, visit_order)` reuse | `test_fleet_optimizer.py` & `test_fleet_v21.py::test_p0_01_drive_delta_invalidates_reservation_and_stale_identity` |
| R07 | P0-01 | One driver valid while second driver has `WALK=None` -> only validated route kept | `test_fleet_v21.py::test_p0_01_partial_one_driver_valid_one_none_and_final_round_failure` |
| R08 | P0-01 | Provider `RoutingError` on final refinement round returns `PROVIDER_UNAVAILABLE` | `test_fleet_v21.py::test_p0_01_partial_one_driver_valid_one_none_and_final_round_failure` |
| R09 | P0-01 | `confirm_optimization` rejects `all_routes_validated=False` / unvalidated visit (`422`) | `test_fleet_v21.py::test_p0_01_confirm_rejects_unvalidated_preview` |
| R10 | P0-02 | Experiment B: Reservation in both `existing_reservations` and `locked_visits` produces identical feasibility | `test_fleet_optimizer.py::test_p0_02_experiment_b_duplicated_reservation_and_locked_visit_equivalent` |
| R11 | P0-02 | Distinct vehicles at identical timestamps `[T+10, T+600]` still conflict on capacity-1 bay | `test_fleet_v21.py::test_p0_02_distinct_vehicles_conflict_and_capacity_two_and_overdue` |
| R12 | P0-02 | Capacity-2 bay hosts two non-conflicting vehicles (`Occupied` + new assignment) | `test_fleet_v21.py::test_p0_02_distinct_vehicles_conflict_and_capacity_two_and_overdue` |
| R13 | P0-02 | Overdue physically `Occupied` blocks lane (`reserved_end < now`), expired `Reserved` ignored | `test_fleet_v21.py::test_p0_02_distinct_vehicles_conflict_and_capacity_two_and_overdue` |
| R14 | P0-02 | Shared parking no-overlap & adjacent non-overlapping slots + locked parked visit protection | `test_fleet_optimizer.py::test_shared_parking_capacity_prevents_overlap` |
| R15 | P0-03 | Synchronization barrier pauses `replan()`; delivery completion mid-replan triggers `409` & preserves credit | `test_fleet_v21.py::test_p0_03_completion_and_gps_during_replan_and_rollback` |
| R16 | P0-03 | Routine GPS update (`ops=False`) during `replan()` does not abort replanning | `test_fleet_v21.py::test_p0_03_completion_and_gps_during_replan_and_rollback` |
| R17 | P0-03 | Concurrent action / `ops_revision` checks & post-commit volatile polyline updates | `test_fleet_service.py` / `test_fleet_v21.py::test_p0_03_completion_and_gps_during_replan_and_rollback` |
| R18 | P0-04 | Dropout distinguishes `ASSIGNED -> HANDOFF_PENDING` vs `IN_PROGRESS -> INTERRUPTED_CUSTODY` | `test_fleet_v21.py::test_p0_04_and_05_and_06_custody_replan_safety_and_park_checks` |
| R19 | P0-04 | Two-step handoff (`propose_handoff` + `confirm_handoff`) rejects impossible recipient (`422`) and keeps `HANDOFF_PENDING` | `test_fleet_v21.py::test_p0_04_and_05_and_06_custody_replan_safety_and_park_checks` & `test_fleet.py::test_dropout_requires_handoff_confirmation_and_preserves_earned` |
| R20 | P0-04 | Completed earnings survive driver dropout & parcel transfer | `test_fleet.py::test_dropout_requires_handoff_confirmation_and_preserves_earned` |
| R21 | P0-05 | Provider/solver failure on `replan()` preserves valid existing driver routes | `test_fleet_v21.py::test_p0_04_and_05_and_06_custody_replan_safety_and_park_checks` |
| R22 | P0-06 | `park` rejects restricted vehicle & conflicting future reservation; expired `busy_until <= now` does not block | `test_fleet_v21.py::test_p0_04_and_05_and_06_custody_replan_safety_and_park_checks` |
| R23 | P1-01 | Monotonic budget, `compare_strategies` shared cache (`matrix_elements=0` on Balanced), telemetry timings | `test_fleet_v21.py::test_p1_01_shared_cache_telemetry_and_budget` & `.tools/bench_v21.py` |
| R24 | P1-02 | Jain's fairness index (`1.0`, `0.3333`, `None`) and post-validation `1.10x` / `1.25x` caps | `test_fleet_v21.py::test_p1_02_jains_and_exhaustive_brute_force_verifier` |
| R25 | P1-02 | Independent exhaustive brute-force oracle matches CP-SAT Efficiency & Fairness solutions | `test_fleet_v21.py::test_p1_02_jains_and_exhaustive_brute_force_verifier` |
| R26 | P1-03 | Scenario 7 12-min delay M4 wait <= M3 wait; CP-SAT sim label honest; 0 live `EarningsEntry` leaked | `test_fleet_v21.py::test_p1_03_m4_scenario7_and_sim_isolation` |
| R27 | P1-04 | SQLAlchemy error injection before `EarningsEntry` rolls back `COMPLETED`; `8/5/1/2 @ ₹40` formula check | `test_fleet_v21.py::test_p1_04_earnings_atomicity_rollback_and_exact_8_5_1_2` |
| R28 | P1-05 | Concurrent requests + retry idempotency cannot double-credit stops | `test_fleet.py::test_duplicate_concurrent_completion_cannot_double_credit` |
| R29 | P1-05 | Deterministic 5-driver allocation guarantees 5 non-colliding active pairing codes & isolated sessions | `test_fleet_v21.py::test_p1_05_five_driver_unique_codes_and_isolation` |
| R30 | P1-06 | Corrupt legacy `live_dispatch` raises `RuntimeError` & leaves `SchemaMigration` unapplied; restart preserves `Occupied` | `test_fleet_v21.py::test_p1_06_observable_migration_failure_and_startup_recovery` |
| R31 | P1-07 | Mocked `GoogleRoutingProvider`: omitted `destinationIndex=0`, optional `staticDuration`, partial `ROUTE_NOT_FOUND`, empty `routes` | `test_fleet_v21.py::test_p1_07_google_routing_provider_omitted_default_fields_and_errors` & `test_provider.py` |
| R32 | P1-08 | `PARKROUTE_PUBLIC_DEMO=true` open admin + strict driver auth + 3s preview cooldown deduplication | `test_fleet_v21.py::test_p1_08_public_demo_dedup_and_driver_auth` |
| R33 | P2-01 | ESLint + TypeScript type check + `next build --webpack` clean | `frontend/` (`npm run lint`, `npx tsc --noEmit`, `backend/rehearsal_v2.py`) |
| R34 | P2-02 | Full Playwright 5-phone browser E2E (`fleet-e2e.mjs`), 5 live paired mobile contexts, earnings sync, M1–M4 + Sim Comparison | `backend/rehearsal_v2.py` / `frontend/fleet-e2e.mjs` |
| R35 | P2-01 | Light / Dark / System themes + responsive Desktop (1366/1440/1920) & Mobile (360/390/412/430) overflow checks & Git-ignored screenshots | `frontend/fleet-e2e.mjs` -> `.tools/review-shots/` |
