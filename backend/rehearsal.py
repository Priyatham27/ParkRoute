"""Run two browser contexts on an isolated local production build with fixture routing."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"


def serve():
    import uvicorn

    from . import live_dispatch
    from .main import app
    from .test_live import Roads

    live_dispatch.provider = Roads()
    uvicorn.run(app, host="127.0.0.1", port=8377, log_level="warning")


def ready(url, process):
    for _ in range(100):
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError("Failed to start " + url)


def run():
    for port in (8377, 3377):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT),
        PARKROUTE_PUBLIC_DEMO="true" if "--public-demo" in sys.argv else "false",
        PARKROUTE_ADMIN_KEY=secrets.token_urlsafe(32),
        BACKEND_URL="http://127.0.0.1:8377",
        DRIVER_TEST_URL="http://127.0.0.1:3377",
        NEXT_PUBLIC_API_URL="/api/",
        GOOGLE_ROUTES_API_KEY="",
        NEXT_PUBLIC_GOOGLE_MAPS_API_KEY="",
        NEXT_TELEMETRY_DISABLED="1",
    )
    temp = ROOT / ".tools"
    temp.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=temp) as folder:
        work = Path(folder)
        env.update(
            PARKROUTE_DATABASE="sqlite:///fixture.db", DRIVER_SHOTS=str(work / "shots")
        )
        web = work / "frontend"
        web.mkdir()
        for item in ("src", "public"):
            shutil.copytree(FRONT / item, web / item)
        for pattern in ("*.json", "*.mjs"):
            for file in FRONT.glob(pattern):
                shutil.copy(file, web)
        deps = FRONT / "node_modules"
        if os.name == "nt":
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    "New-Item -ItemType Junction -Path node_modules -Target $env:FIXTURE_DEPS | Out-Null",
                ],
                env=dict(env, FIXTURE_DEPS=str(deps)),
                cwd=web,
                check=True,
            )
        else:
            (web / "node_modules").symlink_to(deps, target_is_directory=True)
        nextjs = ["node", "node_modules/next/dist/bin/next"]
        subprocess.run([*nextjs, "build", "--webpack"], cwd=web, env=env, check=True)
        processes = []
        try:
            processes.append(
                subprocess.Popen(
                    [sys.executable, "-m", "backend.rehearsal", "serve"],
                    cwd=work,
                    env=env,
                )
            )
            ready(env["BACKEND_URL"] + "/health", processes[-1])
            processes.append(
                subprocess.Popen(
                    [*nextjs, "start", "-H", "127.0.0.1", "-p", "3377"],
                    cwd=web,
                    env=env,
                )
            )
            ready(env["DRIVER_TEST_URL"], processes[-1])
            tests = ["live-test.mjs"]
            if "--all" in sys.argv:
                tests += [
                    "mobile.mjs",
                    "smoke.mjs",
                    "display-test.mjs",
                    "driver-test.mjs",
                ]
            for test in tests:
                subprocess.run(
                    ["node", str(FRONT / test)],
                    cwd=web,
                    env=env,
                    check=True,
                    timeout=300,
                )
        finally:
            for process in reversed(processes):
                process.terminate()
                process.wait()


if __name__ == "__main__":
    if (
        sys.argv[1:] == ["serve"]
        and os.environ.get("PARKROUTE_DATABASE") == "sqlite:///fixture.db"
    ):
        serve()
    else:
        run()
