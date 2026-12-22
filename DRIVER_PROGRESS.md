# Driver MVP
Plan
1. Checkpoint, baseline and regressions. Protect loads, delays, time and SQLite dispatch. Add role-scoped state.
2. Mobile shell and route map.
3. Parking report and shared reassignment.
4. Collection, walking, confirmation and return.
5. Pairing, dispatcher feed, support and history.
6. Regression and browser tests, screenshots and operating notes.
Milestone 1. ZIP checkpoint .tools/pre-driver-ca4913a.zip. Baseline 25 passed, five regressions failed before fixes, now 35 passed including isolated API workflow through shift end. Server clock, manifests, release times, SQLite snapshots and scoped tokens implemented. Next mobile UI and browser validation.
Milestone 2. Added isolated driver layout, route geometry and responsive map controls. Backend route and isolation covered by 35 passing tests. UI wiring and device checks pending.
Milestones 3 and 4. Integrated vehicle-only exclusion, protected calendar, walking parts, package policy and explicit outcomes. API journey tested through return, second stop and end, including failure and duplicate submissions. Browser verification next.
Milestone 5. Admin login, QR, activity and issue resolution, notifications, history and profile connected. Session expiry, reuse, isolation and logout covered by API tests. Browser verification pending.

## Milestone 6
41 backend tests passed, zero failed. TypeScript, lint and production build passed. Tested QR decoding, two isolated browser contexts, reassignment, offline recovery, confirmation, remaining count, second stop and failed outcome, no-backup assistance and re-pairing. The manual fleet counter now consumes confirmed progress. Original admin smoke, 28 responsive admin layouts, theme and judge QR checks passed. Eight driver viewports covered. See docs/DRIVER_TEST_RESULTS.md. Physical phone and public deployments remain unverified. Use start-driver.ps1 -Lan for the local phone demo. No changes to previous audit files.

## Delivery inventory
M means modified and ?? means newly created in this working tree. Ignored scratch directories, credential files, databases and previous audit are excluded.

~~~text
 M backend/domain.py
 M backend/engine.py
 M backend/main.py
 M backend/test_api.py
 M frontend/display-test.mjs
 M frontend/mobile.mjs
 M frontend/smoke.mjs
 M frontend/src/DisplayTools.tsx
 M frontend/src/Map.tsx
 M frontend/src/app/page.tsx
 M frontend/src/types.ts
?? DRIVER_PROGRESS.md
?? backend/conftest.py
?? backend/operations.py
?? backend/test_driver.py
?? backend/test_shared.py
?? docs/DRIVER_API.md
?? docs/DRIVER_APPLICATION.md
?? docs/DRIVER_ARCHITECTURE.md
?? docs/DRIVER_DEMO.md
?? docs/DRIVER_LIMITATIONS.md
?? docs/DRIVER_TEST_RESULTS.md
?? docs/driver/01-home.png
?? docs/driver/02-assigned.png
?? docs/driver/03-active.png
?? docs/driver/04-report.png
?? docs/driver/05-reassigned.png
?? docs/driver/06-packages.png
?? docs/driver/07-walking.png
?? docs/driver/08-confirm.png
?? docs/driver/09-dispatch.png
?? docs/driver/10-blocked.png
?? docs/driver/desktop.png
?? frontend/driver-test.mjs
?? frontend/src/DriverPanel.tsx
?? frontend/src/app/driver/Driver.tsx
?? frontend/src/app/driver/DriverMap.tsx
?? frontend/src/app/driver/[[...tab]]/page.tsx
?? frontend/src/app/driver/driver.css
?? frontend/src/app/driver/layout.tsx
?? frontend/src/app/driver/model.ts
?? start-driver.ps1
~~~
