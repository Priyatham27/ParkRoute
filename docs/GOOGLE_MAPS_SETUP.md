# Google Maps setup

## Credentials

Use a billing-enabled project with Maps JavaScript API and Routes API enabled. Set quotas before testing. Create separate keys following [Google’s security guidance](https://developers.google.com/maps/api-security-best-practices).

| Variable | Location | Purpose |
|---|---|---|
| NEXT_PUBLIC_GOOGLE_MAPS_API_KEY | Vercel frontend build or frontend/.env.local | Browser-visible Maps JavaScript key restricted to approved website origins and that API |
| NEXT_PUBLIC_GOOGLE_MAP_ID | Same frontend environment | JavaScript map ID for advanced markers. DEMO_MAP_ID is the development fallback |
| GOOGLE_ROUTES_API_KEY | Railway service variables or local backend process | Restrict to Routes API and approved server egress where available |
| PARKROUTE_ADMIN_KEY | Backend only | Strong private dispatcher secret shared with authorized operators |
| PARKROUTE_DATABASE | Backend only | For example `sqlite:////data/parkroute.db` with a persistent volume mounted at /data |
| BACKEND_URL | Vercel build | Railway HTTPS origin with no /api suffix |
| NEXT_PUBLIC_API_URL | Frontend | Keep unset or use `/api/` for the proxy |

## Local Windows preview

With Node 24 and project dependencies installed, place GOOGLE_ROUTES_API_KEY in the repository root .env and NEXT_PUBLIC_GOOGLE_MAPS_API_KEY in frontend/.env.local. Optionally set NEXT_PUBLIC_GOOGLE_MAP_ID in the latter. Allow http://127.0.0.1:3378/* on the browser key. From the repository root run the following after stopping any previous field preview.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\start-driver.ps1 -Field -Build
```

Open [Live Operations](http://127.0.0.1:3378/). The local field dashboard opens automatically for anyone using this computer. Keep this preview on a trusted machine. Hosted dashboards still require a dispatcher key and drivers still need pairing. The preview uses a loopback backend on 8378 and a separate database. The launcher loads the server key in the backend job and passes the browser settings to Next. Environment files stay outside the release. Restart after changing keys. Use -Build after source changes. The ordinary simulator preview remains on 3277.

For deployed services or manual Uvicorn runs, supply backend variables through the process environment. Keep secrets out of commits and screenshots.

## Deploy the two services

1. Use the repository root for Railway. Install with `python -m pip install -r backend/requirements.txt`. Set the start command to `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT --workers 1`. Use a shell that expands PORT. Starting main alone loses package-relative imports. Use one replica.
2. Set the backend variables, attach storage, expose the HTTP service on its listening port and check /health. For optional research, download the public sample into the runtime environment as described in [ML Research](ML_RESEARCH.md).
3. In Vercel choose frontend as root. Set BACKEND_URL to the current healthy Railway origin, previously supplied as `https://parkroute-production.up.railway.app`. Confirm ownership and health before use. Set the frontend variables and rebuild.
4. Check the dispatcher login and Live Operations on the HTTPS frontend. A 401 on an unauthenticated protected endpoint is expected. Verify actual browser key restrictions, map ID, traffic layer, attribution and marker selection. Avoid using a private Railway hostname from Vercel.
5. Before a public rollout, review the [Routes API policies](https://developers.google.com/maps/documentation/routes/policies), publish appropriate terms and privacy notices, and obtain consent for sharing location with the routing provider.

## Bounded real check

With authorization, enter one verified nearby bay, one destination and a fresh consenting phone position. Start Route once. Normally this makes one single-element [matrix](https://developers.google.com/maps/documentation/routes/compute_route_matrix), one round-trip walk and one detailed [drive](https://developers.google.com/maps/documentation/routes/compute_route_directions). Inspect route times, both geometries, the Google attribution and any quota errors. End or cancel safely. No genuine request was made in the automated rehearsal.

One full comparison is limited to five matrix elements, five walk requests and up to five drive refinements. Identical in-flight requests share work. The client never replans on a GPS tick. Ordinary retries wait ten seconds. Disruptions can bypass that cooldown, with a ten-attempt rolling minute limit per dispatch. Requests use a three-second connection timeout and seven-second I/O timeout without automatic retry. Cloud quotas remain necessary.

The [JavaScript loader](https://developers.google.com/maps/documentation/javascript/load-maps-js-api) loads marker and geometry libraries. [Advanced markers](https://developers.google.com/maps/documentation/javascript/advanced-markers/start) identify reported locations. Keep Google route lines on the Google map. Walking directions can omit safe sidewalks or crossings. Check conditions in person.
