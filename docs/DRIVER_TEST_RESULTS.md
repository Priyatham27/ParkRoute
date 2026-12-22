# Verification • 22 December 2026

Source baseline ca4913a. All mutations targeted disposable demonstration storage. The original checkout's dispatch database was not used.

## Backend

- Original project copied to .tools/driverTest. Python 3.14, python -m pytest -q before modifications. 25 passed in 2.58 s.
- Before fixes the five new shared regressions reproduced 70 kg on 60 kg, arrival 212 instead of at least 900, stale 420 s wait, client ticks advancing 30 seconds, and absent restore.
- Final python -m pytest -q --tb=short from repository root. **41 passed, zero failures, one warning** in 10.31 s. Starlette warns about future TestClient HTTPX compatibility. conftest isolates SQLite and dispatcher credentials. Original schema test now reads the checked-in fixture directly.
- Initial test environment failed to create a per-user pytest temp directory. Reading the existing fixture avoids writing it and avoids that dependency. A transient port conflict during launcher teardown required a clean browser restart.

Coverage | Test evidence
---|---
Authorized projection, cross-driver delivery, admin denial, invalid transition, reset invalidation | test_auth
Valid shift, backup, version, stale command, completion, refresh, rejected duplicate, admin status, failed second stop and shift archive | test_workflow
Blocked fallback, assistance and dispatcher clearance | test_blocked
Two phones, physical lane protection, release and walking markers | test_occupied
Excess single weight, help and sign out | test_heavy
Fresh Python process with original session and revised route | test_restart_in_another_process
Two simultaneous identical confirmations, one event | test_concurrent_confirmation
Expired pairing, conditional read, heartbeat | test_token_expiry_and_readonly
Multi-customer tour, returned vehicle, notification read, completion preserved | test_multistop_and_notification
Delay across closure, reopening and scoped parking change | test_no_early_release_after_reopen and test_scoped_report_preserves_hold
Vehicle manifest, absolute hold, stale M3 slot, browser ticks, durable version | test_shared.py
Eight original scenarios, API, core constraints, graph, stats and reservations | test_api.py and test_core.py

## Frontend and integration

From frontend, node node_modules/typescript/bin/tsc --noEmit and npm.cmd run lint passed. npm.cmd run build passed with Next 16.5.3 webpack in an isolated source copy. Production route table contains / and /driver/[[...tab]]. start-driver.ps1 -Build produced its own release with working backend health, authenticated Next rewrite and HTTP 200 driver page. Existing 3000/8000 listeners were preserved.

Playwright used Microsoft Edge headless with distinct admin and touch-enabled driver contexts. Set DRIVER_TEST_URL and PARKROUTE_ADMIN_KEY only against a throwaway local server before running the scripts. They mutate dispatch. Run from an isolated frontend copy to avoid overwriting screenshots.

- node driver-test.mjs verifies decoded temporary QR with jsQR, strips URL fragment, checks offline recovery and disabled actions, runs the full two-stop demo, reloads after a confirmation, uses a failure outcome, checks history, re-pairs, exercises no feasible backup and assistance and invalidates the previous session. The QR test compares a synthetic LAN origin and uses local loopback to execute the same ticket.
- Driver sizes 360×800, 375×812, 390×844, 412×915, 430×932, 768×1024, 1366×768, 1920×1080. Measured initial map heights 430, 442, 474, 545, 562, 654, 635 and 947 px. No document-width overflow or primary button hidden under navigation on the checked home layouts.
- node smoke.mjs covers the original hero and automatic server clock, optimizer, analytics, lab and downloads. node mobile.mjs checks 28 admin layouts, fullscreen, layers and fallback. node display-test.mjs checks themes, five widths and judge QR PNG decoding. All four browser suites passed. A separate network-enabled REQUIRE_OSM run loaded eight admin map tiles and then verified intentional offline fallback. Driver screenshots use the grid.
- During development, stylesheet interference hid SVG routes, a refresh retained a reassignment banner, and manual counters originally read the stopped clock. The map now uses Leaflet canvas and the physical workflow supplies actual outcomes. Screenshots in docs/driver are recorded states, never used by the UI.

See DRIVER_LIMITATIONS.md for untested physical phone access, production hosting and long-running use.
