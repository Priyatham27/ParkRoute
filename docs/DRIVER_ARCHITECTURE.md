# Driver architecture

```mermaid
flowchart TD
 A[Next admin /] --> N[Next same-origin API rewrite]
 D[Mobile /driver] --> N
 N --> B[FastAPI role checks]
 B --> S[One locked dispatch]
 S --> E[Existing Python optimizer and lane calendar]
 E --> S
 S --> Q[(SQLite dispatch_snapshots)]
 S --> V[Authorized view and version]
 V --> A
 V --> D
```

backend/main.py owns a single worker and an RLock. Writes work on a copy. publish increments state_version, commits JSON to the singleton SQLite row and replaces the in-memory object. On restart restore reconstructs validated Config, Delivery, Bay and Van models and pauses automatic playback. A failed mutation never publishes the copy. The existing history table remains for experiments. The additive dispatch_snapshots table stores drivers, hashed pairing and session identifiers, expiries, shifts, assignments, event records, confirmations, issues, deduplication records, plans, reservations, release times and manifests together. Single-process serialization is essential.

Automatic simulation runs one lifecycle-owned clock every second. Browser ticks are ignored. Manual Step is still a separate admin action. The first successful pairing requires a paused scenario at time zero and activates manual mode until explicit scenario reset or reload. Automatic ticks and time-driven completion are blocked. The M4 rows are the operational plan, other comparison rows remain references. Manual times are planned schedule offsets. Driver-reported state determines occupancy, outcomes and positions.

The browser reads a filtered GET every 1.8 seconds and sends a separate presence heartbeat about every 15 seconds. The admin checks the version every 1.2 seconds and fetches updated snapshots. A disconnected session appears stale after about 40 seconds. Versions reject late responses. A route version changes on replan and the driver revision changes after commands. Reading a snapshot has no clock or completion effect.

## State transitions

OFF_SHIFT → SHIFT_STARTED → ROUTE_ASSIGNED → DRIVING → ARRIVED → PARKED → PACKAGES_READY → WALKING → AT_CUSTOMER. Explicit completion or failure advances to NEXT and WALKING if the tour has another delivery. Otherwise RETURN_REQUIRED → RETURNING → back at vehicle → ROUTE_ASSIGNED, BLOCKED or ALL_RESOLVED. End Shift archives a FINISHED shift. Failure remains a separate outcome requiring dispatcher review. Acknowledgement never marks it delivered.

Report parking at ROUTE_ASSIGNED or ARRIVED. backend/operations.py excludes the reported bay for the reporting vehicle only. replan calls backend/engine.py solve with frozen unrelated reservations, returned visits, physical occupancy, manifest, origin and release times. The optimizer evaluates open bay options and actual walking and lane constraints. Explicit requested_bay constraints remain hard. A preferred solver choice can change. The driver can request help or retry if no stop remains. A dispatcher can clear the exclusion after checking the bay. Confirm parking also checks live physical lane occupancy, even when nominal windows differ.

Weight and count limits are operational configuration. The load manifest is established before dispatch and carried through every replan. The existing candidate search restricts each walk and includes the return leg. An individually excessive item is flagged for assistance. No automatic transfers or equipment are assumed.

## Code map

backend/domain.py adds scenario 8. backend/engine.py maintains feasibility and calendar state. backend/main.py handles persistence publication, automatic time and existing API integration. backend/operations.py owns roles, snapshots, pairing, events and manual operations. frontend/src/app/driver contains the layout, catch-all page, workflow, types, map and styles. DriverPanel.tsx adds minimal admin controls. Existing frontend/src/types.ts, Map.tsx, DisplayTools.tsx and app/page.tsx integrate authenticated requests and actual results.
