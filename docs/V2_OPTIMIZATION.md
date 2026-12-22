# ParkRoute 2.0 Optimization Specification (`docs/V2_OPTIMIZATION.md`)

## 1. Problem Scope
Given a common depot, up to 5 eligible drivers/vehicles, up to 20 delivery stops, and candidate parking bays, the optimizer (`backend/fleet_optimizer.py`) determines:
- Which driver serves each delivery
- How deliveries are grouped into closed walking circuits (1–4 stops starting and ending at the same parked bay)
- Which parking bay and lane each visit occupies, and in what chronological order each vehicle visits bays

## 2. Candidate Generation & Staged Pruning
1. **Bay Screening**: Only bays with `permitted=True`, `status="AVAILABLE_REPORTED"`, and `now < observed_at + 60 * ttl_minutes` are eligible.
2. **Geospatial Screening**: Preliminary walk distances use Haversine × 1.18 to prune unreachable pairs before calling external routing APIs.
3. **Closed Walking Circuits**: For each eligible bay, subsets of size `1..4` from nearby deliveries are checked against carrying limits (`weight_kg <= carry_kg`, `package_count <= max_packages`, `walk_m <= max_walk_m`) and exact `k!` TSP permutations (`k <= 4`). Up to 18 multi-stop + all singleton candidates per bay are retained.
4. **Payload vs. Walking Limit**: `carry_kg` and `max_packages` constrain **each individual walking circuit**. `payload_kg` constrains the **sum of weights across all visits assigned to a vehicle**.

## 3. Mathematical Formulation (OR-Tools CP-SAT)
### Decision Variables
- `use[v, s, c] ∈ {0, 1}`: Driver `v`'s `s`-th chronological visit executes candidate `c`.
- `slot_used[v, s] ∈ {0, 1}`, `slot_bay[v, s] ∈ {0..B}`: Active status and bay index for slot `(v, s)`.
- `arrival[v, s]`, `start[v, s]`, `end[v, s]`, `wait[v, s]`: Integer-second timestamps relative to `base_epoch`.
- `in_lane[v, s, b, l] ∈ {0, 1}` + `OptionalIntervalVar`: Assigns visit `(v, s)` to lane `l` of bay `b`.

### Mandatory Constraints
1. **Single ownership**: `∑_{v, s, c ∋ d} use[v, s, c] ≤ 1` for every delivery `d`.
2. **Vehicle payload**: `∑_{s, c} weight(c) · use[v, s, c] ≤ payload_kg(v)`.
3. **Walking limits**: Enforced per candidate `c` against driver `v`'s `carry_kg`, `max_packages`, `max_walk_m`.
4. **Chronological sequencing & travel time**: `arrival[v, 0] = ready_rel[v] + drive(origin_v, bay_0)` and `arrival[v, s] = end[v, s-1] + drive(bay_{s-1}, bay_s)`.
5. **Bay hours, max stay, & observation TTL**: `start[v, s] ≥ open_rel[b]`, `end[v, s] ≤ close_rel[b]`, `start[v, s] ≤ ttl_rel[b]`, `occupancy(c) ≤ max_minutes(b) · 60`.
6. **Shared parking capacity**: `AddNoOverlap` across all optional lane intervals on `(b, l)` plus pre-existing `Occupied`/`Reserved` intervals and external `busy_lanes`.

### Operational Cost Definition (No Double Counting)
$$\text{Elapsed Work Time} = \sum (\text{Drive} + \text{Search} + \text{Wait} + \text{Walk} + \text{Service})$$
$$\text{Total Operational Cost} = \text{Elapsed Work Time} + \sum \text{Expected Disruption Penalty}$$

## 4. Lexicographic Objective Hierarchy & Strategies
1. **Stage 1 (Coverage, Priority & Deadlines)**: Maximize `served_count`, then `∑ priority_d · served_d`, then minimize `∑ lateness_d` (seeded with a fast greedy warm-start hint).
2. **Stage 2 (`EFFICIENCY` Reference $E_{\text{ref}}$)**: Lock Stage 1 values; minimize `Total Operational Cost`, tie-breaking by `fleet_completion_time`.
3. **Stage 3 (`BALANCED` & `FAIRNESS`)**:
   - **EFFICIENCY**: Returns Stage 2 solution ($0\%$ extra cost).
   - **BALANCED (Default)**: Constrains $\text{Total Operational Cost} \le \lfloor 1.10 \cdot E_{\text{ref}} \rfloor$, minimizes projected earnings gap $(\max_v \text{deliveries}_v - \min_v \text{deliveries}_v)$ across **all** eligible drivers (including 0-stop drivers), tie-breaking by operational cost then fleet completion time.
   - **FAIRNESS**: Constrains $\text{Total Operational Cost} \le \lfloor 1.25 \cdot E_{\text{ref}} \rfloor$, minimizes projected earnings gap, tie-breaking by operational cost then fleet completion time.

## 5. Fairness Metrics
$$J(x_1, \dots, x_n) = \frac{\left(\sum_{i=1}^n x_i\right)^2}{n \sum_{i=1}^n x_i^2}$$
where $x_i \ge 0$ is projected (or actual) earnings in paise for each eligible participating driver. When $\sum x_i^2 = 0$, Jain's index is explicitly reported as unavailable (`None`). This index measures equality of projected demonstration earnings under the configured per-stop rate and does not claim broader economic or social fairness.

## 6. Runtime Limits, Provider Validation & Solver Statuses
- **Time budget**: Targeted $\le 10$ seconds total CP-SAT solver budget (excluding external Google API latency).
- **Google Routes Validation**: Matrix `computeRouteMatrix` calls are made only for depot/origins and eligible bays; selected `DRIVE` and `WALK` routes are then validated via `computeRoutes`. If a real walking route exceeds `max_walk_m` or drive timing changes materially, bounded reoptimization (up to 3 rounds) excludes the invalid visit or updates cached edge times.
- **Exposed Statuses**: `Optimal` (all stages proven optimal), `Feasible` (best incumbent found within time budget), `Infeasible` (no feasible assignment exists), `Timed out without a feasible solution`, and `Routing provider unavailable`.
