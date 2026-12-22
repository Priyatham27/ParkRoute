# ParkRoute 2.0 Demonstration Script (`docs/V2_DEMO_SCRIPT.md`)

## 60-Second Pitch
Last-mile vans spend massive time circling for scarce curb parking and walking overloaded circuits. Existing routing tools ignore shared curb capacity and per-driver earning fairness. **ParkRoute 2.0** solves both: an OR-Tools CP-SAT fleet optimizer pairs traffic-aware Google driving legs with closed walking loops (≤4 stops, respecting payload and walking-carry limits) while scheduling vehicles onto a shared multi-lane parking calendar. Dispatchers choose between **Efficiency**, **Balanced** (default, ≤10% extra cost to equalize earnings), and **Fairness** (≤25% extra cost), pair up to 5 independent driver phones via QR/6-digit codes, handle live bay closures and driver dropouts safely, and track ₹40/stop demonstration earnings with atomic duplicate-proof ledgers.

## 3-Minute Demonstration
1. **Load Demo Fleet (0:20)**: In **Live Operations**, click **Load Demo Fleet** (Rushikonda Visakhapatnam: 1 depot, 3 drivers, 15 stops, 5 bays).
2. **Optimize & Compare (0:50)**: Open **Optimization** → click **Compare Efficiency vs Balanced vs Fairness**. Show side-by-side operational time vs Jain's fairness index and cost delta. Confirm **Balanced**.
3. **Multi-Driver Pairing & Live Map (0:45)**: Pair `DR01` and `DR02` in separate mobile tabs/phones using their individual 6-digit codes. Start shifts and show independent driver markers and routes on Google Maps.
4. **Live Disruption & Earnings (1:05)**: Complete one stop on `DR01` to show ₹40 credited live on both phone **Earnings** and Admin **Earnings**. Close a bay in **Parking** or report `Bay occupied` on `DR02` to show targeted replanning without disturbing `DR01`.

## 5-Minute & 10-Minute Walkthroughs
- **5-Minute**: Include **Deliveries** CSV preview/validation (`Template CSV`), **Parking** shared reservation calendar & overrun check, and **Driver Dropout** (`Mark Unavailable` → `HANDOFF_PENDING` → `Review handoff` then verify the physical transfer and choose `Confirm parcel handoff`).
- **10-Minute Technical Walkthrough**:
  1. Walk through **Simulation** (`Research Lab` → **Fleet Allocation Strategy Comparison** across the 6 scenarios on the M4 synthetic network, plus the classic `Reservation conflict` V01 12-minute delay demo).
  2. Walk through **Historical Research** (Amazon 2021 route-grouped service time imputation).
  3. Explain atomic `EarningsEntry` `(dispatch_id, delivery_id)` transaction safety, volatile GPS/polyline handling, and CP-SAT 3-stage lexicographic solving.

## Offline / Backup Demonstration (Simulation Mode)
If external Google APIs or mobile tunnels are unavailable during judging, switch the top selector to **Simulation**:
1. Load **Reservation conflict** in **Live Simulation**, inject a 12-minute delay on `V01`, and compare M3 Fixed vs M4 Adaptive parking timelines.
2. Open **Research Lab** → **Fleet Allocation Strategy Comparison**, select `Efficiency versus earnings fairness` or `Three drivers competing for limited parking`, and click **Compare Allocation Strategies** to run the live OR-Tools CP-SAT comparison on the offline synthetic graph.
