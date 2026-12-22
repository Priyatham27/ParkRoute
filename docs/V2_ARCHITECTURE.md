# ParkRoute 2.0 Architecture (`docs/V2_ARCHITECTURE.md`)

## 1. System Overview
ParkRoute 2.0 upgrades the single-dispatch prototype into a multi-driver parking-aware fleet coordination platform while preserving the **Simulation** (M1–M4 synthetic grid) and **Historical Research** (Amazon Last Mile Routing Research Challenge 2021) workspaces.

| Workspace | Backend Modules | Persistence | Routing / Geography |
|---|---|---|---|
| **Live Operations (v2)** | `backend/fleet_service.py`, `backend/fleet_optimizer.py`, `backend/fleet_db.py` | SQLite (PostgreSQL-compatible SQLAlchemy ORM) | Google Routes API (`backend/routing_provider.py`), volatile GPS/polylines in memory |
| **Simulation** | `backend/main.py`, `backend/engine.py`, `backend/fleet_sim.py`, `backend/operations.py` | `dispatch_snapshots` & `history` tables | 315-node synthetic Dwaraka Nagar graph (`backend/domain.py`) |
| **Historical Research** | `backend/research.py`, `backend/amazon.py` | Read-only sample JSONs (`backend/sample_data/`) | Local route-grouped evaluation (no live dispatch inputs) |

## 2. Database Design (`backend/fleet_db.py`)
All v2 fleet entities use SQLAlchemy 2.x declarative models compatible with SQLite and PostgreSQL:

- **`fleet_settings`**: Singleton configuration (`earning_rate_paise` default `4000`, `depot_name`, `depot_lat`, `depot_lng`, `default_strategy`, `max_stops_per_dispatch=20`).
- **`fleet_vehicles`** & **`fleet_drivers`**: Registered vehicles (`id`, `vehicle_type`, `payload_kg`) and drivers (`id`, `name`, `vehicle_id` FK unique, `carry_kg`, `max_packages`, `max_walk_m`, `available`, `color`).
- **`fleet_dispatches`**: Dispatch lifecycle (`DRAFT`, `CONFIRMED`, `ACTIVE`, `COMPLETED`, `CANCELLED`), strategy, depot snapshot, and **rate snapshot** (`earning_rate_paise`).
- **`driver_shifts`**: Per-driver operational state within a dispatch (`phase`, `route_version`, `revision`, `parked_bay_id`, `previous_bay_id`, `current_visit_id`, `excluded_bays_json`, `dropped_out`, `handoff_confirmed`, `original_assigned_count`).
- **`delivery_orders`**: Centrally entered stops (`delivery_id`, `label`, coordinates, `package_count`, `weight_kg`, `service_seconds`, `priority`, `deadline_epoch`, `status`, `assigned_driver_id`, `original_driver_id`, `assigned_bay_id`, `visit_id`, `estimated_arrival`, `unassigned_reason`).
- **`parking_bays`** & **`parking_observations`**: Candidate bay definitions and observation audit log (`status`, `ttl_minutes`, `busy_lanes`, `busy_until`, `is_fictional_demo`).
- **`parking_visits`** & **`parking_reservations`**: Sequenced visits and shared fleet parking calendar (`Proposed`, `Reserved`, `Approaching`, `Occupied`, `Completed`, `Released`, `Cancelled`, `Expired`, `Blocked`, `revision`, `overrun_flagged`).
- **`driver_sessions`**, **`pairing_invitations`**, **`driver_requests`**: Independent per-driver authentication (`token_hash` / `code_hash` SHA-256 digests, 5-minute invitation expiry, 5-attempt numeric lockout, 12-hour session expiry) and persisted command idempotency `(dispatch_id, driver_id, request_id)`.
- **`earnings_entries`**: Append-only demonstration ledger with `UniqueConstraint("dispatch_id", "delivery_id", name="uq_earning_dispatch_delivery")`. Delivery completion and earnings crediting execute in the same atomic DB transaction.
- **`activity_events`**, **`optimization_summaries`**, **`schema_migrations`**: Operational audit trail, solver summaries, and versioned migration records.

