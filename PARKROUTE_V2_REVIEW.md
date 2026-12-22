# ParkRoute 2.0 Independent Technical Review Package (`PARKROUTE_V2_REVIEW.md`)

## 1. Purpose & Scope
This package summarizes the implemented ParkRoute 2.0 architecture, correctness invariants, concurrency/transaction guarantees, optimization formulation, test evidence, and remaining risks for independent technical review.

## 2. Correctness & Mathematical Validity (`backend/fleet_optimizer.py`)
- **Staged Candidate Generation**:
  - Screens bays for `permitted=True`, `status="AVAILABLE_REPORTED"`, and `now < observed_at + 60 * ttl_minutes`.
  - Uses local Haversine estimates (`1.18x` walk, `1.35x` drive) for pruning before external routing calls.
  - Generates closed walking loops `bay -> d_1 -> ... -> d_k -> bay` (`1 <= k <= 4`) with exact `k!` TSP ordering, enforcing per-walk `carry_kg`, `max_packages`, `max_walk_m`, and `occupancy <= max_minutes * 60`.
  - Enforces `payload_kg` across the sum of all visits assigned to a vehicle (not conflated with per-walk `carry_kg`).
- **OR-Tools CP-SAT Multi-Stage Lexicographic Solver**:
  - **Stage 1**: Maximize served deliveries → priority sum → minimize lateness sum (warm-started with greedy packing).
  - **Stage 2 (`EFFICIENCY`)**: Lock Stage 1 outcomes; minimize `Total Operational Cost = Drive + Search + Wait + Walk + Service + Expected Disruption Penalty`, tie-breaking by `fleet_completion_time`.
  - **Stage 3 (`BALANCED` / `FAIRNESS`)**: Constrain `Total Operational Cost <= floor(1.10 * E_ref)` (`BALANCED`) or `floor(1.25 * E_ref)` (`FAIRNESS`); minimize projected earnings gap `max_v(deliveries_v) - min_v(deliveries_v)` across **all** eligible drivers (including 0-stop drivers); tie-break by operational cost then fleet completion time.
  - **Shared Parking**: `AddNoOverlap` over optional lane intervals (`0..capacity-1`) combined with fixed intervals for `Occupied`/`Reserved` reservations and external `busy_lanes`.
- **Provider Validation**: Validates selected `DRIVE` and `WALK` routes via `GoogleRoutingProvider.directions()` with up to 3 bounded reoptimization rounds if real pedestrian distance exceeds `max_walk_m` or drive duration invalidates bay windows.
- **Limitation**: Within a <=10s solver budget on 15–20 stop multi-driver instances, CP-SAT frequently returns `Feasible` (best incumbent within budget) rather than proving global `Optimal` across all stages; this status is honestly exposed in API responses and UI.

## 3. Data Integrity, Concurrency & Earnings Accuracy (`backend/fleet_db.py`, `backend/fleet_service.py`)
- **Non-Blocking External Routing**: `FleetService` snapshots fleet state under `self.lock`, **releases the lock** during `GoogleRoutingProvider` + CP-SAT execution, and re-acquires `self.lock` + DB transaction to verify `dispatch.state_version` before confirming previews (`409 Conflict` if stale).
- **Atomic Earnings Ledger**:
  - Delivery completion (`DeliveryOrder.status = "COMPLETED"`) and `EarningsEntry` creation execute inside the **same** SQLAlchemy transaction (`with session.begin():`).
  - `UniqueConstraint("dispatch_id", "delivery_id", name="uq_earning_dispatch_delivery")` + `driver_requests` idempotency table (`uq_driver_req_idem`) + `(route_version, revision)` optimistic concurrency prevent duplicate credits across concurrent threads, double clicks, retries, and process restarts.
  - `earning_rate_paise` is snapshotted onto `FleetDispatch` upon confirmation; updating settings afterward affects future dispatches only.
  - Reassignment after driver dropout preserves completed/failed stops and never transfers earned `EarningsEntry` records.
- **Volatile Geography Compliance**: Raw driver GPS/manual coordinates and Google encoded polylines are stored solely in memory (`volatile_locations`, `volatile_polylines`) and omitted from SQLite persistence.

## 4. Multi-Driver Isolation & Security
- Each driver pairs via an independent `PairingInvitation` (SHA-256 hashed QR token + 6-digit code, 5-min expiry, 5-attempt numeric lockout) and receives an independent `DriverSession` (`parkroute_phone` HttpOnly SameSite Strict cookie or Bearer token).
- Driver endpoints derive identity exclusively from the authenticated session token; client-supplied driver IDs are never trusted.
- Pairing, refreshing, logging out, or ending shift for one driver does not affect any other driver's session or route.
- `PARKROUTE_PUBLIC_DEMO=true` bypasses dispatcher auth (`operations.py`) while keeping `/api/driver/*` authentication strictly enforced.

## 5. Migration & Deployment Compatibility
- `init_fleet_db()` migrates legacy `live_dispatch(id=1)` data safely into v2 tables without inventing retrospective earnings; `rollback_v2_tables()` cleanly drops v2 tables without touching `live_dispatch`, `dispatch_snapshots`, or `history`.
- Existing `next.config.mjs` `/api/:path*` rewrite and `BACKEND_URL` / `NEXT_PUBLIC_*` env contracts are preserved.
- Single-worker Railway deployment (`uvicorn backend.main:app --host 0.0.0.0 --port $PORT`) with persistent volume is required if SQLite state must survive container restarts.

## 6. Remaining Risks & Technical Debt
1. **Live Google API Credits & Physical Mobile Tunnel**: End-to-end tests used `LocalEstimateProvider` and `MockTransport` rather than live Google Cloud billing or physical Cloudflare tunnels (`start-driver.ps1 -Mobile`).
2. **Single-Worker Process Memory**: Volatile GPS/polylines and `pending_previews` live in process memory; horizontal scaling to multiple backend workers would require Redis-backed state and PostgreSQL.
3. **Simulation vs Live Isolation**: Verified in `test_simulation_allocation_comparison_isolated` (Simulation never writes to `earnings_entries`), though both modules share the same FastAPI process.
4. **Ruff Lint Cleanup**: Legacy modules (`main.py`, `engine.py`, `amazon.py`) still carry pre-existing Ruff formatting/style lints; new modules have minor Ruff style suggestions (`SIM117`, `RUF007`) with zero functional issues.
