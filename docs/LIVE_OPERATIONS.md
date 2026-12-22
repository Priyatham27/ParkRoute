# Field guide

## Temporary phone access

1. On Windows install the [official Cloudflare client](https://github.com/cloudflare/cloudflared/releases) in `.tools/cloudflared.exe` and check the release SHA-256 digest. Use Node 24 and follow [local Google setup](GOOGLE_MAPS_SETUP.md). Stop any previous field preview on ports 3378 and 8378.
2. From the repository root run `powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\start-driver.ps1 -Mobile -Build`. Keep the terminal and laptop running. Ctrl+C stops the preview and its temporary tunnel.
3. Open [the laptop dashboard](http://127.0.0.1:3378/). Wait for **Phone access ready**. The [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) exposes the driver gateway only. Anyone with the link can reach the pairing page. Use disposable demo data and share credentials privately.
4. Add the exact temporary HTTPS hostname followed by /* to the Google Maps JavaScript key's website restrictions. Keep existing laptop restrictions. Remove obsolete hosts after stopping. Never authorize the entire shared trycloudflare.com domain.
5. Create an assignment, choose **Connect Driver**, then scan the private QR or copy the driver link and provide the six-digit code separately. Five incorrect attempts lock numeric pairing for that invitation. A fresh invitation invalidates the previous one. The QR still works after a numeric lockout until the invitation expires.
6. The same phone browser remembers the session across refreshes on the same hostname until sign-out, revocation, shift end or 12 hours. A new tunnel origin requires new pairing. GPS always requires a separate action.

If no address appears, the launcher checks the HTTPS driver page repeatedly and retries registration once. If DNS or the provider remains unavailable, use the laptop's Open driver link for local testing. A phone cannot reach the laptop via 127.0.0.1. Review the terminal before restarting. Avoid entering real personal data into the demo. No admin routes should be reachable through this link.

## Laptop

For open access, set `PARKROUTE_PUBLIC_DEMO=true` in Railway on the backend service and deploy the changes. The dashboard opens automatically, including from judge QR links. Anyone can view shared locations, change deliveries, generate pairing codes and trigger routing requests. Use demo data only. Drivers still pair separately. To restore private access, end the demo shift, revoke driver sessions and deploy with the variable removed or set to `false`.

In private mode, sign in on the dashboard using the backend dispatcher key. A local backend generates .env.admin in its working directory when no key is configured. Choose Live Operations. A blank map area with a key warning means the Google browser integration is unavailable.

1. Open Parking. Click the map or type coordinates. Enter a bay ID, name, capacity, access rules, permitted vehicle if restricted, IST opening and closing hours, maximum minutes and search delay in seconds. Use hours 0 and 24 for continuous access. Enter reserved lane count and its release time in device-local time when relevant. Set failure cost in expected seconds.
2. Verify actual permission independently, select the observed condition and choose a freshness period of 1–120 minutes. Save. Repeat for three to five candidates. Editing an ID refreshes its observation and requires selecting the condition again. CLOSED disables it. UNKNOWN and STALE cannot win.
3. Choose Create dispatch. Enter one to four stops in walking order. Use anonymous references, known total weights, counts, service seconds and short handling instructions. Enter the authorized vehicle payload and trip policy. A map click applies to the selected stop.
4. Choose Connect Driver. Have the intended driver scan the private QR or enter the six digits within five minutes. A judge QR shares the dashboard address only. Keep these two codes separate.
5. Monitor GPS age, reported conditions, assigned slot, delivery progress and issues. Confirm the phone has stopped before changing an assignment. Re-observe or close an affected bay. Refresh the position and use Recalculate route if needed. Acknowledging an issue records contact and does not create parking permission.

## Phone

Use the verified HTTPS driver URL. Opening /driver/live without an existing session shows the code entry screen. Start Shift and press Enable location sharing. Grant location permission on the phone and in the browser. GPS updates require reported accuracy within 150 m. The server rejects fixes older than 90 seconds, over five seconds ahead, out of order or for the wrong route. The watch suppresses updates under eight seconds and small movements below 15 m for up to 45 seconds. Browsers may pause location in background tabs.

If access is denied, change site permissions or open Profile while stopped and share manual coordinates. The position is labeled MANUAL. A stale fix requires a fresh observation. Stop sharing clears the latest fix and drive geometry when connected. End Shift clears the fix and stops the watch. Reopening the app requires renewed sharing.

Start Route. Check the selected bay, access instructions and ETA. Open Google Maps directions if useful before moving. Follow safe driving practices and interact only while stopped. Report an unavailable bay with a reason. Review the replacement, updated walking distance and ETA. If blocked, request dispatcher assistance. Never rely on a marker as permission to unload.

Confirm parking on site. Review the entire manifest and handling policy under Deliveries. Request help for heavy, inaccessible or oversized items. After walking to the customer, explicitly confirm handoff or record a failure. Continue through the remaining stops, return to the vehicle and end the shift. Failure resolves a stop without adding a successful delivery.

## Loss of service

Reconnect and check the authoritative activity before retrying. There is no offline write queue. The last visible snapshot may be stale. With local services already running, select Simulation and the synthetic grid for a separate offline demonstration. Existing simulation uses /driver with its own pairing. No live event is manufactured during fallback.
