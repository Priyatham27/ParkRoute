# ParkRoute 2.1 Deployment Readiness & Railway SQLite Operations (`docs/V21_DEPLOYMENT_READINESS.md`)

## 1. Environment Variables Contract (Preserved)
All existing Vercel and Railway environment variables remain unchanged:
- **Frontend (Vercel, `frontend/` root)**:
  - `BACKEND_URL` (server-side proxy target, e.g., `https://parkroute-production.up.railway.app`)
  - `NEXT_PUBLIC_API_URL` (`/api/` default so browser stays same-origin and cookies/auth proxies work seamlessly)
  - `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY` (browser Maps JavaScript API key)
  - `NEXT_PUBLIC_GOOGLE_MAP_ID` (optional vector map style/AdvancedMarker ID)
- **Backend (Railway)**:
  - `GOOGLE_ROUTES_API_KEY` (server-only Google Routes v2 key; never exposed to browser)
  - `PARKROUTE_PUBLIC_DEMO` (`"true"` or `"false"`)
  - `PARKROUTE_ADMIN_KEY` (required bearer/password credential when `PARKROUTE_PUBLIC_DEMO != "true"`)
  - `PARKROUTE_DATABASE` (SQLAlchemy connection URL)

## 2. Railway Persistent SQLite Storage Configuration
When using SQLite on Railway, container filesystems are **ephemeral** across redeployments and restarts unless a Railway Volume is attached.

### Required Railway Settings
1. **Mount a Railway Volume**:
   - Service -> Volumes -> Add Volume -> Mount Path: `/data`
2. **Set `PARKROUTE_DATABASE`**:
   ```env
   PARKROUTE_DATABASE=sqlite:////data/parkroute.db
   ```
   *(Use four slashes after `sqlite:` for an absolute Unix path `/data/parkroute.db`.)*
3. **Single-Worker / Single-Replica Constraint (MANDATORY)**:
   - Configure the Railway start command as strictly **one** worker:
     ```bash
     uvicorn backend.main:app --host 0.0.0.0 --port $PORT
     ```
   - Set Railway service replicas to **1**. Multiple workers or horizontal replicas would split in-memory state (`volatile_locations`, `volatile_polylines`, `pending_previews`, `replan_publish_lock`) and hit SQLite write-lock contention.
4. **Backup & Recovery**:
   - Schedule periodic volume snapshots or `sqlite3 /data/parkroute.db ".backup /data/parkroute-backup.db"` before schema upgrades.
   - To roll back v2 tables while preserving legacy `live_dispatch`, `dispatch_snapshots`, and `history`, invoke `rollback_v2_tables(engine)`.
5. **Startup Restart Behavior**:
   - On backend restart, `_startup_recovery()` preserves all `COMPLETED` / `FAILED` deliveries, `EarningsEntry` ledger credits, `FleetDispatch` rate snapshots, and physically `Occupied` parking reservations.
   - Unparked `ROUTE_ASSIGNED` / `DRIVING` / `ARRIVED` shifts are automatically flagged `BLOCKED` and their future `Reserved` / `Approaching` reservations released so vehicles never proceed on stale volatile routes until GPS/manual coordinates are refreshed and routes are revalidated.
   - Volatile Google route polylines and GPS fixes are not stored in SQLite; after restart, route geometry is marked unavailable until `replan()` revalidates live routes.
6. **Data-Loss Risk Without `/data` Volume**:
   - Without a mounted volume (default local filename `parkroute.db` in ephemeral app directory), every Railway redeploy or container replacement resets dispatch state, pairing invitations, driver shifts, and `earnings_entries`.

## 3. Public Demo Safeguards vs Private Production Mode
- **`PARKROUTE_PUBLIC_DEMO=true`**:
  - Opens the Admin/Dispatcher dashboard without a password prompt and displays a persistent warning badge.
  - Continues enforcing strict per-driver phone authentication (`PairingInvitation` + `DriverSession` token/cookie) and never exposes `GOOGLE_ROUTES_API_KEY` or `PARKROUTE_ADMIN_KEY`.
  - Applies bounded optimization concurrency (`max 2` concurrent solver runs, `429 Retry-After` when saturated) and 3-second identical-input preview deduplication to protect server CPU and external routing quota.
- **`PARKROUTE_PUBLIC_DEMO=false`**:
  - Enforces dispatcher authorization across all `/api/admin/*` endpoints alongside per-driver session authentication.

## 4. Pending Manual Real-World Verifications
Automated tests validate correctness against `LocalEstimateProvider` and `httpx.MockTransport` fixtures without spending Google Cloud credits. Before opening external traffic after deploy, execute one manual smoke check with:
1. Live `GOOGLE_ROUTES_API_KEY` on a staged dispatch in Rushikonda, verifying real driving/walking polylines and non-empty `Provider-Validated` badges on `FleetMap`.
2. Physical multi-phone pairing via Cloudflare tunnel (`start-driver.ps1 -Mobile`) confirming iOS/Android Safari/Chrome geolocation prompts and `POST /api/driver/location`.
