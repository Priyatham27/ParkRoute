# Jury demonstration

## 60-second introduction
“A courier can spend longer finding a legal place to stop than driving the last block. ParkRoute asks where to leave the van, which parcels to carry together, and who should get a shared lane if another van is delayed. We use a simulated Visakhapatnam district and two fictional carriers. Blue and orange show driving paths. Dashed purple paths bring drivers back to their vans. Each stop consumes time on a physical calendar. We can change one ETA, replay the same demand and inspect who waits, which customers finish late and whether one carrier bears more delay.”

## Three-minute walkthrough
1. Start with Normal Operations. Read the customer count and fleet finish. Explain that the saving compares summed vehicle time. Switch M1 to M4 and inspect a parking visit for service, load and walking.
2. Open Live Simulation. Select Load reservation conflict. Stay paused at 10:00. Bay Reservations shows V01 at P01 from 10:00–10:10 and V02 from 10:10–10:17. Return to Live Simulation.
3. Keep V01, P01 and 12 minutes. Click Delay vehicle once. The disruption occurs before occupancy. B can reach P01 at 10:03. Under M4 it serves until 10:10. A arrives at 10:12 and finishes at 10:22. M3 protects B's slot and makes A wait until 10:17. Compare 12 minutes of combined fixed wait with zero adaptive wait. Click a block for the bay alternative. The wait difference is distinct from the finish-time difference.
4. Load the conflict again and block P01 before playback. Inspect the detour to P02, restore P01 and press Play at 30×. Pause and step through the driver returning.

## Five-minute presentation
Use the remaining two minutes to show Analytics and Research Lab. Explain the closed walking circuit, lane scan and local score. Choose Normal Operations, ETA uncertainty 180, variation 0.15, seed 42 and three repetitions. Run M1–M4 and download CSV. Compare mean work with unserved counts. Discuss the seed 43 counterexample in BENCHMARKS.md and the limitations of three seeds.

Close with “Every minute on this screen comes from a route or a calendar. The next test is to measure actual parking and service times on the same streets.”

## Backup
Leave OSM off. If playback is slow, use Step. If the frontend fails, use /docs to load scenario 7 and POST the delay event. Inspect runs 3 and 4. If the computer cannot run both services, use overview.png and docs/results.csv and identify them as a prior synthetic run.
