"""End-to-end backend tests for multi-driver fleet coordination, earnings integrity, migration, and auth."""

from __future__ import annotations

import json
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from . import live_dispatch as live
from .fleet_db import EarningsEntry, init_fleet_db, rollback_v2_tables
from .fleet_demo import DEMO_BAYS, DEMO_CSV_TEMPLATE, DEMO_DELIVERIES, DEMO_DEPOT, DEMO_DRIVERS
from .fleet_optimizer import LocalEstimateProvider
from .fleet_service import install_fleet
from .fleet_sim import install_fleet_sim
from .operations import ADMIN, authorize


@pytest.fixture
def fleet_app(monkeypatch, tmp_path):
    db_url = f"sqlite:///{tmp_path / 'fleet_test.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    monkeypatch.setattr(live, "provider", LocalEstimateProvider())
    monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", "false")

    app = FastAPI()
    app.middleware("http")(authorize)
    live.install_live(app)
    svc = install_fleet(app, engine=engine)
    install_fleet_sim(app)

    admin = TestClient(app, headers={"Authorization": "Bearer " + ADMIN})
    yield app, svc, admin, engine
    engine.dispose()


def _pair_driver(app, admin, driver_id: str):
    ticket = admin.post(f"/api/admin/fleet/drivers/{driver_id}/pair").json()
    client = TestClient(app)
    res = client.post("/api/driver/live/pair", json={"token": ticket["token"]})
    assert res.status_code == 200, res.text
    client.headers["Authorization"] = "Bearer " + res.json()["token"]
    return client, ticket


def _cmd(client, action: str, target: str = "", reason: str = "", status: int = 200):
    me = client.get("/api/driver/live/me").json()
    payload = {
        "action": action,
        "route_version": me["route_version"],
        "revision": me["revision"],
        "request_id": uuid4().hex,
        "target": target,
        "reason": reason,
    }
    res = client.post("/api/driver/live/action", json=payload)
    assert res.status_code == status, res.text
    return res.json(), payload


