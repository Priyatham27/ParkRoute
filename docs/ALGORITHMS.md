# Algorithm specification
## Objective
Given fixed vehicle manifests, choose a partition into visits, order of visits, bay, pedestrian order, lane and start for each visit. Time is in seconds, distances in meters, weight in kg. For a visit the cost components are driving D, search P, queue Q, walking W, service S and any injected hold H. Fleet work T sums these components. Finish is the latest return to a parked vehicle relative to dispatch. Release times before a vehicle is available are excluded from work. No final depot leg is imposed.

J = T + lateness × Σ max(0, completion − deadline) + fairness × (largest carrier mean wait − smallest carrier mean wait).

Carrier means divide wait by visits for carriers with at least one visit. P90 uses NumPy linear interpolation. The reported J is a weighted score. The heuristic uses local surrogates for J and does not certify a minimum.

## Paths and grouping
Each edge is 40 m. Breadth-first search on equal-length edges gives shortest paths. Some eastbound rows disallow westbound driving. Driving uses 8 s per edge times the traffic factor. Walking uses 144 / speed in km/h seconds per edge, rounded per leg. Every foot path starts and ends at the assigned bay.

Individual options require network round-trip distance within the limit, accessibility and sufficient carrying capacity. Enumerate groups from up to eight nearby candidates by default. A computational cap of four customer stops per tour applies independently of the configurable package limit. Check total packages, weight and exact minimum walking circuit by permutations. A 60 kg van accepts a priority-ordered manifest up to capacity. Unselected and rejected IDs appear in missing. Capacity rejection and hard deadlines can leave a feasible alternative undiscovered.

## Strategy pseudocode
```
freeze completed visits and started occupancy
for each vehicle
    retain progress on its current driving path
    build eligible options for outstanding demand
    M1 uses one closest pedestrian bay per customer
    pick next minimum drive (M1) or independent seconds per stop (M2–M4)
    improve full route using reversals, then substitutions, splits and adjacent merges
while vehicles still have visits
    evaluate next request per vehicle
    for adaptive updates also try remaining groups and feasible alternative bays
    select earliest proposed arrival, breaking ties by vehicle ID
    reserve earliest feasible lane and remove covered stops
    reject late groups in hard mode
aggregate physical components, lateness, fairness and missing IDs
```

M1 uses nearest neighbor and one bounded 2-opt-style reversal pass. M2 includes parking in planning. Search for both unreserved strategies costs P + (1 − A)F in expectation, with A equal to bay probability times availability factor. Realized search substitutes a deterministic Bernoulli draw keyed by seed, vehicle and first delivery for the expected term. F defaults to 120 additional seconds. A reservation removes this failure term. No queue is assumed in independent route construction. All strategies face the same physical lane checks afterward.

## Scheduling
Lanes contain half-open intervals [start,end). Choose the first gap long enough for search, walking, service and return. Early delivery windows can delay entry. The wait metric includes that delay. An arrival exactly at another departure is valid. M3 and M4 use identical calendars at initialization. M3 retains feasible groups and protects other vehicles' future slots. Its own later bookings cannot block its current work. Early arrivals wait for their protected lane in the single-lane case. Missed slots compete for the next available gap. A changed duration may miss a gap entirely. Multi-lane allocation may use another open lane.

M4 rebuilds future requests after an update, comparing candidate end time plus weighted local lateness and the provisional carrier gap. The next committed proposal is chosen by arrival. The displayed alternative score delta compares another feasible bay for the same group at that decision. Positive means costlier. An unavailable bay still allows existing occupants to finish. An overrun extends active service and following activities before replanning. A breakdown removes future work and reports unserved IDs. Events exactly at planned start are processed before occupancy. Progress uses the last reached graph vertex. Repeated events can discard partial-edge progress.

## Cost and limits
For V nodes and E edges each new BFS takes O(V+E) before path materialization. Storing explicit paths costs their combined length. With B bays, k nearby customers and tour cap g, group work is O(B Σ C(k,i)i!i) for i ≤ g plus singleton checks. For n visits, a full reversal pass costs O(n³) route evaluations at visit granularity, capped by the trial budget. With R calendar entries a slot scan sorts up to R intervals for each of L lanes in O(L R log R). Adaptive scoring repeats scans over remaining options. It is intended for small districts.
