# ParkRoute architecture

The Next.js app serves three workspaces behind the dispatcher login. A production browser key selects Live Operations by default. Without it, choose Live Operations explicitly to check the degraded state.

| Workspace | Inputs | Computation | Display |
|---|---|---|---|
| Live Operations | One dispatcher manifest, reported bays, paired phone position | Google REST matrix and directions, lane scheduling, walking policy | Google Maps, activity and confirmation history |
| Historical Research | Local Amazon sample | Route-grouped evaluation on first request | Aggregate errors, route inspection and an optional estimate |
| Simulation | Grid nodes, seeds and scenarios | Original four strategies, NetworkX and simulated time | Leaflet with optional tiles or local schematic |

## Request path

The laptop uses the Next.js /api rewrite to reach one FastAPI worker. In mobile preview, a separate loopback gateway on 8382 serves only the phone page, static assets and selected live driver requests through a temporary HTTPS tunnel. It strips administrator and forwarding headers and sends driver API calls directly to the same FastAPI worker. The existing operations module protects dispatcher endpoints. Live phone endpoints authenticate a separate single-vehicle session. A QR fragment and six-digit code share a five-minute invitation. Successful exchange consumes both and replaces the previous phone session. The browser removes the fragment and uses a 12-hour HttpOnly SameSite Strict cookie scoped to /api/driver, marked Secure through the tunnel. Browser storage holds a paired flag. The database keeps digests in place of credentials. Logout and shift end revoke access. The original bearer exchange remains available for direct API clients.

Live mutations run under one dispatch lock. A successful write publishes a new snapshot. The client polls roughly every 1.2 seconds after a response, supplying the last state version. Unchanged responses contain only that version. Command revision, route version, target and request identity protect transitions against stale or repeated submissions. GPS increments the state version independently of command revision. A poll never advances dispatch time. The existing simulator clock stays independent.

SQLite stores a single live snapshot separate from simulation tables. It retains the manifest, observations, event times, pairing digests and operational decisions. The latest fix and Google plan remain in memory. Restart forces a fresh plan for a vehicle with an unconfirmed reservation. A parked vehicle can finish its recorded tasks without restored directions. A new assignment replaces the previous shift history and retains candidate bays. This design requires one worker and one replica.

## Decision rule

1. Validate coordinates, vehicle payload, package count, carry mass and position age. Only fresh, explicitly permitted and reported available bays with compatible vehicle access enter the comparison. A driver issue temporarily excludes a bay. A new dispatcher observation can clear that exclusion.
2. Request a traffic-aware driving matrix from the latest position. For each reachable bay, request WALK directions in dispatch order through remaining stops and back. Filter by round-trip distance and maximum stay.
3. Use the existing earliest-free-lane routine. External occupied lanes block the interval from now to the entered release time. Delay may include waiting for opening hours. Reject plans that finish after closure or start after the observation expires.
4. Minimize drive + expected search + wait + round-trip walk + planned service + expected failure penalty, all in seconds. Planned bay duration includes search, walking and service. The failure allowance is a ranking cost. Break ties by bay ID. Refine the leading drive using detailed directions and rerank until the leader has a detailed drive. Alternatives can still use matrix estimates.
5. Return the selected bay, time breakdown, runner-up and estimated difference. Confirm parking explicitly. Hold the bay until the driver reports a return to the vehicle. A disruption before parking reruns the comparison with the same manifest, location, results and elapsed wall time. A failed plan releases the old reservation and records a blocked state.

A reservation expresses dispatch intent. The driver must check physical availability and permission. GPS never confirms delivery. Simulation benchmark improvements use fully served matching seeds per strategy pair and retain negative results. Total vehicle work sums route durations. Fleet finish is the latest completion time. Neither measures realized savings.

See [routing setup](GOOGLE_MAPS_SETUP.md), [operations](LIVE_OPERATIONS.md), [model evaluation](ML_RESEARCH.md) and [limits](KNOWN_LIMITATIONS.md).
