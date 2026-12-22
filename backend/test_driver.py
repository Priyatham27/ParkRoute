from fastapi.testclient import TestClient
from . import main as m
from .operations import restore
from uuid import uuid4


admin = TestClient(m.app, headers={"Authorization": "Bearer " + m.ADMIN})


def reset(scenario=7):
    res = admin.post("/api/scenarios/load", json=dict(scenario=scenario))
    assert res.status_code == 200
    return res.json()


def issue(v="V01"):
    return admin.post(
        "/api/admin/driver-pairing", json=dict(vehicle=v, dispatch=m.state["dispatch"])
    ).json()


class Phone:
    def __init__(self, v="V01"):
        self.client = TestClient(m.app)
        ticket = issue(v)
        res = self.client.post("/api/driver/pair", json=ticket)
        assert self.client.post("/api/driver/pair", json=ticket).status_code == 401
        self.client.headers["Authorization"] = "Bearer " + res.json()["session"]
        self.read()

    def read(self):
        self.s = self.client.get("/api/driver/me").json()
        return self.s

    def cmd(self, a, target="", reason="", status=200, body=None):
        b = body or dict(
            action=a,
            route_version=self.s["route_version"],
            revision=self.s["revision"],
            request_id=uuid4().hex,
            target=target,
            reason=reason,
        )
        r = self.client.post("/api/driver/action", json=b)
        assert r.status_code == status, r.text
        if status == 200:
            self.s = r.json()
        return b

    def start(self):
        self.cmd("start")
        self.cmd("route")

    def walk(self, bay):
        for a in ("navigate", "arrive", "park"):
            self.cmd(a, bay)
        for a in ("packages", "walk", "customer"):
            self.cmd(a)


def test_auth():
    reset()
    p = Phone()
    assert [x["id"] for x in p.s["deliveries"]] == ["D01"]
    assert "V02" not in str(p.s)
    assert p.client.get("/api/simulation/state").status_code == 401
    assert p.client.post("/api/optimize").status_code == 401
    assert p.client.post("/api/admin/driver-pairing", json={}).status_code == 401
    p.start()
    p.cmd("walk", status=409)
    p.walk("P01")
    p.cmd("complete", "D02", status=409)
    reset()
    assert p.client.get("/api/driver/me").status_code == 401


def test_workflow():
    reset(8)
    p = Phone()
    before = m.state["runs"][3]
    assert p.s["rows"][0]["bay"] == "P01"
    p.start()
    assert restore()["drivers"]["V01"]["phase"] == "ROUTE_ASSIGNED"
    assert admin.post("/api/simulation/step").status_code == 409
    stale = p.s
    p.cmd("report", "P01", "Bay occupied")
    assert p.s["route_version"] > stale["route_version"]
    assert p.s["rows"][0]["bay"] == "P02"
    assert not m.state["data"][1][0].closed
    assert [r for r in before["rows"] if r["vehicle"] == "V02"] == [
        r for r in m.state["runs"][3]["rows"] if r["vehicle"] == "V02"
    ]
    p.cmd("navigate", "P01", status=409)
    p.cmd("park", "P01", status=409)
    p.walk("P02")
    b = p.cmd("complete", "D01")
    p.cmd("complete", body=b)
    p.cmd("complete", "D01", status=409)
    assert p.read()["deliveries"][0]["status"] == "Completed"
    assert restore()["drivers"]["V01"]["results"] == {"D01": "Completed"}
    assert admin.post("/api/optimize").is_success
    p.cmd("return", status=409)
    p.read()
    assert p.s["parked"] == "P02"
    p.cmd("return")
    p.cmd("back")
    assert p.s["current"] == "D03"
    p.walk("P03")
    p.cmd("fail", "D03", "Customer unavailable")
    p.cmd("return")
    p.cmd("back")
    p.cmd("end")
    result = admin.get("/api/simulation/state").json()
    assert result["operations"]["drivers"]["V01"]["results"] == {
        "D01": "Completed",
        "D03": "Failed",
    }
    assert result["now"] == 0 and len(p.s["history"]) == 1
    assert sum(e["kind"] == "delivery" for e in result["operations"]["events"]) == 1


def test_blocked():
    reset()
    admin.post("/api/simulation/event", json={"kind": "block", "bay": "P02"})
    p = Phone()
    p.start()
    p.cmd("report", "P01", "Road blocked")
    assert not p.s["rows"] and p.s["phase"] == "BLOCKED"
    p.cmd("help", "D01", "Dispatcher assistance")
    e = m.state["events"][0]
    assert e["kind"] == "help"
    park = next(x for x in m.state["events"] if x["kind"] == "parking")
    assert admin.post(
        "/api/admin/driver-issues/" + park["id"] + "/resolve",
        json=dict(note="Free now", clear=True),
    ).is_success
    assert p.read()["rows"][0]["bay"] == "P01"


def test_occupied():
    reset()
    p = Phone()
    q = Phone("V02")
    p.start()
    p.walk("P01")
    q.start()
    q.cmd("navigate", "P01")
    q.cmd("arrive", "P01")
    q.cmd("park", "P01", status=409)
    q.cmd("report", "P01", "Bay occupied")
    assert q.s["rows"][0]["bay"] == "P02"
    assert p.read()["parked"] == "P01" and p.s["walking"] is not None
    assert m.state["now"] == 0


