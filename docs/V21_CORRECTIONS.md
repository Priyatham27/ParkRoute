# ParkRoute 2.1 Corrections Register (`docs/V21_CORRECTIONS.md`)

This document tracks every P0, P1, and P2 finding from the independent ParkRoute 2.0 technical review, its verified root cause, implemented correction, and verification link.

## 1. P0 — Release-Blocking Correctness Fixes

### P0-01: Invalid Live Routes Accepted as Optimal / Confirmed
- **Root Cause**: `optimize_fleet()` in `backend/fleet_optimizer.py` assigned `best_solution = sol` inside the refinement loop *before* validating `DRIVE` and `WALK` directions, keyed `validated_drives` / `validated_walks` only by `(driver_id, visit_order)`, and silently fell back to preliminary Haversine estimates in `_assemble_result()` when `directions()` returned `None`. Neither `confirm_optimization()` nor `replan()` rejected unvalidated visits.
- **Fix Implemented**:
  - Track `validated_best` strictly after 100% of a candidate solution's `DRIVE` + `WALK` legs pass provider validation *and* post-routing schedule, `max_walk_m`, bay `max_minutes`, opening/closing hours, TTL, lane overlap, and strategy cost-cap checks.
  - Key validation records by exact route identity (`_drive_route_key` with driver/origin/bay coordinates; `_walk_route_key` with bay/stops/ordered sequence coordinates), and feed `excluded_drive_edges` into `_solve_cp_sat()`.
  - Remove preliminary local estimate fallback from `_assemble_result()` and stamp `validated: True` on every assembled visit; return `all_routes_validated=False` and `served_count=0` (`Unresolved routing (no provider route exists)` or `Validation budget exhausted`) when no candidate validates.
  - Reject preview confirmation (`422`) or replan publication if `all_routes_validated` is `False` or any visit lacks `validated=True` or status is outside `Optimal` / `Feasible`.

### P0-02: Duplicated Parking Reservation Intervals Creating Self-Conflicts
- **Root Cause**: `_solve_cp_sat()` appended `existing_reservations` and `locked_visits` independently to `bay_lane_intervals[(b_idx, lane)]`. When the same physical reservation appeared in both lists, `AddNoOverlap` enforced overlap between two copies of the same interval, causing false `Infeasible`. Additionally, overdue physically `Occupied` reservations (`reserved_end <= base_epoch`) collapsed to `[0, 1]`.
- **Fix Implemented**:
  - Added `_build_canonical_protected_intervals()` in `backend/fleet_optimizer.py` to normalize status strings, deduplicate by `("RES", reservation_id)` and fallback `("PHYS", dispatch_id, driver_id, vehicle_id, bay_id, lane, round(start), round(end))` (preserving distinct drivers even when timestamps match), ignore expired future `Reserved`/`Approaching` intervals (`<= base_epoch`), keep external `busy_lanes` separate (ignored once `busy_until <= base_epoch`), and preserve overdue physically `Occupied` occupancy (`[0, max(900, ...)]`) until departure/resolution.
  - Shared `_assert_lane_capacity_commit()` in `backend/fleet_service.py` across both `confirm_optimization()` and `replan()` so DB commitments, solver intervals, and admin/driver calendars match.

### P0-03: Stale Replanning Results & Lost Updates
- **Root Cause**: `FleetService.replan()` captured `base_version = dispatch.state_version` before releasing `self.lock`, then opened the publish DB transaction without checking whether completed deliveries, dropouts, parking closures, or another concurrent `replan()` had modified state in the interim. It also mutated `self.volatile_polylines` inside `with session.begin():` prior to commit.
- **Fix Implemented**:
  - Added `FleetDispatch.ops_revision` in `backend/fleet_db.py` (with additive `ALTER TABLE` support via `_ensure_v21_columns()`), bumped on operational mutations (`_bump_state(..., ops=True)`), and omitted from routine GPS telemetry (`try_locate`, `try_stop_locate`, `ops=False`) so normal GPS pings do not abort replanning.
  - `replan()` snapshots `(dispatch.id, ops_revision, driver_origins)`, acquires `replan_publish_lock` + `self.lock` to verify dispatch identity, `ops_revision`, and material origin drift (`> 250 m` or newly stale GPS), rejecting stale publications with HTTP `409 Conflict` without touching completed deliveries or earnings.
  - Collect `pending_polys` and commit DB transactions *before* calling `self.volatile_polylines.update(pending_polys)`.

