# ParkRoute 2.1 Optimization Validation & Benchmarks (`docs/V21_OPTIMIZATION_VALIDATION.md`)

## 1. Solver Architecture & Budget Discipline
- **Engine**: OR-Tools CP-SAT (`9.15.6755`) over candidate closed walking circuits (`bay -> d_1 -> ... -> d_k -> bay`, `1 <= k <= 4`, exact `k!` local TSP pre-screening) with lexicographic stages:
  1. **Stage 1**: Maximize served stops -> priority score -> minimize deadline lateness.
  2. **Stage 2 (`EFFICIENCY`)**: Lock Stage 1 outcomes; minimize `Total Operational Time = Drive + Search + Wait + Walk + Service + Expected Disruption Penalty`, tie-breaking by `fleet_finish`.
  3. **Stage 3a / 3b (`BALANCED` / `FAIRNESS`)**: Enforce post-Stage-2 `total_cost <= floor(budget_pct * E_ref / 100)` (`110%` Balanced, `125%` Fairness), minimize projected earnings gap across all eligible drivers, then minimize `total_cost * 10^5 + fleet_finish`.
- **Shared Monotonic Deadline**: External provider wall time (`cache.provider_time_s`) is measured separately from solver + candidate-generation compute (`budget_s <= 10.0s`). Round 0 reserves ~35% of `>= 3.5s` budgets so duration-refinement passes (Round 1+) retain compute budget when real driving/walking durations differ from preliminary Haversine estimates.
- **Post-Validation Safety Gate**: No preliminary solver solution is ever eligible for `Optimal`, `Feasible`, or confirmation until all selected `DRIVE` and `WALK` legs pass provider `directions()`, route-identity keying, `max_walk_m`, bay `max_minutes`, bay hours/TTL, canonical lane no-overlap, and strategy budget cap checks.

## 2. Independent Brute-Force Reference Oracle (`test_p1_02_exhaustive_brute_force_verifier`)
An independent exhaustive enumerator (`_brute_force_best` in `backend/test_fleet_v21.py`) enumerates all assignment partitions, walking tour permutations, and chronological bay lane sequences on deterministic 2-driver / 3-stop capacity-1 shared-bay instances:
- `EFFICIENCY`: CP-SAT exact total operational cost matches brute-force minimum cost (`served = 3/3`).
- `FAIRNESS` (`<= 1.25 * E_ref`): CP-SAT achieved minimum driver delivery count gap within the post-validation `1.25 * E_ref` cost cap matches the exhaustive oracle.
- Jain's Fairness Index:
  - `[₹40, ₹40, ₹40]` (`4000, 4000, 4000` paise) -> `1.0`
  - `[₹120, ₹0, ₹0]` (`12000, 0, 0` paise) -> `0.3333` (`abs(0.3333 - 1/3) < 1e-4`)
  - `[₹0, ₹0, ₹0]` (`0, 0, 0` paise) -> `None` (`Unavailable — all eligible projected earnings are zero`)

## 3. Deterministic Solver Benchmarks (Measured Runs, Offline `LocalEstimateProvider`)

Measured directly from `.tools/bench_v21.py` (Python 3.14.3, OR-Tools 9.15.6755, Windows):

| Case | Strategy | Status | Served | Candidate Gen (ms) | Solver (ms) | Provider (ms) | Total (ms) | Rounds | Reqs / Matrix Elements |
|---|---|---|---|---:|---:|---:|---:|---:|---|
| 1 driver / 4 stops | BALANCED | Optimal | 4 / 4 | 0.4 | 200.6 | 0.1 | 202.6 | 1 | 10 / 30 |
| 2 drivers / 8 stops | BALANCED | Optimal | 8 / 8 | 0.5 | 3344.2 | 0.1 | 3346.4 | 1 | 12 / 30 |
| 3 drivers / 15 stops | BALANCED | Feasible | 15 / 15 | 5.4 | 5551.2 | 0.2 | 5567.1 | 1 | 18 / 30 |
| 5 drivers / 20 stops | BALANCED | Feasible | 20 / 20 | 21.0 | 4613.3 | 0.2 | 4670.9 | 1 | 26 / 30 |
| Limited parking (2 bays, cap=1, 9 stops) | BALANCED | Optimal | 6 / 9 | 0.4 | 900.9 | 0.1 | 902.4 | 1 | 7 / 6 |
| Unexpected bay closure (`P01` CLOSED, 9 stops) | BALANCED | Optimal | 7 / 9 | 0.4 | 1584.6 | 0.1 | 1587.6 | 1 | 11 / 20 |

> **Note**: Measured solver times reflect local offline `LocalEstimateProvider` routing calls (~0.1–0.2 ms). In live operation with Google Routes API, network latency adds to `provider_ms` without inflating `solver_ms`. Multi-driver 15–20 stop instances return best-incumbent `Feasible` within the bounded solver budget rather than proving global optimality.
