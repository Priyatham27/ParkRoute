import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from . import live_dispatch as live
from .operations import ADMIN, authorize
from .routing_provider import RoutingError

point = {"latitude": 17.7, "longitude": 83.3}
manifest = {
    "vehicle": "V1",
    "kg": 15,
    "packages": 4,
    "meters": 800,
    "payload": 300,
    "stops": [dict(**point, id="D", count=1, weight=5, service=40)],
}


def bay(i):
    return dict(
        **point,
        id=i,
        name=i,
        permitted=True,
        capacity=1,
        access="",
        max_minutes=30,
        search=10,
        ttl=30,
        status="AVAILABLE_REPORTED",
    )


class Roads:
    key = "fixture"

    def __init__(self):
        self.traffic = {"A": 100, "B": 45, "C": 80}

    def directions(self, points, mode):
        n = self.traffic[points[-1]["id"]]
        return {"seconds": n, "static": 40, "meters": 200, "legs": [], "polyline": ""}

    def evaluate(self, origin, bays, stops):
        return [
            (
                b,
                self.directions([origin, b], "DRIVE"),
                {"seconds": 80, "meters": 100, "legs": [], "polyline": ""},
            )
            for b in bays
        ]


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(live.time, "time", lambda: 1700000000.0)
    monkeypatch.setattr(live, "provider", Roads())
    monkeypatch.setattr(live, "read", live.empty)
    monkeypatch.setattr(live, "save", lambda s: None)
    app = FastAPI()
    app.middleware("http")(authorize)
    live.install_live(app)
    admin = TestClient(
        app,
        headers={"Authorization": "Bearer " + ADMIN},
        base_url="http://testserver/api/admin/live/",
    )
    driver = TestClient(app, base_url="http://testserver/api/driver/")
    assert admin.post("assign", json=manifest).is_success
    for i in "ABC":
        assert admin.post("bay", json=bay(i)).is_success
    code = admin.post("pair").json()
    assert driver.post("location", json=location()).status_code == 401
    driver.headers["Authorization"] = (
        "Bearer "
        + driver.post("live/pair", json={"token": code["token"]}).json()["token"]
    )
    assert driver.post("live/pair", json={"token": code["token"]}).status_code == 401
    return admin, driver


def location(**kwargs):
    return {
        **point,
        "accuracy": 10,
        "timestamp": time.time(),
        "route_version": 1,
        **kwargs,
    }


def cmd(d, a, target="", reason=""):
    s = d.get("live/me").json()
    data = {
        "action": a,
        "revision": s["revision"],
        "route_version": s["route_version"],
        "request_id": "request-" + str(s["revision"]),
        "target": target,
        "reason": reason,
    }
    response = d.post("live/action", json=data)
    assert response.is_success, response.text
    repeat = d.post("live/action", json=data)
    if a == "end":
        assert repeat.status_code == 401
    else:
        assert repeat.json() == response.json()
    return response.json()


def test_location(api):
    admin, d = api
    assert d.post("location", json=location()).status_code == 409
    cmd(d, "start")
    good = location()
    assert d.post("location", json=good).is_success
    for bad in [
        good,
        location(latitude=91),
        location(longitude=185),
        location(accuracy=180),
        location(vehicle="X"),
        location(timestamp=time.time() - 91),
        location(route_version=4),
    ]:
        assert d.post("location", json=bad).is_client_error
    assert admin.get("").json()["location"]["latitude"] == point["latitude"]
    assert d.delete("location").is_success
    assert admin.get("").json()["location"] is None


def test_replan(api):
    admin, d = api
    cmd(d, "start")
    d.post("location", json=location())
    s = cmd(d, "route")
    assert s["reservation"] == "B" and s["plan"]["alternative"]["bay"] == "C"
    r = cmd(d, "report", "B", "Bay occupied")
    assert (
        r["previous"] == "B"
        and r["reservation"] == "C"
        and r["location"] == s["location"]
    )
    assert admin.get("").json()["reservation"] == "C"
    admin.post("bay", json=dict(bay("C"), status="CLOSED"))
    assert d.get("live/me").json()["reservation"] == "A"
    for a in [
        "navigate",
        "arrive",
        "park",
        "packages",
        "walk",
        "customer",
        "complete",
        "return",
        "back",
        "end",
    ]:
        cmd(d, a, "D" if a == "complete" else "A")
    end = admin.get("").json()
    assert (
        end["results"] == {"D": "Completed"}
        and not end["location"]
        and not end["reservation"]
    )


def test_no_fallback(api, monkeypatch):
    _admin, d = api
    cmd(d, "start")
    d.post("location", json=location())

    def failure(*args):
        raise RoutingError("Quota")

    monkeypatch.setattr(live.provider, "evaluate", failure)
    s = cmd(d, "route")
    assert (
        s["error"] == "Quota" and s["assignment"]["vehicle"] == "V1" and not s["plan"]
    )


def test_reservation():
    now = 1700000000.0
    b = dict(live.Bay(**bay("A")).model_dump(), busy_lanes=1, busy_until=now + 60)
    assert live.score(b, {"seconds": 20}, {"seconds": 30}, 10, now)["wait"] == 40


def test_changed_traffic_changes_ranking(api, monkeypatch):
    admin, d = api
    monkeypatch.setattr(live.provider, "traffic", {"A": 30, "B": 240, "C": 80})
    cmd(d, "start")
    d.post("location", json=location())
    s = cmd(d, "route")
    assert s["reservation"] == "A"
    assert d.get("live/me?since=" + str(s["state_version"])).json() == {
        "state_version": s["state_version"]
    }
    assert admin.get("").json()["plan"]["total"] == 160
    assert (
        d.post(
            "live/action",
            json={
                "action": "report",
                "target": "A",
                "reason": "Bay occupied",
                "revision": s["revision"],
                "route_version": 1,
                "request_id": "old-route",
            },
        ).status_code
        == 409
    )