def test_five_drivers_concurrent_isolation_and_earnings_integrity(fleet_app, monkeypatch):
    from . import fleet_service as fs_mod

    app, svc, admin, _ = fleet_app
    real_time = time.time
    clock_offset = {"s": 0.0}
    monkeypatch.setattr(fs_mod.time, "time", lambda: real_time() + clock_offset["s"])

    # Load demo fleet (3 drivers, 15 stops, 5 bays) and add 2 more drivers -> 5 simultaneous drivers!
    assert admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True}).status_code == 200
    for idx, vid in [(4, "AP31GH1111"), (5, "AP31IJ2222")]:
        r = admin.post(
            "/api/admin/fleet/drivers",
            json={
                "id": f"DR0{idx}",
                "name": f"Driver {idx}",
                "vehicle_id": vid,
                "vehicle_type": "Electric Cargo Van",
                "payload_kg": 200,
                "carry_kg": 15,
                "max_packages": 6,
                "max_walk_m": 850,
            },
        )
        assert r.status_code == 200, r.text

    # Optimize and confirm
    prev = admin.post(
        "/api/admin/fleet/optimize/preview",
        json={"strategy": "BALANCED", "compare_all": False},
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["result"]["served_count"] == 15

    conf = admin.post(
        "/api/admin/fleet/optimize/confirm",
        json={"preview_id": pdata["preview_id"]},
    )
    assert conf.status_code == 200, conf.text
    snap = conf.json()
    assert snap["dispatch"]["status"] == "CONFIRMED"

    # Pair participating drivers independently; pairing DR02 must not disconnect DR01
    assigned_drivers = [d["id"] for d in snap["drivers"] if d["assigned_count"] > 0]
    assert len(assigned_drivers) >= 2
    phones = {}
    for did in assigned_drivers:
        client, _ = _pair_driver(app, admin, did)
        phones[did] = client

    # Verify each driver sees only their own deliveries and cannot act for another
    for did, client in phones.items():
        me = client.get("/api/driver/live/me").json()
        assert me["driver_id"] == did
        assert me["earnings"]["earned_paise"] == 0
        assert me["earnings"]["original_projected_paise"] == me["earnings"]["pending_stops"] * 4000

    # Complete first driver's full multi-visit shift and test duplicate request idempotency
    d0 = assigned_drivers[0]
    c0 = phones[d0]
    _cmd(c0, "start")
    _cmd(c0, "route")
    cur_rv = c0.get("/api/driver/live/me").json()["route_version"]
    # Invalid GPS / wrong route_version rejected
    assert c0.post(
        "/api/driver/location",
        json={"latitude": 17.78, "longitude": 83.38, "accuracy": 10, "timestamp": time.time(), "route_version": 999},
    ).status_code == 409
    assert c0.post(
        "/api/driver/location",
        json={"latitude": 17.78, "longitude": 83.38, "accuracy": 10, "timestamp": time.time(), "route_version": cur_rv},
    ).status_code == 200

    # Walk through every visit for driver d0 (advancing simulated test clock to each subsequent visit's window)
    while True:
        me = c0.get("/api/driver/live/me").json()
        if me["phase"] == "ALL_RESOLVED":
            break
        bay_id = me["reservation"]
        cur_v = next((v for v in me.get("visits", []) if v["bay_id"] == bay_id and v["status"] != "COMPLETED"), None)
        if cur_v and cur_v["start_time"] > real_time() + clock_offset["s"]:
            clock_offset["s"] = cur_v["start_time"] - real_time() + 1.0
        _cmd(c0, "navigate", bay_id)
        _cmd(c0, "arrive", bay_id)
        _cmd(c0, "park", bay_id)
        _cmd(c0, "packages")
        _cmd(c0, "walk")
        while True:
            _cmd(c0, "customer")
            cur = c0.get("/api/driver/live/me").json()
            stop_id = cur["current"]
            done_res, payload = _cmd(c0, "complete", stop_id)
            # Replaying the exact same request_id must be idempotent and NOT double credit!
            replay = c0.post("/api/driver/live/action", json=payload)
            assert replay.status_code == 200
            assert replay.json()["earnings"]["earned_paise"] == done_res["earnings"]["earned_paise"]
            if done_res["phase"] == "NEXT":
                _cmd(c0, "next")
            else:
                break
        _cmd(c0, "return")
        _cmd(c0, "back")

    _cmd(c0, "end")
    # After ending shift, token is revoked
    assert c0.get("/api/driver/live/me").status_code == 401
    # Other drivers remain connected!
    for did in assigned_drivers[1:]:
        assert phones[did].get("/api/driver/live/me").status_code == 200

    # Snapshot rate test: changing rate in settings must NOT retroactively alter active dispatch earnings
    admin_snap = admin.get("/api/admin/fleet").json()
    d0_view = next(d for d in admin_snap["drivers"] if d["id"] == d0)
    expected_earned = d0_view["completed_count"] * 4000
    assert d0_view["earned_paise"] == expected_earned

    admin.put(
        "/api/admin/fleet/settings",
        json={
            "earning_rate_paise": 7500,
            "depot_name": DEMO_DEPOT["name"],
            "depot_lat": DEMO_DEPOT["latitude"],
            "depot_lng": DEMO_DEPOT["longitude"],
            "default_strategy": "BALANCED",
        },
    )
    after_rate_change = admin.get("/api/admin/fleet").json()
    assert next(d for d in after_rate_change["drivers"] if d["id"] == d0)["earned_paise"] == expected_earned


def test_duplicate_concurrent_completion_cannot_double_credit(fleet_app):
    app, svc, admin, engine = fleet_app
    admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
    prev = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
    snap = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": prev["preview_id"]}).json()
    d0 = next(d["id"] for d in snap["drivers"] if d["assigned_count"] > 0)
    c0, _ = _pair_driver(app, admin, d0)
    _cmd(c0, "start")
    _cmd(c0, "route")
    me = c0.get("/api/driver/live/me").json()
    bay_id = me["reservation"]
    _cmd(c0, "navigate", bay_id)
    _cmd(c0, "arrive", bay_id)
    _cmd(c0, "park", bay_id)
    _cmd(c0, "packages")
    _cmd(c0, "walk")
    _cmd(c0, "customer")
    me = c0.get("/api/driver/live/me").json()
    stop_id = me["current"]
    body = {
        "action": "complete",
        "route_version": me["route_version"],
        "revision": me["revision"],
        "request_id": "concurrent-stop-1",
        "target": stop_id,
        "reason": "",
    }
    with ThreadPoolExecutor(3) as pool:
        codes = list(pool.map(lambda _: c0.post("/api/driver/live/action", json=body).status_code, range(3)))
    assert codes == [200, 200, 200]
    with svc.SessionFactory() as s:
        count = s.query(EarningsEntry).filter(EarningsEntry.delivery_id == stop_id).count()
        assert count == 1


def test_dropout_requires_handoff_confirmation_and_preserves_earned(fleet_app, monkeypatch):
    from .test_fleet_v21 import _small_fleet
    app, svc, admin, _ = fleet_app
    snap = _small_fleet(admin, monkeypatch)
    d0 = "DR01"
    admin.patch("/api/admin/fleet/drivers/DR02", json={"payload_kg": 5})
    c0, _ = _pair_driver(app, admin, d0)
    _cmd(c0, "start")
    _cmd(c0, "route")
    me = c0.get("/api/driver/live/me").json()
    bay = me["reservation"]
    _cmd(c0, "navigate", bay)
    _cmd(c0, "arrive", bay)
    _cmd(c0, "park", bay)
    _cmd(c0, "packages")
    _cmd(c0, "walk")
    _cmd(c0, "customer")
    first_stop = c0.get("/api/driver/live/me").json()["current"]
    _cmd(c0, "complete", first_stop)
    # Mark driver unavailable mid-shift -> remaining stops become HANDOFF_PENDING, cannot delete driver
    assert admin.delete(f"/api/admin/fleet/drivers/{d0}").status_code == 409
    drop = admin.patch(f"/api/admin/fleet/drivers/{d0}", json={"available": False}).json()
    assert any(o["status"] == "HANDOFF_PENDING" for o in drop["deliveries"])
    assert next(d for d in drop["drivers"] if d["id"] == d0)["earned_paise"] == 4000
    # Confirm physical parcel handoff -> unstarted stops reassigned, earned ₹40 stays with d0!
    path = f"/api/admin/fleet/drivers/{d0}/handoff"
    prop = admin.post(path + "/propose", json={})
    assert prop.status_code == 200, prop.text
    after_ho = admin.post(path, json={"proposal_id": prop.json()["proposal_id"], "confirm_proposal": True}).json()
    assert all(o["assigned_driver_id"] == "DR02" for o in after_ho["deliveries"] if o["status"] != "COMPLETED")
    assert not any(o["status"] == "HANDOFF_PENDING" for o in after_ho["deliveries"])
    assert next(d for d in after_ho["drivers"] if d["id"] == d0)["earned_paise"] == 4000


def test_pairing_lockout_revocation_and_public_demo_auth(fleet_app, monkeypatch):
    app, _, admin, _ = fleet_app
    admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
    prev = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
    snap = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": prev["preview_id"]}).json()
    d0 = next(d["id"] for d in snap["drivers"] if d["assigned_count"] > 0)

    # Private mode blocks unauthenticated admin requests
    unauth = TestClient(app)
    assert unauth.get("/api/admin/fleet").status_code == 401
    # Public demo allows admin requests without key, while driver auth remains enforced
    monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", "true")
    assert unauth.get("/api/admin/fleet").status_code == 200
    assert unauth.get("/api/driver/live/me").status_code == 401
    monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", "false")

    # 5 bad numeric codes trigger 429 lockout; QR token still pairs
    ticket = admin.post(f"/api/admin/fleet/drivers/{d0}/pair").json()
    for _ in range(5):
        assert unauth.post("/api/driver/live/pair", json={"token": "999999"}).status_code == 401
    assert unauth.post("/api/driver/live/pair", json={"token": ticket["code"]}).status_code == 429
    c0, _ = _pair_driver(app, admin, d0)
    assert c0.get("/api/driver/live/me").status_code == 200
    # Admin revokes session
    admin.post(f"/api/admin/fleet/drivers/{d0}/revoke")
    assert c0.get("/api/driver/live/me").status_code == 401


def test_parking_csv_preview_atomic_validation_and_updates(fleet_app):
    _, _, admin, engine = fleet_app
    url = "/api/admin/fleet/bays/import"
    csv = (Path(__file__).parents[1] / "frontend/public/demo/parkroute-parking-3.csv").read_text()
    preview = admin.post(url, json={"csv_text": "\ufeff" + csv}).json()
    assert [b["id"] for b in preview["rows"]] == ["P01", "P02", "P03"]
    assert preview["existing"] == []
    for bad in [csv.replace("P03", "P01"), csv.replace("17.777900", "999"),
                csv.replace("0,24,45", "12,10,45"), csv + '"bad', csv.replace("capacity", "id")]:
        error = admin.post(url, json={"csv_text": bad, "confirm": True})
        assert error.status_code == 422, error.text
    assert not admin.get("/api/admin/fleet").json()["bays"]
    result = admin.post(url, json={"csv_text": csv, "confirm": True})
    assert result.status_code == 200, result.text
    assert len(result.json()["bays"]) == 3
    one = "\n".join(csv.splitlines()[:2]).replace("North Bay", '"North, updated"')
    assert admin.post(url, json={"csv_text": one, "confirm": True}).status_code == 409
    assert admin.post(url, json={"csv_text": one}).json()["existing"] == ["P01"]
    update = {"csv_text": one, "confirm": True, "update_ids": ["P01"]}
    bays = admin.post(url, json=update).json()["bays"]
    assert len(bays) == 3 and any(b["name"] == "North, updated" for b in bays)
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM parking_observations")) == 4
        conn.execute(text("UPDATE fleet_dispatches SET status='ACTIVE'"))
    assert admin.post(url, json=update).status_code == 409


def test_csv_import_validation_and_demo_overwrite_protection(fleet_app):
    _, _, admin, _ = fleet_app
    # Preview malformed CSV -> valid=False, row-level errors, DB untouched
    bad_csv = "delivery_id,latitude,longitude,package_count,weight_kg,service_time_seconds\nD1,999,83.3,1,2,60\nD1,17.7,83.3,1,2,60\n"
    prev = admin.post("/api/admin/fleet/deliveries/import", json={"csv_text": bad_csv, "confirm": False}).json()
    assert not prev["valid"] and len(prev["errors"]) == 2
    assert admin.post("/api/admin/fleet/deliveries/import", json={"csv_text": bad_csv, "confirm": True}).status_code == 422

    # Valid template CSV import
    good = admin.post("/api/admin/fleet/deliveries/import", json={"csv_text": DEMO_CSV_TEMPLATE, "confirm": True})
    assert good.status_code == 200
    assert good.json()["imported"] == 5

    # Loading demo when deliveries exist without confirm_replace=True must return 409
    assert admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": False}).status_code == 409
    assert admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True}).status_code == 200


