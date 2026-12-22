"""Isolated multi-driver Playwright E2E runner using local fixture provider and disposable SQLite DB."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "frontend"
_OPENER = build_opener(ProxyHandler({}))


def serve():
    import uvicorn

    from . import live_dispatch
    from .fleet_optimizer import LocalEstimateProvider
    from .main import app

    live_dispatch.provider = LocalEstimateProvider()
    uvicorn.run(app, host="127.0.0.1", port=8379, log_level="warning")


def ready(url, process):
    for _ in range(100):
        if process.poll() is not None:
            break
        try:
            with _OPENER.open(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError("Failed to start " + url)


def run():
    for port in (8379, 3379):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    dist_name = ".next-rehearsal"
    dist_dir = FRONT / dist_name
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT),
        PARKROUTE_PUBLIC_DEMO="true" if "--public-demo" in sys.argv else "false",
        PARKROUTE_ADMIN_KEY=secrets.token_urlsafe(32),
        BACKEND_URL="http://127.0.0.1:8379",
        DRIVER_TEST_URL="http://127.0.0.1:3379",
        NEXT_PUBLIC_API_URL="/api/",
        NEXT_DIST_DIR=dist_name,
        GOOGLE_ROUTES_API_KEY="",
        NEXT_PUBLIC_GOOGLE_MAPS_API_KEY="",
        NEXT_TELEMETRY_DISABLED="1",
        NO_PROXY="127.0.0.1,localhost",
        BROWSER=os.environ.get("BROWSER", "chrome"),
    )
    for proxy_var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env.pop(proxy_var, None)
    temp = ROOT / ".tools"
    temp.mkdir(exist_ok=True)
    tsconfig_path = FRONT / "tsconfig.json"
    tsconfig_orig = tsconfig_path.read_text(encoding="utf-8")
    with TemporaryDirectory(dir=temp, ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        env.update(PARKROUTE_DATABASE="sqlite:///fixture_v2.db")
        nextjs = ["node", "node_modules/next/dist/bin/next"]
        processes = []
        try:
            subprocess.run([*nextjs, "build", "--webpack"], cwd=FRONT, env=env, check=True)
            processes.append(
                subprocess.Popen(
                    [sys.executable, "-m", "backend.rehearsal_v2", "serve"],
                    cwd=work,
                    env=env,
                )
            )
            ready(env["BACKEND_URL"] + "/health", processes[-1])
            processes.append(
                subprocess.Popen(
                    [*nextjs, "start", "-H", "127.0.0.1", "-p", "3379"],
                    cwd=FRONT,
                    env=env,
                )
            )
            ready(env["DRIVER_TEST_URL"], processes[-1])
            tests = ["fleet-e2e.mjs"]
            if "--sim" in sys.argv:
                tests = ["smoke.mjs", "display-test.mjs", "mobile.mjs"] + tests
            for test in tests:
                subprocess.run(
                    ["node", str(FRONT / test)],
                    cwd=FRONT,
                    env=env,
                    check=True,
                    timeout=300,
                )
        finally:
            for process in reversed(processes):
                process.terminate()
                process.wait()
            shutil.rmtree(dist_dir, ignore_errors=True)
            if tsconfig_path.read_text(encoding="utf-8") != tsconfig_orig:
                tsconfig_path.write_text(tsconfig_orig, encoding="utf-8")


if __name__ == "__main__":
    if (
        sys.argv[1:] == ["serve"]
        and os.environ.get("PARKROUTE_DATABASE") == "sqlite:///fixture_v2.db"
    ):
        serve()
    else:
        run()