def test_no_candidate_preserves_manifest(api):
    admin, d = api
    cmd(d, "start")
    d.post("location", json=location())
    for i in "AC":
        admin.post("bay", json=dict(bay(i), permitted=False))
    s = cmd(d, "route")
    after = cmd(d, "report", "B", "Bay occupied")
    assert after["phase"] == "BLOCKED" and not after["reservation"]
    assert s["assignment"] == after["assignment"]
    assert after["location"] == s["location"]
    assert after["error"] and after["events"][1]["kind"] == "parking"


def test_manual_and_heavy(api):
    admin, d = api
    cmd(d, "start")
    r = d.post("location", json=location(source="MANUAL", accuracy=None))
    assert r.json()["location"]["source"] == "MANUAL"
    s = admin.get("").json()
    s["assignment"]["kg"] = 1
    with pytest.raises(RoutingError, match="handling policy"):
        live.recommend(s, time.time())


def test_observation_rules():
    b = dict(bay("B"), observed=100, vehicle="V1")
    s = {"assignment": manifest, "excluded": {}}
    assert live.eligible(s, b, 100)
    assert not live.eligible(s, b, 1900)
    assert not live.eligible(s, dict(b, vehicle="V2"), 100)
    assert not live.eligible(s, dict(b, status="UNKNOWN"), 100)


def test_restart_drops_geography_and_requires_replan(monkeypatch):
    from sqlalchemy import create_engine

    engine = create_engine("sqlite://")
    monkeypatch.setattr(live, "db", engine)
    s = live.read()
    s.update(
        assignment=manifest,
        plan={"road": {"polyline": "private"}},
        location=location(),
        reservation="A",
        phase="DRIVING",
    )
    live.save(s)
    restored = live.read()
    assert restored["location"] is None and restored["plan"] is None
    assert restored["phase"] == "BLOCKED" and restored["reservation"] is None
    assert restored["assignment"] == manifest
    engine.dispose()


def test_session_replacement_revokes_old_phone(api):
    admin, d = api
    cmd(d, "start")
    d.post("location", json=location())
    code = admin.post("pair").json()
    assert d.post("live/pair", json={"token": code["token"]}).is_success
    assert d.get("live/me").status_code == 401
    assert admin.get("").json()["location"] is None


def test_benchmark_only_paired_seeds(monkeypatch):
    from . import main
    from .domain import Config

    def fake(c):
        return {
            "runs": [
                {
                    "method": m,
                    "metrics": {
                        "total": 100 if m == 1 else (150 if c.seed == 1 else 20),
                        "p90": 0,
                        "unserved": int(c.seed == 2 and m == 1),
                    },
                }
                for m in main.methods
            ]
        }

    job = {"rows": []}
    monkeypatch.setitem(main.jobs, "paired-test", job)
    monkeypatch.setattr(main, "init", fake)
    main.benchmark("paired-test", Config(seed=1), 2)
    assert job["summary"][1]["paired"] == 1
    assert job["summary"][1]["improvement"] == -50


def test_cookie_code_and_revocation(api, monkeypatch):
    admin, d = api
    monkeypatch.setattr(live.secrets, "randbelow", lambda _: 7)
    ticket = admin.post("pair").json()
    assert ticket["code"] == "000007"
    d.headers.pop("authorization")
    d.headers["X-ParkRoute-Session"] = "cookie"
    result = d.post("live/pair", json={"token": ticket["code"]})
    assert result.json() == {"connected": True}
    assert "HttpOnly" in result.headers["set-cookie"]
    assert d.get("live/me").is_success
    assert d.post("live/pair", json={"token": ticket["token"]}).status_code == 401
    s = d.get("live/me").json()
    assert d.post(
        "live/action",
        json={
            "route_version": s["route_version"],
            "revision": s["revision"],
            "request_id": "log-out-001",
            "action": "logout",
        },
    ).is_success
    assert d.get("live/me").status_code == 401


def test_pair_attempt_limit_and_expiry(api, monkeypatch):
    admin, d = api
    ticket = admin.post("pair").json()
    for _ in range(5):
        assert d.post("live/pair", json={"token": "incorrect"}).status_code == 401
    assert d.post("live/pair", json={"token": ticket["code"]}).status_code == 429
    assert d.post("live/pair", json={"token": ticket["token"]}).is_success
    fresh = admin.post("pair").json()
    monkeypatch.setattr(live.time, "time", lambda: fresh["expires"] + 1)
    for k in ("token", "code"):
        assert d.post("live/pair", json={"token": fresh[k]}).status_code == 401


def test_dispatch_validation_messages():
    first = manifest["stops"][0]
    second = dict(first, id="D2")
    values = dict(manifest, vehicle="1234", payload=20, kg=10, packages=7, meters=1)
    live.Assignment(**values)
    with pytest.raises(ValueError, match="Stops 1 and 2 share reference D"):
        live.Assignment(**dict(values, stops=[first, first]))
    with pytest.raises(ValueError, match="Total weight 10 kg exceeds vehicle payload 9 kg"):
        live.Assignment(**dict(values, stops=[first, second], payload=9))
    live.Assignment(**dict(values, stops=[dict(first, weight=0.1), dict(second, weight=0.2)], payload=0.3))
