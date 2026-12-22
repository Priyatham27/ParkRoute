# Research brief
**PS-TRANS-04 · Parking-Aware Last-Mile Delivery Optimization**

The supplied problem asks for delivery sequences minimizing time spent driving, finding parking, parking vehicles and completing deliveries in congested areas.

[Does parking matter?](https://www.sciencedirect.com/science/article/pii/S1366554523003794) describes integrating parking and pedestrian decisions into delivery optimization. The accessible abstract motivates the park-and-walk comparison. This implementation is an independent heuristic. The additional [EJTL DOI](https://doi.org/10.1016/j.ejtl.2026.100176), [Transport Reviews DOI](https://doi.org/10.1080/01441647.2026.2723950) and [SSRN link](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7472549) are supplied leads. No findings from those links are assumed.

## Question
Under uncertain arrivals, can releasing and reallocating shared curb slots reduce completion time, curb waiting and lateness while limiting differences in carrier wait?

Our prototype combines grouped pedestrian service with a common physical calendar, event-driven releases and a wait-gap penalty. M1 versus M2 explores grouping. M2 versus M3 also changes the risk assumption. M3 versus M4 isolates the response policy, including both retiming and route changes. Use matched seeds and report unserved counts alongside work. Check fairness separately because a lower average can hide unequal delays. Follow up with more replications, alternative fixed policies and a field trial before drawing operational conclusions.