def test_heavy():
    reset()
    admin.patch("/api/deliveries/D01", json={"weight": 12})
    p = Phone()
    assert p.s["deliveries"][0]["assisted"]
    p.start()
    assert p.s["phase"] == "BLOCKED"
    p.cmd("help", "D01", "Assisted handling")
    p.cmd("end", status=409)
    p.cmd("logout")
    assert p.client.get("/api/driver/me").status_code == 401


def test_restart_in_another_process():
    import subprocess, sys

    reset()
    p = Phone()
    p.start()
    p.cmd("report", "P01", "Bay occupied")
    out = subprocess.check_output(
        [
            sys.executable,
            "-c",
            """from backend.main import app,state
from fastapi.testclient import TestClient
import sys
c=TestClient(app)
r=c.get('/api/driver/me',headers={'Authorization':sys.stdin.read()}).json()
print(r['phase'], r['rows'][0]['bay'], r['route_version'], r['events'][1]['kind'])
""",
        ],
        input=p.client.headers["Authorization"],
        text=True,
    )
    assert out.strip() == "ROUTE_ASSIGNED P02 2 parking"


def test_concurrent_confirmation():
    from concurrent.futures import ThreadPoolExecutor

    reset()
    p = Phone()
    p.start()
    p.walk("P01")
    command = dict(
        action="complete",
        request_id=uuid4().hex,
        revision=p.s["revision"],
        route_version=1,
        target="D01",
    )
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda _: p.client.post("/api/driver/action", json=command).status_code,
                range(2),
            )
        )
    assert results == [200, 200]
    assert sum(x["kind"] == "delivery" for x in p.read()["events"]) == 1


def test_token_expiry_and_readonly():
    reset()
    ticket = issue()
    next(iter(m.state["tokens"].values()))["expires"] = 0
    assert TestClient(m.app).post("/api/driver/pair", json=ticket).status_code == 401
    p = Phone()
    version = m.state["state_version"]
    assert p.client.get("/api/driver/me?since=" + str(version)).json() is None
    assert p.read()["state_version"] == version
    assert p.client.post("/api/driver/presence").is_success
    assert admin.get("/api/simulation/state").json()["operations"]["drivers"]["V01"][
        "connected"
    ]


def test_multistop_and_notification():
    reset(0)
    p = Phone()
    p.start()
    row = p.s["rows"][0]
    assert len(row["ids"]) > 1 and row["weight"] <= p.s["kg"]
    p.walk(row["bay"])
    node = p.s["position"]
    for i, key in enumerate(row["ids"]):
        if i:
            p.cmd("next")
            p.cmd("customer")
        assert p.s["current"] == key
        p.cmd("complete", key)
        assert p.s["position"] == node
    assert p.s["phase"] == "RETURN_REQUIRED"
    assert row["foot"][0] == row["foot"][-1] == node
    p.cmd("return")
    p.cmd("back")
    e = p.s["events"][0]
    p.cmd("read", e["id"])
    assert p.s["events"][0]["read"]
    assert admin.post("/api/optimize").is_success
    assert all(
        d["status"] == "Completed"
        for d in p.read()["deliveries"]
        if d["id"] in row["ids"]
    )


def test_no_early_release_after_reopen():
    s = m.init(m.preset(7))
    m.event(s, m.Event(kind="delay"))
    s["now"] = 10
    for b in ["P01", "P02"]:
        m.event(s, m.Event(kind="block", bay=b))
    s["now"] = 20
    m.event(s, m.Event(kind="restore"))
    assert (
        next(x for x in s["runs"][3]["rows"] if x["vehicle"] == "V01")["start"] >= 720
    )


def test_scoped_report_preserves_hold():
    reset()
    admin.post("/api/simulation/event", json={"kind": "delay", "vehicle": "V01"})
    p = Phone()
    p.start()
    p.cmd("report", "P01", "Bay occupied")
    assert p.s["rows"][0]["arrival"] >= 720
    assert set(m.state["runs"][3]["manifests"]["V01"]) == {"D01"}
    assert m.state["runs"][3]["available"]["V01"] == 720


def test_public_demo_access(monkeypatch):
    client = TestClient(m.app)
    for value in ("false", "1", "", "true", "false"):
        monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", value)
        expected = 200 if value == "true" else 401
        for path in ("admin/version", "admin/live", "simulation/state"):
            assert client.get("/api/" + path).status_code == expected
        assert client.get("/api/driver/live/me").status_code == 401
        assert client.get("/api/driver/me").status_code == 401


def test_field_preview_is_scoped(monkeypatch):
    headers = {
        "x-forwarded-host": "127.0.0.1:3378",
        "sec-fetch-site": "same-origin",
        "x-parkroute-preview": "dispatch",
    }
    client = TestClient(m.app, base_url="http://127.0.0.1:8378", client=("127.0.0.1", 51000))
    path = "/api/admin/version"
    monkeypatch.delenv("PARKROUTE_FIELD_PREVIEW", raising=False)
    assert client.get(path, headers=headers).status_code == 401
    monkeypatch.setenv("PARKROUTE_FIELD_PREVIEW", "1")
    assert client.get(path, headers=headers).status_code == 200
    assert client.get("/api/driver/live/me", headers=headers).status_code == 401
    assert client.get(path).status_code == 401
    for key, value in [
        ("host", "example.org"),
        ("sec-fetch-site", "cross-site"),
        ("origin", "https://example.org"),
        ("x-forwarded-host", "127.0.0.1:3277"),
        ("x-parkroute-preview", ""),
    ]:
        assert client.get(path, headers={**headers, key: value}).status_code == 401
