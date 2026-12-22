# Local demo API

Use the Next same-origin /api rewrite. Original admin APIs now require Authorization with a Bearer dispatcher key, including reads. /health is public. Driver commands accept a scoped session Bearer only. Never send the dispatcher key to a phone.

Method and path | Input and behavior
---|---
POST /api/admin/driver-pairing | vehicle and dispatch from the active admin snapshot. Returns token. Reissuing invalidates earlier unused tickets for this vehicle.
POST /api/driver/pair | token in JSON. Exchanges once for a 12-hour session. The frontend removes the fragment and keeps the session in sessionStorage.
GET /api/driver/me?since=N | Returns null if unchanged. Otherwise only this driver's profile, assignments, route parts, progress, alerts, history and shared synthetic coordinate grid. Omit since for a full authorized snapshot.
POST /api/driver/presence | Empty JSON. Records a throttled authenticated heartbeat.
POST /api/driver/action | Validated command below. Returns the current driver projection, or null on logout.
GET /api/admin/version | Monotonic integer for polling.
GET /api/simulation/state | Admin dashboard plus manual flag, dispatch ID, state_version, operations.drivers and operations.events.
POST /api/admin/driver-issues/{id}/resolve | Dispatcher note and optional clear boolean. A cleared parking restriction triggers reassignment.

Commands include action, route_version, revision and request_id (8–80 characters). Optional target is an assigned bay, delivery or event ID as appropriate. reason is a supported choice, note is at most 240 characters. Vehicle identity comes from the session. The server timestamps every event. Retry the identical body with the same ID to retrieve current state. Conflicting reuse, stale revisions and invalid transitions return 409. Missing or expired access returns 401. Invalid schemas return 422.

Action | Target or behavior
---|---
start, route | Begin shift and load plan
navigate, arrive, park | Current bay ID
report | Current bay ID, parking reason, optional note
retry | Recalculate a blocked route
packages, walk, customer | Review packages, depart, confirm arrival
complete, fail | Current delivery ID. Failure requires a reason.
next, return, back, end | Advance after an outcome, return and finish
help | Assigned delivery or empty, support reason and optional note
read | Own notification ID
logout | Revoke current session

Use backend/operations.py for the enumerated reasons. No arbitrary vehicle identity or schedule data is accepted in driver commands. Explicit scenario reset replaces active dispatch, invalidates old tickets/sessions and retains previous finished-shift summaries for the same synthetic vehicle identity.