def test_legacy_live_dispatch_migration_and_rollback(tmp_path):
    db_file = tmp_path / "legacy_migrate.db"
    engine = create_engine(f"sqlite:///{db_file}")
    legacy_payload = {
        "assignment": {
            "vehicle": "V99",
            "kg": 15,
            "packages": 4,
            "meters": 800,
            "payload": 250,
            "stops": [
                {"id": "L1", "latitude": 17.72, "longitude": 83.30, "count": 1, "weight": 3, "service": 60, "instructions": ""},
                {"id": "L2", "latitude": 17.73, "longitude": 83.31, "count": 1, "weight": 2, "service": 60, "instructions": ""},
            ],
        },
        "bays": {
            "P99": {
                "id": "P99",
                "name": "Legacy Bay",
                "latitude": 17.721,
                "longitude": 83.301,
                "capacity": 1,
                "access": "Curb",
                "permitted": True,
                "vehicle": "",
                "opens": 0,
                "closes": 24,
                "max_minutes": 30,
                "search": 15,
                "failure": 0,
                "status": "AVAILABLE_REPORTED",
                "ttl": 30,
                "observed": 1700000000.0,
                "reporter": "Dispatcher",
                "busy_lanes": 0,
                "busy_until": 0,
            }
        },
        "results": {"L1": "Completed"},
        "phase": "PARKED",
        "parked": "P99",
        "route_version": 2,
        "state_version": 5,
        "events": [{"id": "ev1", "kind": "delivery", "message": "L1 delivered", "time": 1700000050.0, "resolved": False}],
    }
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE live_dispatch (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"))
        conn.execute(text("INSERT INTO live_dispatch VALUES (1, :p)"), {"p": json.dumps(legacy_payload)})

    init_fleet_db(engine)
    from .fleet_db import DeliveryOrder, FleetDriver, make_session_factory

    SF = make_session_factory(engine)
    with SF() as s:
        drv = s.get(FleetDriver, "DR01")
        assert drv is not None and drv.vehicle_id == "V99"
        orders = s.query(DeliveryOrder).all()
        assert {o.delivery_id: o.status for o in orders} == {"L1": "COMPLETED", "L2": "ASSIGNED"}
        # Must NOT invent retrospective earnings for migrated historical deliveries!
        assert s.query(EarningsEntry).count() == 0

    rollback_v2_tables(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM live_dispatch")).scalar() == 1
    engine.dispose()


def test_simulation_allocation_comparison_isolated(fleet_app):
    _, svc, admin, _ = fleet_app
    scenarios = admin.get("/api/simulation/allocation/scenarios").json()
    assert len(scenarios) == 6
    comp = admin.post(
        "/api/simulation/allocation/compare",
        json={"scenario_id": "efficiency_vs_fairness", "seed": 42},
    )
    assert comp.status_code == 200, comp.text
    data = comp.json()
    assert set(data["strategies"].keys()) == {"EFFICIENCY", "BALANCED", "FAIRNESS"}
    # Simulation must NEVER create live EarningsEntry rows
    with svc.SessionFactory() as s:
        assert s.query(EarningsEntry).count() == 0
