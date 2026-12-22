# ParkRoute 2.0 Jury Defense & Technical Q&A (`docs/V2_JURY_DEFENSE.md`)

1. **Why is ParkRoute different from Google Maps?**
   Google Maps optimizes point-to-point navigation for a single driver without modeling shared curb parking capacity, multi-stop closed walking circuits (carrying weight/package limits), multi-driver fleet coordination, or earnings fairness. ParkRoute uses Google Maps/Routes as the road & pedestrian travel-time engine inside a constrained fleet-and-parking optimizer.

2. **Why is parking important for last-mile delivery?**
   Urban delivery vans frequently spend 20–35% of route time searching for curb space or double-parking. Grouping 1–4 nearby stops into a single closed walking loop from an available bay reduces cruising, double-parking risk, and vehicle-to-vehicle bay conflicts.

3. **How does automatic allocation work?**
   From a common depot (or current valid GPS positions during replanning), ParkRoute screens eligible bays using local Haversine bounds, fetches traffic-aware Google driving matrices, generates feasible 1–4 stop walking loops respecting carrying weight/package/walk limits, solves an OR-Tools CP-SAT model enforcing vehicle payload and multi-lane parking capacity, and validates selected routes with Google Directions.

4. **Why use OR-Tools CP-SAT?**
   Fleet allocation combines discrete bin-packing (payload, walking-trip limits), routing transitions, and interval scheduling (`AddNoOverlap` on shared parking lanes) with lexicographic objectives (coverage → priority/deadlines → efficiency/fairness). CP-SAT models all of these constraints natively and declaratively within a 10-second budget.

5. **What happens when parking is occupied or closed?**
   Drivers report `Bay occupied` (or dispatchers mark a bay `CLOSED`). ParkRoute excludes that bay for the affected driver, releases only unparked reservations, preserves already parked vehicles and completed deliveries, and runs targeted replanning for affected drivers.

6. **How are simultaneous reservations handled?**
   All drivers share one fleet-level `parking_reservations` calendar in SQLite. Both the CP-SAT solver (`AddNoOverlap` per bay lane) and confirmation/parking transitions enforce `capacity` inside serialized transactions with `revision` checks so two drivers cannot simultaneously occupy the same single-lane bay.

7. **How does earnings fairness work?**
   In `BALANCED` (≤ +10% operational cost vs Efficiency reference) and `FAIRNESS` (≤ +25% cost), the optimizer minimizes the projected earnings gap (`max - min`) across all eligible participating drivers (including 0-stop drivers) without sacrificing total served deliveries or mandatory constraints, and reports Jain's fairness index alongside the exact operational cost delta.

8. **How do you prevent duplicated earnings?**
   Delivery completion and `EarningsEntry` insertion execute inside one SQLAlchemy database transaction (`with session.begin():`). Combined with persisted command idempotency (`uq_driver_req_idem` on `(dispatch_id, driver_id, request_id)`), optimistic `route_version`/`revision` checks, and `UniqueConstraint("dispatch_id", "delivery_id")`, concurrent threads, double clicks, and network retries cannot create duplicate credits.

9. **Is parking information genuinely live? What is simulated?**
   Live Operations uses real Google Maps traffic-aware routing (when configured), real browser GPS/manual fixes, and dispatcher/driver-reported bay observations with TTL freshness expiration — there are no live city parking IoT sensors, and demo bays are explicitly labeled fictional. The **Simulation** mode uses the 315-node synthetic Dwaraka Nagar graph, and **Historical Research** uses the Amazon 2021 sample dataset.

10. **How does historical research support the product?**
    The Amazon Last Mile Routing Research Challenge module benchmarks stop-level service-duration imputation (Global Median, Count Median, Random Forest) via Leave-One-Route-Out cross-validation, illustrating how package count and parcel dimensions predict service time rather than assuming Visakhapatnam real-world accuracy directly.

11. **What happens when Google APIs fail?**
    During initial optimization, ParkRoute explicitly reports `Routing provider unavailable` instead of fabricating routes. During active-shift replanning, existing valid routes and reservations are preserved rather than destroyed.

12. **How does the system scale and what are its limitations?**
    The current design targets 1–5 active drivers, up to 20 stops per dispatch, and 5–10 parking bays on a single backend worker using SQLite (with volatile GPS/polylines in memory). Scaling beyond single-depot urban micro-fleets would require PostgreSQL, Redis-backed shared ephemeral state, and heuristic/column-generation decomposition for larger stop counts.
