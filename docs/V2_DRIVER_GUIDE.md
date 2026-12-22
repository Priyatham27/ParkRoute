# ParkRoute 2.0 Driver Guide (`docs/V2_DRIVER_GUIDE.md`)

## 1. Pairing Your Device
1. Open `/driver/live` on your mobile browser (or scan your driver-specific QR code issued by the dispatcher).
2. Enter your unique 6-digit pairing code if not using the QR link.
   - Pairing codes expire after 5 minutes and allow at most 5 incorrect numeric attempts before locking numeric entry for that invitation.
   - Pairing your phone creates an independent session (`parkroute_phone` cookie) valid for 12 hours and **never disconnects other drivers**.
3. Refreshing the browser automatically reconnects your active session.

## 2. Starting Your Shift & Sharing Location
1. On **Home**, review your driver ID, vehicle ID, and progress bar, then tap **Start Shift**.
2. Tap **Enable location sharing** to consent to browser GPS sharing (requires HTTPS or localhost).
   - High-accuracy GPS updates are accepted while the browser tab is active; background browser tabs may pause updates depending on OS policies.
   - If GPS is unavailable or denied, open **Profile** while stationary and submit **Manual** coordinates (explicitly marked `MANUAL`).
3. Interact with the application **only while your vehicle is safely stationary**.

## 3. Multi-Visit Navigation & Parking Workflow
1. Tap **Start Route** to load your first planned parking visit (`Bay`, `Lane`, `ETA`, and `Stops`).
2. Tap **Start Navigation** (or **Open Google Maps directions** for turn-by-turn driving) and proceed to the reserved parking bay.
3. On arrival, tap **I'm safely stopped at the bay**, verify actual local parking permission and physical availability, and tap **Confirm Parking**.
4. If the bay is occupied, blocked, or unsafe, tap **Parking unavailable?**, select the reason, and submit — the dispatcher system immediately excludes that bay for you and recalculates an alternative route.
5. Open **Route** to review all assigned parking visits (current + upcoming), package checklists, handling instructions, and closed walking-circuit return instructions.

## 4. Completing Deliveries & Earnings
1. Tap **View Packages** → **Start Walking** → **I'm at the customer**.
2. Tap **Confirm Delivery** → **Mark delivered** (or **Unable to deliver** with a failure reason).
3. Open **Earnings** to view your real-time demonstration earnings:
   - **Earned Today**: ₹40 (or the dispatch's snapshotted rate) per completed stop
   - **Remaining Opportunity**: Pending stops × snapshotted rate
   - **Max Achievable** vs **Original Projected**
   - Append-only transaction history in IST
4. After completing all stops in a parking visit, tap **Return to Vehicle** → **I'm back at the vehicle**. If you have additional parking visits assigned, the app automatically advances to your next visit; otherwise, tap **End Shift** when finished.
5. Tap **Sign out** in **Profile** at any time to revoke your session and stop location sharing.
