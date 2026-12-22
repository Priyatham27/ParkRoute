# Technical jury questions

1. **Why can't Google Maps alone replace ParkRoute?** A route between points does not establish a carrier's manifest, eligibility, lane schedule, required handling policy or confirmed delivery state. The dispatcher manages those in ParkRoute.

2. **What do you add to routing?** We compare reported unloading options for an entire walking circuit, reserve a lane, synchronize a paired phone and handle disruptions.

3. **Where does traffic enter?** The live matrix supplies traffic-aware drive seconds for ranking. Detailed driving directions refine the leading estimate. A provider fallback response blocks the comparison.

4. **Why can a farther bay win?** A shorter wait, search or round-trip walk can outweigh additional driving. The decision screen shows the components and the alternative when one exists.

5. **What is minimized?** Estimated seconds of driving, search, waiting, walking, service and expected disruption. Unloading permission, walking limits and carrying capacity constrain eligibility.

6. **How do you know a space is empty?** A dispatcher supplies a timestamped observation. Drivers can report problems. Conditions can change and must be checked on arrival.

7. **What does reserved mean?** ParkRoute has allocated an intended lane interval. It cannot grant parking rights or physically prevent another vehicle from arriving.

8. **What happens when observations expire?** The UI marks them stale. Expired availability cannot win a new plan or pass the parking confirmation check. Dispatch must recheck it.

9. **What happens after an occupied report?** The server checks session, route, command revision, target and phase. It records the issue, excludes the bay temporarily and evaluates the remaining candidates.

10. **How do you prevent choosing the same backup every time?** The optimizer recomputes feasible costs from the latest submitted location. IDs only break equal-cost ties.

11. **What if all bays fail?** The driver sees a blocked state with a reason. The dispatcher can respond to an assistance request and refresh observations before a retry.

12. **How are competing carriers handled?** Simulation models multiple carriers and lane conflicts. Live mode has one active vehicle and dispatcher-entered external lane holds. It cannot coordinate independent real fleets automatically.

13. **What if a parcel is heavy?** We check vehicle payload plus per-trip mass and package limits. If the trip exceeds policy, work pauses for assistance or a revised assignment. No universal lifting threshold is assumed.

14. **Does walking include a return?** Yes. The WALK request starts and ends at the bay and visits destinations in dispatcher order. The reservation includes the return.

15. **Is this a globally optimal solution?** No. It compares a bounded candidate set for a fixed visit order. The simulation uses heuristics. Neither establishes global optimality.

16. **How do devices synchronize?** Both poll versioned snapshots about every 1.2 seconds after a response. Mutations publish authoritative state. Reading a snapshot never advances the simulation.

17. **How fast is it?** In one local two-browser fixture run the five measured actions appeared in 355–1,153 ms. In a separate test with Google and emulated GPS, first assignment took 4.52 seconds and reassignment 2.61 seconds including routing. Physical device latency remains unmeasured.

18. **How do you prevent duplicate deliveries?** The server serializes actions, checks target and phase, remembers request fingerprints and rejects stale revisions.

19. **What if GPS permission is denied?** The driver can change site permissions or submit an explicitly manual position while stopped. There is no generated movement.

20. **Does proximity prove handoff?** No. The driver confirms delivery or enters a failure reason. This is an operational record without independent proof of receipt.

21. **How is tracking limited?** The driver opts in during a shift. Server checks cover session, route, timestamp, accuracy and coordinates. Only the latest fix stays in memory. Stop sharing and shift end clear it when connected.

22. **How are customer and driver details protected?** Use coded references, HTTPS, a private dispatcher key and a single-use pairing code. Minimize instructions and notes. Operational records remain in SQLite and require controlled storage access.

23. **What if internet access fails?** The live app indicates lost connectivity and retries reads. There is no offline delivery queue. A prebuilt local simulation can run on the offline grid.

24. **How do you control API cost?** Explicit planning triggers, five candidates, request coalescing, cooldowns, timeouts and provider quotas bound use. GPS ticks do not request route calculations.

25. **What happens on restart?** SQLite restores operational state. The app discards GPS and route content. An unconfirmed reservation requires a fresh plan. A parked driver can continue the recorded workflow.

26. **What did you train?** A 60-tree random forest estimates the sum of planned package service seconds per stop. We compare it with global and count-based medians.

27. **How did you avoid leakage?** Each validation fold holds out a whole route. Training features describe package count and dimensions. Planned seconds appear only as the target. Each training fold fits its own imputer.

28. **Which estimator won?** Count median achieved 46.09 seconds MAE across 2,038 stops. Global median reached 53.33 and random forest 56.35. These are planned-time errors on 13 routes.

29. **Why can a simpler method win?** The median is robust under absolute error. Package count may explain much of the planned work. Extra dimensional features can fit incidental variation in a small sample.

30. **Are operational savings proven?** No. Modeled differences and controlled simulations are estimates. Proving savings requires comparable field workloads, actual times, coverage, failures and repeated measurements.
