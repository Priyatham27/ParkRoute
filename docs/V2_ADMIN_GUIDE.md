# ParkRoute 2.0 Dispatcher & Admin Guide (`docs/V2_ADMIN_GUIDE.md`)

## 1. Quick Start with Demo Data
1. Select **Live Operations** in the top mode bar.
2. Click **Load Demo Fleet** to load the Rushikonda, Visakhapatnam demonstration dataset (1 central depot, 3 drivers `DR01`–`DR03`, 15 delivery stops, 5 fictional demo parking bays, ₹40/stop, `BALANCED` strategy).
   - If active orders or a confirmed dispatch exist, a confirmation prompt protects against accidental overwrite.

## 2. Step-by-Step Fleet Setup Workflow
1. **Depot Setup (`Settings`)**: Click **Pick Depot on Map** or enter coordinates manually. Updating the depot after allocation confirmation invalidates unstarted plans and requires re-optimization.
2. **Driver & Vehicle Registration (`Drivers`)**: Add up to 5 simultaneous drivers with unique Driver IDs, unique Vehicle IDs, payload limits (kg), walking carrying limits (kg & packages), max round-trip walking distance (m), and distinct fleet colors.
3. **Parking Observations (`Parking`)**: Add candidate bays with capacity (lanes), opening/closing IST hours, max stay (min), search delay (s), disruption risk (s), unloading permission verification, and observation TTL (1–120 min). Demo bays are marked `Fictional Demo`.
4. **Centralized Delivery Entry (`Deliveries`)**:
   - Add stops manually or pick coordinates directly on the map, OR
   - Download the **Template CSV**, upload/paste CSV rows, click **Validate & Preview CSV**, fix any highlighted row-level errors, and click **Confirm Import** (max 20 stops per dispatch).
5. **Optimize & Compare Strategies (`Optimization`)**:
   - Select eligible participating drivers and click **Compare Efficiency vs Balanced vs Fairness** (or run a single strategy).
   - Inspect per-driver stops, weights vs payload, walking distances, predicted waits, Jain's fairness index, and any unassigned deliveries with explicit reasons.
   - Within two minutes of preview generation, click **Confirm Allocation** to lock the rate snapshot, create driver shifts, and reserve shared parking calendar lanes.
6. **Pair Drivers (`Drivers` or `Overview`)**: Click **Pair Phone** for each assigned driver to display their private QR code and 6-digit one-time pairing code.
7. **Live Monitoring, Replanning & Dropout Handoff**:
   - Monitor live driver GPS/MANUAL markers, vehicle routes, walking loops, and shared parking reservations on the map.
   - Use **Check Overruns** on `Parking` or **Replan Fleet** in the header when conditions change.
   - If a driver drops out (`Mark Unavailable`), unstarted stops enter `HANDOFF_PENDING`. Interrupted parcels stay with the original driver until you verify physical recovery.
   - Click **Review handoff**. Check each recipient, stop list, remaining capacity and change in driving time. Verify the actual transfer, tick the verification box, then choose **Confirm parcel handoff** or **Confirm partial handoff**. Stops listed as staying with the original driver still need follow-up.
   - Proposals expire within two minutes. If the plan expires or changes, review it again and reconcile the physical parcels before confirming. A failed confirmation leaves the original assignments and earnings intact.
8. **Earnings & Analytics (`Earnings`, `Analytics`)**: Review fleet-wide demonstration earnings, remaining opportunity, fairness gaps, Jain's index, and the append-only IST transaction ledger.
9. **Complete Dispatch (`Settings`)**: Click **Complete Fleet Dispatch** when the shift finishes to archive outcomes and open a fresh draft.

## Rehearsal and presenter reset

Use the [manual entry sheet and two walkthroughs](../frontend/public/demo/parkroute-guide.html). From **Deliveries** choose the [15-stop CSV](../frontend/public/demo/parkroute-15.csv) for an empty draft, or enter D01 to D03 first and append the [remaining 12](../frontend/public/demo/parkroute-remaining-12.csv). The dashboard appends by default. Only select replacement to discard the draft orders.

- **Complete Fleet Dispatch** starts another round with the registered fleet and bays.
- **Reset Demo Workspace** in **Settings** affects everyone connected to this backend. It archives the current dispatch and registry, revokes fleet sessions and outstanding invitations, restores the default depot, rate and strategy, and restarts Simulation at time zero. Archived earnings remain in the database. Visible daily totals start at the latest reset.
- Set `PARKROUTE_ADMIN_KEY` privately on the backend. If the local field launcher uses the generated key, it is in `.tools/field-preview/.env.admin`. Enter it off-screen and type `RESET`. Never put the key in a public frontend variable or a dataset.
- Confirm the dashboard shows an empty draft before presenting. Closed browser tabs and old invitations cannot be used to resume the old shift. Pair each driver again after allocating the new batch.
