# Architecture
One Next.js App Router client sends same-origin /api requests. Next.js forwards them to a local FastAPI process on 127.0.0.1:8000. Run a single worker. The seven views share a dashboard component and Zustand navigation. TanStack Query caches the server snapshot, and mutation responses replace it. The simulation uses a one-second browser interval to request authoritative backend steps. Pausing, background browser throttling or closing the tab affects playback. No wall clock catches up later.

## Data flow
1. backend/domain.py validates settings, constructs demand, builds two NetworkX graphs and caches shortest paths by mode and source.
2. backend/engine.py enumerates tours, searches visit orders and allocates physical lanes. Each run returns timestamps, paths, driver activities, completion times, exceptions and totals.
3. backend/main.py copies state under an RLock before a mutation. It publishes a new snapshot only after successful calculation. Prior and current runs support before/after inspection. In-memory state resets on restart.
4. frontend/src/Map.tsx resolves node indexes to latitude/longitude pairs. Leaflet draws both the schematic and default online OSM background with offline retry. frontend/src/Research.tsx presents Recharts summaries and polls benchmark jobs. Settings and run identifiers live in browser storage.
5. Background threads compute seeded batches separately. SQLAlchemy stores the finished job JSON in SQLite. Pandas builds the reproducible report. The importer streams historical route records separately.

## Dependencies and scope
The npm and Python locks capture the tested environment. The core works offline after installation. Online tiles require connectivity. The optimization path uses standard Python, NetworkX and NumPy. OR-Tools is installed but unused. There is no external optimizer, model endpoint, GPS service, message bus or multi-tenant boundary.

