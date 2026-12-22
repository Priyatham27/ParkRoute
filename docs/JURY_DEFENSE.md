# Jury questions and answers

1. **How is this different from Google Maps?** Our decision includes which customers share a parked van and how competing vehicles use a capacity calendar. We do not benchmark Google Maps.
2. **What is the optimization problem?** Select visit partitions, parking locations, pedestrian circuits, vehicle sequence and lane times for fixed manifests.
3. **What is the objective?** Minimize fleet seconds plus weighted completion lateness and the difference between carrier mean waits.
4. **What is the contribution?** We built a common simulated dispatch environment that can release future bookings and compare backup bays under changing ETAs.
5. **What did OR-Tools solve?** Nothing in this build. The deterministic nearest-neighbor and reversal fallback is active.
6. **What was custom built?** Tour enumeration, local route edits, lane allocation, disruption handling, comparisons and explanations.
7. **Why heuristics?** Enumerating all customer partitions, visit orders and competing schedules grows rapidly. Small bounded decisions support an interactive demonstration.
8. **Is it globally optimal?** No. Only small walking permutations and graph paths are solved exactly within their subproblems.
9. **Why no deep learning?** There are no labeled local curb observations to support a predictive model.
10. **Where does availability come from?** Scenario-specific bay assumptions multiplied by an adjustable availability factor.
11. **How are missing data handled?** Invalid CSV is rejected, inaccessible stops are flagged and missing historical attributes stay null.
12. **How are groups built?** Enumerate nearby customers per bay, filter weight and package count, then solve the short return circuit.
13. **How do you prevent overlap?** Scan half-open intervals per capacity lane and take a gap long enough for the full visit.
14. **What happens during an overrun?** Extending unfinished service lengthens protected occupancy and triggers a future schedule update.
15. **What happens to late arrivals?** M3 scans gaps around protected visits. M4 drops future holds and evaluates alternatives.
16. **What is fairness?** Maximum minus minimum carrier mean curb wait per parking event, in seconds.
17. **What if carriers supply inaccurate ETAs?** Replanning can adjust after an update. No mechanism verifies reports or prevents strategic misreporting.
18. **What if every bay is busy?** The scheduler waits for the earliest feasible gap. Closed or infeasible options may leave unserved work.
19. **How is privacy protected?** The lane check needs interval data alone. This single console has no tenant isolation. Production requires restricted APIs and pseudonymous requests.
20. **What must carriers share?** A request identifier, acceptable bays, ETA, duration, flexibility and cost information would support coordination. The prototype keeps full manifests centrally.
21. **How do you validate results?** Check invariants, replay fixed seeds, inspect actual generated calendars and compare physical components with totals.
22. **What is the baseline?** M1 routes individual stops by driving cost and evaluates physical parking, walking, waiting and service afterward.
23. **Why four methods?** Separate the effects of grouping, protected reservations and adaptive changes.
24. **Can it handle 1,000 deliveries?** The UI limits demand to 80. A larger design would partition districts, index candidates and coordinate boundaries in rolling horizons.
25. **Where are the bottlenecks?** Walking permutations, full-route rescoring and repeated calendar scans.
26. **Expected versus realized time?** Unreserved planning prices failure probability. Evaluation charges a seeded additional delay on a simulated failure.
27. **What infrastructure is required?** One local Python environment, Node, browser and writable SQLite file.
28. **How would you validate in Visakhapatnam?** Obtain permissions, inventory legal bays, record anonymized arrivals and departure times and compare matched shifts in a controlled pilot.
29. **Which features are implemented?** Seven dashboard views, graph paths, grouping, four strategies, interactive disruptions, benchmark export and a historical extraction CLI.
30. **What are the major limitations?** Synthetic data, fixed manifests, simplified behavior and a heuristic schedule with no field validation.
31. **What comes next?** Validate bay inventory, calibrate distributions, test alternative policies and add carrier-specific permissions.
32. **Why return to the van?** The vehicle cannot leave while its driver is walking. A return leg prevents understating occupancy.
33. **Why does the conflict move B first?** B arrives at minute three and can finish at minute ten. A is delayed to minute twelve.
34. **Can adaptive scheduling lose?** Yes. Unexpected Vehicle Delay seed 43 took 226 more fleet seconds than M2 in our measured batch.
35. **Is an objective point a second saved?** Only physical duration differences are converted to minutes. Penalties affect ranking.
36. **Why separate the Amazon data?** Obfuscated historical points cannot establish real local curb access. Matrix travel sums can still be examined.
37. **What if a driver breaks down?** Protect started work, mark the van unavailable and report unserved future stops.
38. **What does reproducibility mean?** Given the same seed, parameters and event timestamps, route decisions repeat. Run IDs and execution timings vary.
39. **Does lower wait guarantee fairness?** No. The mean gap in our M4 sample exceeded M1 even though aggregate waiting fell.
40. **How does the demo work offline?** The graph, styling, scripts and schematic are local. Only the optional OSM layer requests external tiles.