### P0-04: Physical Parcel Custody & Validated Handoff
- **Root Cause**: `_mark_driver_dropout()` converted `IN_PROGRESS` stops directly into `HANDOFF_PENDING`, `confirm_handoff()` only verified another available driver existed without checking recipient capacity or feasible replacement routing, and ordinary `replan()` could reassign loaded `ASSIGNED` stops between already-departed drivers.
- **Fix Implemented**:
  - Added explicit `DeliveryOrder.custody_state` (`UNASSIGNED`, `ASSIGNED_UNSTARTED`, `LOADED_IN_VEHICLE`, `IN_WALKING_CIRCUIT`, `AT_CUSTOMER`, `COMPLETED`, `FAILED`, `AWAITING_HANDOFF`, `HANDOFF_CONFIRMED`, `INTERRUPTED_CUSTODY`).
  - `_mark_driver_dropout()` transitions only unstarted `ASSIGNED` stops to `HANDOFF_PENDING`, keeps `IN_PROGRESS` walking stops flagged as `INTERRUPTED_CUSTODY` requiring `recover_in_progress=True`, and preserves `Occupied` parking + completed earnings.
  - Added `propose_handoff()` (`POST /api/admin/fleet/drivers/{driver_id}/handoff/propose`) and upgraded `confirm_handoff()` to validate recipient onboard payload (`locked_weight_kg`), vehicle restrictions, and feasible replacement routing before releasing parcel custody (`422` when no feasible recipient, `409` on unconfirmed partial transfer).
  - Confirm with the returned `proposal_id`, `confirm_proposal: true` and the same `recover_in_progress` value. Set `allow_partial: true` only after reviewing any stops left behind. Publication checks the dispatch revision and custody, then commits recipients, routes and reservations in one transaction. Expired or superseded proposals require a new review.
  - Allocation previews and proposed transfers expire after at most 120 seconds. Use the returned `expires_at` Unix timestamp. The server rejects expired confirmations and parking windows that have already ended.
  - Ordinary `replan()` locks `ASSIGNED` parcels to their current vehicle (`locked_driver_id`) once the driver's shift has started unless transferred via confirmed handoff.

### P0-05: Unsuccessful / Partial Replanning Destroying Valid Routes
- **Root Cause**: `replan()` aborted only on `SOLVER_STATUS_PROVIDER_UNAVAILABLE`, letting `INFEASIBLE`, `TIMEOUT`, validation exhaustion, and partial coverage reductions cancel active visits and mark assigned orders `UNASSIGNED`.
- **Fix Implemented**:
  - Unsuccessful/unvalidated replans preserve still-valid routes and log the failed attempt; only drivers whose current unparked bay is physically closed, restricted, stale, or externally full are transitioned to `BLOCKED` and their broken future reservations released.
  - Coverage reductions (`served_count < len(replan_orders)`) require explicit `allow_partial=True` (`409` otherwise), keeping existing valid assignments intact.

### P0-06: Driver Parking Confirmation & Reservation Safety
- **Root Cause**: `try_action` `park` checked `Occupied` + `busy_lanes < capacity` without checking `busy_until > now` expiry, opening/closing hours, `restricted_vehicle`, reservation expiry, or early-arrival overlap with downstream reservations.
- **Fix Implemented**:
  - Added `_bay_is_open_at()`, vehicle-restriction checks, reservation expiry checks across `navigate`/`arrive`/`park`, `busy_until > now` filtering for external occupancy, and full intended-interval `[now, now + occ_duration]` overlap checks on `park`.

## 2. P1 & P2 — Reliability, Validation & Quality Fixes
- **P1-01**: Shared single monotonic solver deadline across `optimize_fleet` stages and refinement rounds (`round_budget_s` reserving Round 1 capacity on `>= 3.5s` requests); instrumented `telemetry` (`candidate_gen_ms`, `solver_ms`, `provider_ms`, `total_ms`, `refinement_rounds`, `routing_requests`, `matrix_elements`) and shared `_RequestRoutingCache` across `compare_strategies`.
- **P1-02**: Verified post-validation `BALANCED <= 1.10 * E_ref` and `FAIRNESS <= 1.25 * E_ref` bounds; added independent exhaustive brute-force verifier + Jain's index unit tests (`[40,40,40] -> 1.0`, `[120,0,0] -> 0.3333`, `[0,0,0] -> None`).
- **P1-03**: Corrected `fleet_sim.py` and `SimulationAllocation.tsx` descriptions from `(M4 Shared Parking Policy)` to `CP-SAT Shared Parking Scheduler (Synthetic 315-Node Graph)` while preserving M1–M4 and Scenario 7 (12-minute delay).
- **P1-04**: Proved atomic DB rollback on `INSERT INTO earnings_entries` error injection and cross-checked `8/5/1/2 @ ₹40 -> ₹200 / ₹80 / ₹280 / ₹320`.
- **P1-05**: Prevented active 6-digit pairing code collisions across invitations; upgraded deterministic 5-driver dataset and E2E to test 5 paired phone contexts.
- **P1-06**: Made `_apply_migrations` raise explicit `RuntimeError` on corrupt/invalid `live_dispatch` data without marking `SchemaMigration` applied; added coordinate bounds validation and idempotent partial-row handling.
- **P1-07**: Fixed `GoogleRoutingProvider.driving()` omitted default `destinationIndex=0` and `directions()` optional `staticDuration` handling; surfaced `Provider-Validated` vs `Unvalidated Routes` status in `OptimizationPanel`.
- **P1-08**: Added bounded optimization concurrency (`<= 2` public demo, `<= 4` private) and short post-completion cooldown deduplication in `preview_optimization()`.
