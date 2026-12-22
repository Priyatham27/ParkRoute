# Three-minute driver demonstration

Use the [launcher and phone setup](DRIVER_APPLICATION.md). Keep the laptop on Overview and M4. Default to a fresh scenario with a paused clock. Never operate the phone while moving.

## 0:00–0:35 • Dispatch

1. Sign into the laptop dashboard. Select **Driver field demo** and **Optimize routes**.
2. Select **Open Driver App**, V01, the trusted phone origin and **Generate driver access**.
3. Scan the single-use driver QR, or use **Open preview** once. The admin can keep the driver panel open. Verify two assigned deliveries on the driver screen, four in the dispatch.

## 0:35–1:15 • Reassignment

1. **Start Shift → Start Route**. Show P01. This synthetic example starts V01 at P01, hence zero initial driving distance.
2. While stopped, **Parking unavailable? → Bay occupied → Submit report**.
3. The optimizer chooses P02 for this input. Verify both screens show the change. Driver now sees 160 m of driving, 32 seconds and a 240 m walking tour. The previous bay remains available to other vehicles.
4. **View Updated Route → Start Navigation → I’m safely stopped at the bay → Confirm Parking**. These are manual checkpoints, not GPS observations.

## 1:15–2:10 • Deliver

1. **View Packages**. D01 is 0.7 kg in this seeded example. Show the configured 10 kg carrying limit and the return walk.
2. **Start Walking → I’m at the customer → Confirm Delivery → Delivered successfully**.
3. Show the dashboard event and D01 completed. Refresh the phone. It still asks for the return. No extra completion is created.

## 2:10–3:00 • Return and exception

1. **Return to Vehicle → I’m back at the vehicle**. The next stop is P03.
2. Repeat navigation, parking, packages, walking and arrival. Use **Report delivery issue → Customer unavailable → Submit report**.
3. Return again, confirm back at the vehicle and select **End Shift**. History distinguishes one completed delivery and one failed delivery. Unresolved issues stay visible to dispatch.

## Second scenario

Select **Reservation conflict**, then **Live Simulation**, select P02 in Bay and **Block bay** before issuing a fresh V01 QR. Start Shift and Start Route. Report P01 occupied. Expect a blocked route, no invented parking confirmation, an option to retry and **Request assistance**. Send the request. The admin can acknowledge it in the activity feed. After verifying the original bay is free, use the parking report's **Bay cleared · retry** option and acknowledge. The server rechecks eligibility.

## Fallback

A new QR for the same vehicle resumes the current dispatch. Reset explicitly invalidates old sessions. If tiles are unavailable the map switches to a synthetic grid. If connectivity drops, actions are disabled until polling reconnects. Use the recorded screenshots below if an actual device cannot join the laptop network.

[Home](driver/01-home.png) · [Assigned](driver/02-assigned.png) · [Driving](driver/03-active.png) · [Report](driver/04-report.png) · [Reassigned](driver/05-reassigned.png) · [Packages](driver/06-packages.png) · [Walking](driver/07-walking.png) · [Confirm](driver/08-confirm.png) · [Admin](driver/09-dispatch.png) · [No backup](driver/10-blocked.png) · [Desktop](driver/desktop.png)