### Volatile Geography Policy
Raw driver GPS/manual fixes (`volatile_locations`) and Google encoded polylines (`volatile_polylines`) are kept exclusively in memory and are **never** written to SQLite. On server restart, `_startup_recovery()` preserves completed deliveries, earnings, and parked state, while marking unparked in-transit shifts `BLOCKED` and releasing unparked reservations until drivers share fresh positions.

## 3. Data Flows & Concurrency
1. **Locking Strategy**: `FleetService` uses a short re-entrant lock around quick SQLite snapshot reads/writes and **releases the lock before calling `GoogleRoutingProvider` or OR-Tools CP-SAT**. Preview confirmations validate `dispatch.state_version` before committing, rejecting stale confirmations with `409 Conflict`.
2. **Polling Synchronization**:
   - Admin dashboard polls `GET /api/admin/fleet?since=<state_version>` every ~1.2 s.
   - Each mobile driver polls `GET /api/driver/live/me?since=<state_version>` every ~1.2 s using an independent `parkroute_phone` HttpOnly cookie (or Bearer token).
   - Unchanged snapshots return only `{"state_version": since}`.
3. **Multi-Driver Session Bridge (`backend/live_dispatch.py`)**:
   `/api/driver/live/*` and `/api/driver/location` remain backward-compatible with single-driver `live_dispatch.py` while delegating fleet pairing tokens and fleet driver sessions to `FleetService` via `app.state.fleet_driver_bridge`.

## 4. State Transitions
### Dispatch Lifecycle
`DRAFT` → (Optimize + Confirm) → `CONFIRMED` → (First driver `start`) → `ACTIVE` → (`complete_dispatch`) → `COMPLETED` (or `CANCELLED`).

### Driver Shift Lifecycle
`OFF_SHIFT` → `SHIFT_STARTED` → `ROUTE_ASSIGNED` → `DRIVING` → `ARRIVED` → `PARKED` → `PACKAGES_READY` → `WALKING` → `AT_CUSTOMER` → (`NEXT` → `WALKING`, or `RETURN_REQUIRED` → `RETURNING` → `back` → next `PLANNED` visit `ROUTE_ASSIGNED` or `ALL_RESOLVED`) → `FINISHED`.

### Driver Dropout & Parcel Handoff
Marking a driver unavailable (`PATCH /api/admin/fleet/drivers/{id}` with `available=false`) sets unstarted assigned deliveries to `HANDOFF_PENDING`, preserves completed/failed deliveries and earned credits, and requires explicit `POST /api/admin/fleet/drivers/{id}/handoff` confirmation before reassigning parcels to remaining vehicles.

## 5. Migration & Rollback Strategy
- `init_fleet_db()` checks `schema_migrations` for `v2_initial_from_live_dispatch`.
- If a legacy `live_dispatch(id=1)` row exists, it migrates bays, active vehicle/driver (`DR01`), stops, and recorded outcomes without fabricating retrospective `earnings_entries`.
- **Rollback**: Call `backend.fleet_db.rollback_v2_tables()` (drops only v2 ORM tables, leaving `live_dispatch`, `dispatch_snapshots`, and `history` intact).

## 6. Deployment Considerations
- **Vercel (Frontend)**: Root `frontend/`, `NEXT_PUBLIC_API_URL=/api/`, `BACKEND_URL=https://parkroute-production.up.railway.app`, browser key `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY`.
- **Railway (Backend)**: Single Uvicorn worker (`uvicorn backend.main:app --host 0.0.0.0 --port $PORT`) because volatile GPS/polylines and `state_version` coordination live in process memory alongside local SQLite. Mount a persistent Railway volume if SQLite operational records and earnings logs must survive container redeployments.
