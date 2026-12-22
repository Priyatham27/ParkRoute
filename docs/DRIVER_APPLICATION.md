# ParkRoute Driver

A separate mobile experience for the same synthetic dispatch as the administrator. The dashboard remains at / and now requires dispatcher sign-in. This is development access for a trusted demonstration. Keep the key private. Use sample data only.

## Run from Windows PowerShell

The installed environment in this workspace already contains the dependencies. For a clean clone create a venv with python -m venv .venv, run .\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt and npm.cmd ci --prefix frontend first.

```powershell
Set-Location E:\ParkRoute
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-driver.ps1 -Build -Lan
```

Omit -Lan for laptop only. Use -Build after changes. Later starts without -Build reuse the last successful build. Ctrl+C stops the launcher. It creates a separate Next build under .tools/driver-preview, uses the installed frontend dependencies through a local junction, and keeps its own driver-demo.db. The existing dashboard server on 3000 and old API on 8000 can remain open. Use only the dashboard on 3277 with this demo.

In another PowerShell window copy the generated local key without displaying it.

```powershell
Set-Location E:\ParkRoute
Get-Content -LiteralPath .tools\driver-preview\.env.admin -Raw | Set-Clipboard
```

If PARKROUTE_ADMIN_KEY was explicitly configured, use that value instead. Paste into the laptop sign-in once, then clear the clipboard. Never put this key into a QR or browser URL.

- Admin http://127.0.0.1:3277/
- Driver preview http://127.0.0.1:3277/driver
- Pairing http://127.0.0.1:3277/driver/access with a short-lived fragment created by the admin action
- Health http://127.0.0.1:8277/health

## Phone

Connect the phone and laptop to the same trusted Wi-Fi. Run ipconfig and read the Wi-Fi IPv4 address, ignoring virtual adapters. On the laptop choose Driver field demo, Optimize routes, Open Driver App, V01. Enter the trusted phone origin including http and port 3277, for example http://192.168.35.186:3277 if that is still the laptop address. Select Generate driver access. Scan with the phone and open in Chrome. The private address may change with networks. Only the Next port must be reachable. Keep the backend on loopback. Avoid public or isolated guest networks. If prompted, limit network access to the trusted private network. HTTP transports tokens without encryption. Prefer HTTPS outside an isolated lab.

If the phone cannot connect, use Open preview in a separate tab. One QR is valid for one exchange for five minutes. Regenerate for another browser. An ordinary /driver URL alone never authenticates. The original Judge QR links to the gated admin dashboard. Driver QR is a separate control.

See [Demo](DRIVER_DEMO.md), [Architecture](DRIVER_ARCHITECTURE.md), [API](DRIVER_API.md), [Results](DRIVER_TEST_RESULTS.md) and [Limits](DRIVER_LIMITATIONS.md).
