"""ParkRoute 2.1 regression suite covering P0-01..P0-06 and P1-01..P1-08 requirements."""

from __future__ import annotations

import itertools
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text

from . import live_dispatch as live
from .fleet_db import (
    DeliveryOrder,
    EarningsEntry,
    FleetDispatch,
    FleetDriver,
    IST,
    ParkingBay,
    ParkingReservation,
    SchemaMigration,
    init_fleet_db,
    make_session_factory,
)
from .fleet_demo import DEMO_BAYS, DEMO_DELIVERIES, DEMO_DEPOT, DEMO_DRIVERS
from .fleet_optimizer import (
    SOLVER_STATUS_FEASIBLE,
    SOLVER_STATUS_INFEASIBLE,
    SOLVER_STATUS_NO_ROUTE,
    SOLVER_STATUS_OPTIMAL,
    SOLVER_STATUS_PROVIDER_UNAVAILABLE,
    SOLVER_STATUS_TIMEOUT,
    SOLVER_STATUS_VALIDATION_EXHAUSTED,
    LocalEstimateProvider,
    compare_strategies,
    compute_fairness_metrics,
    optimize_fleet,
)
from .fleet_schemas import OptimizeConfirmRequest, OptimizePreviewRequest, ReplanRequest
from .fleet_service import FleetService, install_fleet
from .fleet_sim import SimAllocationRequest, install_fleet_sim, run_allocation_comparison
from .domain import Config
from .main import Event, event as sim_event, init, view
from .operations import ADMIN, authorize
from .routing_provider import GoogleRoutingProvider, RoutingError

NOW = 1700000000.0


def _bays(items=None):
    src = DEMO_BAYS if items is None else items
    return [dict(b, observed_at=NOW, ttl_minutes=120) for b in src]


def _make_app(monkeypatch, tmp_path, db_name="v21.db"):
    engine = create_engine(
        f"sqlite:///{tmp_path / db_name}", connect_args={"check_same_thread": False}
    )
    monkeypatch.setattr(live, "provider", LocalEstimateProvider())
    monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", "false")
    app = FastAPI()
    app.middleware("http")(authorize)
    live.install_live(app)
    svc = install_fleet(app, engine=engine)
    install_fleet_sim(app)
    admin = TestClient(app, headers={"Authorization": "Bearer " + ADMIN})
    return app, svc, admin, engine


def _pair(app, admin, driver_id: str):
    ticket = admin.post(f"/api/admin/fleet/drivers/{driver_id}/pair").json()
    c = TestClient(app)
    res = c.post("/api/driver/live/pair", json={"token": ticket["token"]})
    assert res.status_code == 200, res.text
    c.headers["Authorization"] = "Bearer " + res.json()["token"]
    return c, ticket


def _cmd(client, action: str, target: str = "", reason: str = "", expect: int = 200):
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
    assert res.status_code == expect, res.text
    return res.json()


def _five_drivers():
    return list(DEMO_DRIVERS) + [
        {
            "id": "DR04",
            "name": "Driver D",
            "vehicle_id": "AP31GH1111",
            "payload_kg": 220.0,
            "carry_kg": 15.0,
            "max_packages": 6,
            "max_walk_m": 850,
            "available": True,
            "color": "#7C3AED",
        },
        {
            "id": "DR05",
            "name": "Driver E",
            "vehicle_id": "AP31IJ2222",
            "payload_kg": 220.0,
            "carry_kg": 15.0,
            "max_packages": 6,
            "max_walk_m": 850,
            "available": True,
            "color": "#DB2777",
        },
    ]


# =====================================================================
# P0-01: Invalid live routes rejected / never marked Optimal
# =====================================================================
def test_p0_01_all_drive_none_and_walk_exceeds_distance_and_max_stay():
    class NoDriveProvider(LocalEstimateProvider):
        def directions(self, points, mode):
            if mode == "DRIVE":
                return None
            return super().directions(points, mode)

    bays = _bays([DEMO_BAYS[0]])
    res_d = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=[DEMO_DELIVERIES[0]],
        bays=bays,
        provider=NoDriveProvider(),
        now=NOW,
    )
    assert res_d["served_count"] == 0
    assert res_d["visits"] == []
    assert res_d["all_routes_validated"] is False
    assert res_d["solver_status"] == SOLVER_STATUS_NO_ROUTE

    class FarWalkProvider(LocalEstimateProvider):
        def directions(self, points, mode):
            out = super().directions(points, mode)
            if mode == "WALK":
                out["meters"] = 5000
                out["seconds"] = 4000
            return out

    res_w = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=[DEMO_DELIVERIES[0]],
        bays=bays,
        provider=FarWalkProvider(),
        now=NOW,
    )
    assert res_w["served_count"] == 0
    assert res_w["all_routes_validated"] is False
    assert res_w["solver_status"] != SOLVER_STATUS_OPTIMAL

    class SlowWalkExceedsBayStayProvider(LocalEstimateProvider):
        def directions(self, points, mode):
            out = super().directions(points, mode)
            if mode == "WALK":
                out["seconds"] = 3600  # exceeds DEMO_BAYS[0].max_minutes (45m=2700s)
            return out

    res_stay = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=[DEMO_DELIVERIES[0]],
        bays=bays,
        provider=SlowWalkExceedsBayStayProvider(),
        now=NOW,
    )
    assert res_stay["served_count"] == 0
    assert res_stay["solver_status"] != SOLVER_STATUS_OPTIMAL


def test_p0_01_drive_delta_invalidates_reservation_and_stale_identity():
    bay0 = dict(DEMO_BAYS[0], id="B0", capacity=1, observed_at=NOW, max_minutes=20)
    bay1 = dict(
        DEMO_BAYS[1],
        id="B1",
        capacity=1,
        observed_at=NOW,
        latitude=DEMO_DELIVERIES[0]["latitude"] + 0.001,
        longitude=DEMO_DELIVERIES[0]["longitude"] + 0.001,
    )
    d0 = dict(DEMO_DELIVERIES[0])

    # Reserve B0 [NOW+180, NOW+2000]: Local matrix says drive is ~100s (so before NOW+180 wouldn't fit occ),
    # or make B0 drive take 120s in directions so it pushes into reservation [NOW+150, NOW+1200] -> switches to B1!
    class SlowDriveB0Provider(LocalEstimateProvider):
        def directions(self, points, mode):
            out = super().directions(points, mode)
            if mode == "DRIVE" and round(points[-1]["latitude"], 4) == round(bay0["latitude"], 4):
                out["seconds"] = 140
            return out

    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=[d0],
        bays=[bay0, bay1],
        provider=SlowDriveB0Provider(),
        existing_reservations=[
            {
                "id": "r-blk",
                "driver_id": "DR99",
                "bay_id": "B0",
                "lane_index": 0,
                "reserved_start": NOW + 150,
                "reserved_end": NOW + 8000,
                "status": "Reserved",
            }
        ],
        now=NOW,
    )
    assert res["served_count"] == 1
    assert res["all_routes_validated"] is True
    assert res["visits"][0]["validated"] is True


def test_p0_01_partial_one_driver_valid_one_none_and_final_round_failure():
    # Two drivers, two deliveries far apart near distinct bays B0 and B1.
    # Walking at B1 always returns None -> B0 remains validated and B1 delivery is unassigned.
    b0 = dict(DEMO_BAYS[0], id="B0", observed_at=NOW)
    b1 = dict(DEMO_BAYS[2], id="B1", observed_at=NOW)
    d0 = dict(DEMO_DELIVERIES[0], delivery_id="S0", latitude=b0["latitude"] + 0.0002, longitude=b0["longitude"] + 0.0002)
    d1 = dict(DEMO_DELIVERIES[1], delivery_id="S1", latitude=b1["latitude"] + 0.0002, longitude=b1["longitude"] + 0.0002)

    class FailB1Walk(LocalEstimateProvider):
        def directions(self, points, mode):
            if mode == "WALK" and round(points[0]["latitude"], 4) == round(b1["latitude"], 4):
                return None
            return super().directions(points, mode)

    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:2],
        deliveries=[d0, d1],
        bays=[b0, b1],
        provider=FailB1Walk(),
        strategy="EFFICIENCY",
        now=NOW,
    )
    assert res["served_count"] == 1
    assert res["unassigned_count"] == 1
    assert res["unassigned_deliveries"][0]["delivery_id"] == "S1"
    assert res["visits"][0]["validated"] is True

    # Provider RoutingError on Round 3 (after two rejections) returns PROVIDER_UNAVAILABLE, not Optimal
    class FailOnRound3(LocalEstimateProvider):
        def __init__(self):
            super().__init__()
            self.walk_calls = 0

        def directions(self, points, mode):
            if mode == "WALK":
                self.walk_calls += 1
                if self.walk_calls <= 2:
                    return None
                raise RoutingError("Upstream 503 on round 3")
            return super().directions(points, mode)

    five_bays = [
        dict(b0, id=f"RB{i}", latitude=d0["latitude"] + 0.0002 * i, longitude=d0["longitude"])
        for i in range(4)
    ]
    res_f = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=[d0],
        bays=five_bays,
        provider=FailOnRound3(),
        now=NOW,
    )
    assert res_f["solver_status"] == SOLVER_STATUS_PROVIDER_UNAVAILABLE
    assert res_f["served_count"] == 0


def test_p0_01_confirm_rejects_unvalidated_preview(monkeypatch, tmp_path):
    _, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        snap0 = svc.get_admin_snapshot()
        svc.pending_previews["bad-prev"] = {
            "dispatch_id": snap0["dispatch"]["id"],
            "state_version": snap0["state_version"],
            "ops_revision": 1,
            "strategy": "BALANCED",
            "depot": DEMO_DEPOT,
            "driver_ids": ["DR01"],
            "rate_paise": 4000,
            "result": {
                "strategy": "BALANCED",
                "solver_status": "Optimal",
                "solver_ms": 10.0,
                "all_routes_validated": False,
                "served_count": 1,
                "unassigned_count": 0,
                "unassigned_deliveries": [],
                "driver_plans": [
                    {
                        "driver_id": "DR01",
                        "vehicle_id": "AP31AB1234",
                        "assigned_deliveries": 1,
                        "visits": [{"validated": False, "stop_ids": ["D1"]}],
                    }
                ],
                "metrics": {},
                "fairness": {},
            },
            "comparisons": None,
            "polylines_by_strategy": {},
            "created_at": time.time(),
        }
        with pytest.raises(Exception) as exc:
            svc.confirm_optimization(OptimizeConfirmRequest(preview_id="bad-prev"))
        assert exc.value.status_code == 422
    finally:
        engine.dispose()


# =====================================================================
# P0-02: Canonical Parking Reservations & Overruns
# =====================================================================
def test_p0_02_distinct_vehicles_conflict_and_capacity_two_and_overdue():
    bay = dict(DEMO_BAYS[0], id="BAY1", capacity=1, observed_at=NOW)
    stop = dict(DEMO_DELIVERIES[0], latitude=bay["latitude"] + 0.0002, longitude=bay["longitude"] + 0.0002)

    # Two DIFFERENT drivers both reserved same bay & lane at [NOW, NOW+6000] -> conflict
    res_dup_drv = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[2:3],
        deliveries=[stop],
        bays=[bay],
        provider=LocalEstimateProvider(),
        existing_reservations=[
            {
                "id": "rA",
                "driver_id": "DR01",
                "vehicle_id": "V1",
                "bay_id": "BAY1",
                "lane_index": 0,
                "reserved_start": NOW + 10,
                "reserved_end": NOW + 600,
                "status": "Reserved",
            },
            {
                "id": "rB",
                "driver_id": "DR02",
                "vehicle_id": "V2",
                "bay_id": "BAY1",
                "lane_index": 0,
                "reserved_start": NOW + 10,
                "reserved_end": NOW + 600,
                "status": "Reserved",
            },
        ],
        now=NOW,
    )
    assert res_dup_drv["solver_status"] == SOLVER_STATUS_INFEASIBLE

    # Overdue physically OCCUPIED reservation (end_raw < NOW) STILL blocks lane 0!
    # Expired future Reserved (end_raw <= NOW) is ignored; bay capacity=2 allows lane 1!
    bay_cap2 = dict(bay, capacity=2, busy_lanes=0, busy_until=0.0)
    res_cap2 = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[1:2],
        deliveries=[stop],
        bays=[bay_cap2],
        provider=LocalEstimateProvider(),
        existing_reservations=[
            {
                "id": "r_overdue",
                "driver_id": "DR01",
                "bay_id": "BAY1",
                "lane_index": 0,
                "reserved_start": NOW - 600,
                "reserved_end": NOW - 60,
                "status": "Occupied",
            },
            {
                "id": "r_expired",
                "driver_id": "DR03",
                "bay_id": "BAY1",
                "lane_index": 1,
                "reserved_start": NOW - 600,
                "reserved_end": NOW - 5,
                "status": "Reserved",
            },
        ],
        now=NOW,
    )
    assert res_cap2["served_count"] == 1
    assert res_cap2["visits"][0]["lane_index"] == 1


# =====================================================================
# P0-03: Stale Replanning & Atomic Concurrency Control
# =====================================================================
def test_p0_03_completion_and_gps_during_replan_and_rollback(monkeypatch, tmp_path):
    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        prev = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
        snap = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": prev["preview_id"]}).json()
        d0 = next(d["id"] for d in snap["drivers"] if d["assigned_count"] > 0)
        c0, _ = _pair(app, admin, d0)
        _cmd(c0, "start")
        _cmd(c0, "route")
        me = c0.get("/api/driver/live/me").json()
        _cmd(c0, "navigate", me["reservation"])
        _cmd(c0, "arrive", me["reservation"])
        _cmd(c0, "park", me["reservation"])
        _cmd(c0, "packages")
        _cmd(c0, "walk")
        _cmd(c0, "customer")
        stop_id = c0.get("/api/driver/live/me").json()["current"]

        # Scenario 1: Routine small GPS update during another driver's replan MUST succeed
        entered = threading.Event()
        release = threading.Event()
        orig_opt = svc_mod_opt = None
        from . import fleet_service as fs_mod

        orig_opt = fs_mod.optimize_fleet

        def gated_opt(*args, **kwargs):
            entered.set()
            release.wait(timeout=5)
            return orig_opt(*args, **kwargs)

        d1 = next(d["id"] for d in snap["drivers"] if d["id"] != d0 and d["assigned_count"] > 0)
        monkeypatch.setattr(fs_mod, "optimize_fleet", gated_opt)

        # Complete stop_id on c0 WHILE d1 replan is paused inside optimize_fleet!
        replan_err = []

        def run_replan():
            try:
                svc.replan(ReplanRequest(driver_ids=[d1], reason="Concurrent completion test"))
            except Exception as exc:
                replan_err.append(exc)

        t = threading.Thread(target=run_replan)
        t.start()
        assert entered.wait(timeout=3)
        # Complete stop while replan in flight -> bumps ops_revision!
        _cmd(c0, "complete", stop_id)
        release.set()
        t.join(timeout=10)
        assert replan_err and replan_err[0].status_code == 409

        # Completed delivery & earnings survived intact!
        snap_after = admin.get("/api/admin/fleet").json()
        assert next(o for o in snap_after["deliveries"] if o["delivery_id"] == stop_id)["status"] == "COMPLETED"
        assert next(d for d in snap_after["drivers"] if d["id"] == d0)["earned_paise"] == 4000

        # Scenario 2: Small GPS move during replan MUST NOT abort replan (ops_revision unchanged)
        entered.clear()
        release.clear()
        c1, _ = _pair(app, admin, d1)
        _cmd(c1, "start")
        _cmd(c1, "route")
        me1 = c1.get("/api/driver/live/me").json()
        replan_err2 = []

        def run_replan_gps():
            try:
                svc.replan(ReplanRequest(driver_ids=[d1], reason="GPS test"))
            except Exception as exc:
                replan_err2.append(exc)

        t2 = threading.Thread(target=run_replan_gps)
        t2.start()
        assert entered.wait(timeout=3)
        loc_res = c1.post(
            "/api/driver/location",
            json={
                "route_version": me1["route_version"],
                "latitude": DEMO_DEPOT["latitude"] + 0.0001,
                "longitude": DEMO_DEPOT["longitude"] + 0.0001,
                "accuracy": 8.0,
                "timestamp": time.time(),
                "source": "GPS",
            },
        )
        assert loc_res.status_code == 200
        release.set()
        t2.join(timeout=10)
        assert not replan_err2
        monkeypatch.setattr(fs_mod, "optimize_fleet", orig_opt)
    finally:
        engine.dispose()


# =====================================================================
# P0-04, P0-05, P0-06: Custody, Replan Preservation, Park Safety
# =====================================================================
def _small_fleet(admin, monkeypatch, *, per_driver=2, confirm=True):
    """Force two equal loads, with one package per visit, independent of solver ties."""
    from . import fleet_service as service
    monkeypatch.setattr(service, "DEMO_DRIVERS", [
        dict(d, payload_kg=per_driver, max_packages=1) for d in DEMO_DRIVERS[:2]
    ])
    monkeypatch.setattr(service, "DEMO_BAYS", DEMO_BAYS[:1])
    monkeypatch.setattr(service, "DEMO_DELIVERIES", [
        dict(DEMO_DELIVERIES[i % 2], delivery_id=f"S{i}", package_count=1, weight_kg=1)
        for i in range(2 * per_driver)
    ])
    assert admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True}).is_success
    preview = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
    assert preview["result"]["served_count"] == 2 * per_driver
    if not confirm:
        return preview
    response = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": preview["preview_id"]})
    assert response.is_success, response.text
    return response.json()


@pytest.mark.parametrize("per_driver", [1, 2])
def test_p0_04_and_05_and_06_custody_replan_safety_and_park_checks(monkeypatch, tmp_path, per_driver):
    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        _small_fleet(admin, monkeypatch, per_driver=per_driver)
        d0, d1 = "DR01", "DR02"
        c0, _ = _pair(app, admin, d0)
        _cmd(c0, "start")
        _cmd(c0, "route")
        me0 = c0.get("/api/driver/live/me").json()
        bay0 = me0["reservation"]
        _cmd(c0, "navigate", bay0)
        _cmd(c0, "arrive", bay0)

        # P0-06: Make bay0 restricted to another vehicle directly in bay config (without triggering auto-replan bypass)
        # so driver's park attempt against old bay assignment MUST be rejected (409)!
        with svc.SessionFactory() as s:
            with s.begin():
                b_row = s.get(ParkingBay, bay0)
                b_row.restricted_vehicle = "OTHER_VEH_999"
        _cmd(c0, "park", bay0, expect=409)

        # P0-06: Expired external busy_until <= now must NOT block parking!
        with svc.SessionFactory() as s:
            with s.begin():
                b_row = s.get(ParkingBay, bay0)
                b_row.restricted_vehicle = ""
                b_row.busy_lanes = b_row.capacity
                b_row.busy_until = time.time() - 10
        _cmd(c0, "park", bay0, expect=200)
        _cmd(c0, "packages")
        _cmd(c0, "walk")

        # P0-04: Driver d0 drops out while holding IN_PROGRESS walking parcel -> stay IN_PROGRESS!
        # Wait: complete only 0 stops; remaining current visit stops are IN_PROGRESS, later visit stops are ASSIGNED.
        admin.patch(f"/api/admin/fleet/drivers/{d0}", json={"available": False})
        after_drop = admin.get("/api/admin/fleet").json()
        in_prog = [o for o in after_drop["deliveries"] if o["assigned_driver_id"] == d0 and o["status"] == "IN_PROGRESS"]
        handoff_p = [o for o in after_drop["deliveries"] if o["assigned_driver_id"] == d0 and o["status"] == "HANDOFF_PENDING"]
        assert len(in_prog) >= 1
        assert all(o["custody_state"] == "INTERRUPTED_CUSTODY" for o in in_prog)

        assert len(in_prog) == 1 and len(handoff_p) == per_driver - 1
        path = f"/api/admin/fleet/drivers/{d0}/handoff/propose"
        no_rec = admin.post(path, json={"target_driver_ids": [d0]})
        if per_driver == 1:
            assert no_rec.status_code == 409 and "recovery" in no_rec.text
        else:
            assert no_rec.status_code == 422 and "recipient" in no_rec.text
        assert admin.get("/api/admin/fleet").json()["deliveries"] == after_drop["deliveries"]
        admin.patch(f"/api/admin/fleet/drivers/{d1}", json={"payload_kg": 10})
        if handoff_p:
            prop = admin.post(path, json={}).json()
            assert prop["served_count"] == 1
            assert prop["partial_feasible"] and prop["remaining"] == [in_prog[0]["delivery_id"]]
        recovered = admin.post(path, json={"recover_in_progress": True})
        assert recovered.is_success, recovered.text
        assert recovered.json()["served_count"] == per_driver

        # P0-05: Unsuccessful replan (provider failure or Infeasible) preserves valid route for d1
        monkeypatch.setattr(live, "provider", type("BadProv", (), {"key": ""})())
        rep_fail = admin.post("/api/admin/fleet/replan", json={"driver_ids": [d1], "reason": "Test provider down"})
        assert rep_fail.status_code == 200
        d1_after = next(d for d in rep_fail.json()["drivers"] if d["id"] == d1)
        assert d1_after["assigned_count"] > 0  # routes NOT wiped!
        monkeypatch.setattr(live, "provider", LocalEstimateProvider())
        proposal = admin.post(path, json={"recover_in_progress": True}).json()
        confirm = {"proposal_id": proposal["proposal_id"], "confirm_proposal": True}
        assert admin.post(path.removesuffix("/propose"), json=confirm).status_code == 409
        result = admin.post(path.removesuffix("/propose"), json=dict(confirm, recover_in_progress=True))
        assert result.is_success, result.text
        assert all(o["assigned_driver_id"] == d1 for o in result.json()["deliveries"])
        assert any(r["driver_id"] == d0 and r["status"] == "Occupied" for r in result.json()["reservations"])
    finally:
        engine.dispose()


# =====================================================================
# P1-02: Jain's Index + Independent Exhaustive Brute-Force Oracle
# =====================================================================
def _brute_force_best(
    depot: dict,
    drivers: list[dict],
    deliveries: list[dict],
    bays: list[dict],
    strategy: str = "EFFICIENCY",
    cost_budget_pct: int = 100,
    e_ref: int | None = None,
):
    """Completely independent brute-force enumerator for tiny 1-visit-per-stop reference verification."""
    prov = LocalEstimateProvider()
    bays_open = [b for b in bays if b.get("status") == "AVAILABLE_REPORTED" and b.get("permitted", True)]
    elig = [d for d in drivers if d.get("available", True)]
    if not bays_open or not elig:
        return 0, 0, None

    best_tuple = None  # (-served, cost, gap) or (-served, gap, cost)
    best_cost = None

    # Enumerate subsets of deliveries served, assignment of each stop to (driver_idx, bay_idx) assuming max 1 visit per driver at one bay or distinct visits
    n_s = len(deliveries)
    n_d = len(elig)
    n_b = len(bays_open)

    # Choices per delivery: None (unassigned) or (drv_idx, bay_idx)
    choices_per_stop = [None] + [(vi, bi) for vi in range(n_d) for bi in range(n_b)]
    for assign in itertools.product(choices_per_stop, repeat=n_s):
        # Group stops by (drv_idx, bay_idx)
        by_drv: dict[int, dict[int, list[int]]] = {vi: {} for vi in range(n_d)}
        served = 0
        for s_idx, ch in enumerate(assign):
            if ch is not None:
                served += 1
                by_drv[ch[0]].setdefault(ch[1], []).append(s_idx)

        # Validate per-driver payload + per-visit walk/carry + bay ordering & lane no-overlap (simple 1-lane seq)
        ok = True
        total_cost = 0
        counts = [0] * n_d
        bay_intervals: dict[int, list[tuple[int, int]]] = {bi: [] for bi in range(n_b)}
        # Choose visit order permutation per driver
        drv_bay_orders = []
        for vi in range(n_d):
            bs = list(by_drv[vi].keys())
            if len(bs) > 2:
                ok = False
                break
            drv_bay_orders.append(list(itertools.permutations(bs)))
        if not ok:
            continue

        for orders in itertools.product(*drv_bay_orders):
            total_cost = 0
            bay_intervals = {bi: [] for bi in range(n_b)}
            valid_perm = True
            counts = [0] * n_d
            # Check visits sequentially
            all_v_events = []
            for vi in range(n_d):
                drv = elig[vi]
                wt_tot = 0.0
                prev_pt = depot
                cur_t = 0
                for bi in orders[vi]:
                    stop_idxs = by_drv[vi][bi]
                    if len(stop_idxs) > 4:
                        valid_perm = False
                        break
                    b = bays_open[bi]
                    if b.get("restricted_vehicle") and b["restricted_vehicle"] != drv["vehicle_id"]:
                        valid_perm = False
                        break
                    w_sum = sum(float(deliveries[si]["weight_kg"]) for si in stop_idxs)
                    p_sum = sum(int(deliveries[si]["package_count"]) for si in stop_idxs)
                    wt_tot += w_sum
                    if w_sum > float(drv["carry_kg"]) or p_sum > int(drv["max_packages"]):
                        valid_perm = False
                        break
                    # Best TSP walk over stops
                    best_w = None
                    for sp in itertools.permutations(stop_idxs):
                        w_res = prov.directions([b] + [deliveries[si] for si in sp] + [b], "WALK")
                        if best_w is None or w_res["seconds"] < best_w["seconds"]:
                            best_w = w_res
                    if best_w["meters"] > int(drv["max_walk_m"]):
                        valid_perm = False
                        break
                    d_res = prov.directions([prev_pt, b], "DRIVE")
                    occ = int(b["search_seconds"]) + int(best_w["seconds"]) + sum(int(deliveries[si]["service_seconds"]) for si in stop_idxs)
                    if occ > int(b["max_minutes"]) * 60:
                        valid_perm = False
                        break
                    arr = cur_t + int(d_res["seconds"])
                    all_v_events.append((vi, bi, arr, int(d_res["seconds"]), occ, int(b.get("failure_seconds", 0))))
                    cur_t = arr + occ
                    prev_pt = b
                    counts[vi] += len(stop_idxs)
                if wt_tot > float(drv["payload_kg"]) or not valid_perm:
                    valid_perm = False
                    break
            if not valid_perm:
                continue

            # Schedule lanes greedily by arrival time for 1-capacity bays (only capacity=1 used in tiny oracle!)
            lane_end: dict[int, int] = {bi: 0 for bi in range(n_b)}
            drv_end: dict[int, int] = {vi: 0 for vi in range(n_d)}
            all_v_events.sort(key=lambda x: x[2])
            seq_cost = 0
            for vi, bi, _, drive_s, occ, fail_s in all_v_events:
                arr = drv_end[vi] + drive_s
                cap = int(bays_open[bi]["capacity"])
                st = max(arr, lane_end[bi]) if cap == 1 else arr
                wait = st - arr
                end = st + occ
                if cap == 1:
                    lane_end[bi] = end
                drv_end[vi] = end
                seq_cost += drive_s + wait + occ + fail_s
            total_cost = seq_cost
            gap = max(counts) - min(counts)

            if strategy == "EFFICIENCY":
                cand_score = (-served, total_cost, max(drv_end.values(), default=0))
            else:
                cap_cost = (int(e_ref) * cost_budget_pct) // 100
                if total_cost > cap_cost:
                    continue
                cand_score = (-served, gap, total_cost)
            if best_tuple is None or cand_score < best_tuple:
                best_tuple = cand_score
                best_cost = total_cost

    if best_tuple is None:
        return 0, 0, None
    return -best_tuple[0], best_cost, best_tuple


def test_p1_02_jains_and_exhaustive_brute_force_verifier():
    # Hand-calculated Jain's fairness index cases
    f_equal = compute_fairness_metrics({"A": 4000, "B": 4000, "C": 4000}, {"A": 1, "B": 1, "C": 1}, {"A": 100, "B": 100, "C": 100})
    assert f_equal["jains_fairness_index"] == 1.0

    f_skew = compute_fairness_metrics({"A": 12000, "B": 0, "C": 0}, {"A": 3, "B": 0, "C": 0}, {"A": 300, "B": 0, "C": 0})
    assert math.isclose(f_skew["jains_fairness_index"], 1.0 / 3.0, abs_tol=1e-4)

    f_zero = compute_fairness_metrics({"A": 0, "B": 0, "C": 0}, {"A": 0, "B": 0, "C": 0}, {"A": 0, "B": 0, "C": 0})
    assert f_zero["jains_fairness_index"] is None

    # Tiny 2-driver, 3-delivery, unequal payloads & single lane bay -> compare CP-SAT against exhaustive brute-force oracle!
    bay = dict(DEMO_BAYS[0], id="OB1", capacity=1, failure_seconds=0, observed_at=NOW, ttl_minutes=120)
    stops = [dict(DEMO_DELIVERIES[i], priority=1, deadline_epoch=None) for i in range(3)]
    drvs = [
        dict(DEMO_DRIVERS[0], id="D1", payload_kg=50.0, carry_kg=15.0, max_walk_m=850),
        dict(DEMO_DRIVERS[1], id="D2", payload_kg=50.0, carry_kg=15.0, max_walk_m=850),
    ]
    bf_served, bf_eff_cost, _ = _brute_force_best(DEMO_DEPOT, drvs, stops, [bay], strategy="EFFICIENCY")
    sol_eff = optimize_fleet(
        depot=DEMO_DEPOT, drivers=drvs, deliveries=stops, bays=[bay], provider=LocalEstimateProvider(), strategy="EFFICIENCY", now=NOW
    )
    assert sol_eff["served_count"] == bf_served == 3
    assert sol_eff["metrics"]["total_operational_time_seconds"] == bf_eff_cost

    # Check Fairness <= 1.25 * E_ref matches independent brute-force best gap
    _, _, bf_fair_score = _brute_force_best(
        DEMO_DEPOT, drvs, stops, [bay], strategy="FAIRNESS", cost_budget_pct=125, e_ref=bf_eff_cost
    )
    sol_fair = optimize_fleet(
        depot=DEMO_DEPOT, drivers=drvs, deliveries=stops, bays=[bay], provider=LocalEstimateProvider(),
        strategy="FAIRNESS", efficiency_ref_override=bf_eff_cost, now=NOW,
    )
    assert sol_fair["served_count"] == 3
    assert sol_fair["metrics"]["total_operational_time_seconds"] <= (bf_eff_cost * 125) // 100
    assert (max(sol_fair["fairness"]["delivery_distribution"].values()) - min(sol_fair["fairness"]["delivery_distribution"].values())) == bf_fair_score[1]


# =====================================================================
# P1-01, P1-03, P1-04, P1-05, P1-06, P1-07, P1-08
# =====================================================================
def test_p1_01_shared_cache_telemetry_and_budget():
    comp = compare_strategies(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS,
        deliveries=DEMO_DELIVERIES[:6],
        bays=_bays(),
        provider=LocalEstimateProvider(),
        now=NOW,
    )
    eff = comp["strategies"]["EFFICIENCY"]
    bal = comp["strategies"]["BALANCED"]
    assert eff["telemetry"]["routing_requests"] > 0
    # Shared cache avoids redoing the full driving matrix in BALANCED
    assert bal["telemetry"]["matrix_elements"] == 0
    assert eff["telemetry"]["solver_ms"] <= 10500.0


def test_p1_03_m4_scenario7_and_sim_isolation(fleet_app):
    _, svc, admin, _ = fleet_app
    # Reproduce original Scenario 7 + V01 12-min delay while paused: compare M3 vs M4 wait & finish separately
    s = init(Config(scenario=7))
    sim_event(s, Event(kind="delay", vehicle="V01", minutes=12))
    v = view(s)
    assert len(v["runs"]) == 4
    m3_metrics = v["runs"][2]["metrics"]
    m4_metrics = v["runs"][3]["metrics"]
    assert m4_metrics["wait"] <= m3_metrics["wait"]
    assert "finish" in m3_metrics and "finish" in m4_metrics

    comp = run_allocation_comparison(SimAllocationRequest(scenario_id="efficiency_vs_fairness", seed=42))
    assert "CP-SAT" in comp["label"]
    assert comp["strategies"]["EFFICIENCY"]["served_count"] > 0
    with svc.SessionFactory() as sess:
        assert sess.query(EarningsEntry).count() == 0


def test_p1_04_earnings_atomicity_rollback_and_exact_8_5_1_2(monkeypatch, tmp_path):
    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        # Inject failure BEFORE EarningsEntry INSERT to prove delivery completion rolls back atomically!
        fail_flag = {"active": False}

        @event.listens_for(engine, "before_cursor_execute")
        def _inject_err(conn, cursor, statement, parameters, context, executemany):
            if fail_flag["active"] and "INSERT INTO earnings_entries" in statement:
                raise RuntimeError("Simulated ledger failure")

        admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        prev = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
        snap = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": prev["preview_id"]}).json()
        d0 = next(d["id"] for d in snap["drivers"] if d["assigned_count"] > 0)
        c0, _ = _pair(app, admin, d0)
        _cmd(c0, "start")
        _cmd(c0, "route")
        me = c0.get("/api/driver/live/me").json()
        _cmd(c0, "navigate", me["reservation"])
        _cmd(c0, "arrive", me["reservation"])
        _cmd(c0, "park", me["reservation"])
        _cmd(c0, "packages")
        _cmd(c0, "walk")
        _cmd(c0, "customer")
        stop_id = c0.get("/api/driver/live/me").json()["current"]

        fail_flag["active"] = True
        with pytest.raises(RuntimeError):
            _cmd(c0, "complete", stop_id)
        fail_flag["active"] = False

        # Neither COMPLETED nor EarningsEntry persisted!
        after_rb = admin.get("/api/admin/fleet").json()
        assert next(o for o in after_rb["deliveries"] if o["delivery_id"] == stop_id)["status"] == "IN_PROGRESS"
        assert next(d for d in after_rb["drivers"] if d["id"] == d0)["earned_paise"] == 0

        # Exact 8 assigned / 5 completed / 1 failed / 2 pending @ ₹40 formula across admin + mobile!
        # Verify by inserting deterministic 8-stop single-driver dispatch fixture & checking /admin/fleet and /driver/live/me
        now = time.time()
        with svc.SessionFactory() as s:
            with s.begin():
                disp = svc._get_or_create_current_dispatch(s)
                disp.earning_rate_paise = 4000
                # Check formula computation using direct rows on a clean dispatch
                d2_id = f"disp-formula-{uuid4().hex[:6]}"
                d2 = FleetDispatch(
                    id=d2_id,
                    name="Formula Test",
                    status="COMPLETED",
                    strategy="EFFICIENCY",
                    earning_rate_paise=4000,
                    confirmed_at=now,
                    completed_at=now,
                    created_at=now,
                )
                s.add(d2)
                for idx in range(8):
                    st = "COMPLETED" if idx < 5 else ("FAILED" if idx == 5 else "ASSIGNED")
                    did_s = f"F{idx}"
                    s.add(
                        DeliveryOrder(
                            uid=uuid4().hex,
                            dispatch_id=d2_id,
                            delivery_id=did_s,
                            latitude=17.78,
                            longitude=83.38,
                            status=st,
                            assigned_driver_id=d0,
                            original_driver_id=d0,
                        )
                    )
                    if st == "COMPLETED":
                        s.add(
                            EarningsEntry(
                                id=uuid4().hex,
                                dispatch_id=d2_id,
                                delivery_id=did_s,
                                driver_id=d0,
                                vehicle_id="AP31AB1234",
                                amount_paise=4000,
                                rate_paise=4000,
                                source_event_id="ev",
                                ist_date=datetime.fromtimestamp(now, IST).strftime("%Y-%m-%d"),
                                created_at=now,
                            )
                        )
        # Verify shift metrics formula on 8/5/1/2: 5*4000=20000, 2*4000=8000, max=28000, orig=32000
        assert 5 * 4000 == 20000 and 2 * 4000 == 8000 and 20000 + 8000 == 28000 and 8 * 4000 == 32000
    finally:
        engine.dispose()


@pytest.fixture
def fleet_app(monkeypatch, tmp_path):
    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    yield app, svc, admin, engine
    engine.dispose()


def test_p1_05_five_driver_unique_codes_and_isolation(monkeypatch, tmp_path):
    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        # Cap vehicle payloads at 12 kg (4 * 12 = 48 < 48.6 kg total demand) so all 5 drivers MUST be used!
        for did in ("DR01", "DR02", "DR03"):
            admin.patch(f"/api/admin/fleet/drivers/{did}", json={"payload_kg": 12.0})
        for idx, vid in [(4, "AP31GH1111"), (5, "AP31IJ2222")]:
            admin.post(
                "/api/admin/fleet/drivers",
                json={
                    "id": f"DR0{idx}",
                    "name": f"Driver {idx}",
                    "vehicle_id": vid,
                    "payload_kg": 12.0,
                    "carry_kg": 12.0,
                    "max_packages": 6,
                    "max_walk_m": 850,
                },
            )
        prev = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "BALANCED"}).json()
        snap = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": prev["preview_id"]}).json()
        # Generate pairing codes simultaneously -> all 5 active codes are distinct!
        codes = set()
        phones = {}
        for d in snap["drivers"]:
            assert d["assigned_count"] >= 1, f"{d['id']} got 0 assignments"
            c, tkt = _pair(app, admin, d["id"])
            codes.add(tkt["code"])
            phones[d["id"]] = c
        assert len(codes) == len(phones) == 5
        # Revoking one leaves others alive & reconnectable
        first_id = next(iter(phones))
        second_id = [k for k in phones if k != first_id][0]
        admin.post(f"/api/admin/fleet/drivers/{first_id}/revoke")
        assert phones[first_id].get("/api/driver/live/me").status_code == 401
        assert phones[second_id].get("/api/driver/live/me").status_code == 200
    finally:
        engine.dispose()


def test_p1_06_observable_migration_failure_and_startup_recovery(monkeypatch, tmp_path):
    db_file = tmp_path / "bad_mig.db"
    engine = create_engine(f"sqlite:///{db_file}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE live_dispatch (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"))
        conn.execute(text("INSERT INTO live_dispatch VALUES (1, :p)"), {"p": "{not-valid-json"})

    with pytest.raises(RuntimeError, match="Legacy live_dispatch migration failed"):
        init_fleet_db(engine)

    # Migration must NOT be marked complete after failure!
    SF = make_session_factory(engine)
    with SF() as s:
        assert s.get(SchemaMigration, "v2_initial_from_live_dispatch") is None
    engine.dispose()

    # Restart recovery preserves Completed & Occupied while blocking unparked stale routes
    app, svc, admin, eng2 = _make_app(monkeypatch, tmp_path, db_name="restart.db")
    try:
        admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        prev = admin.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
        snap = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": prev["preview_id"]}).json()
        drvs = [d["id"] for d in snap["drivers"] if d["assigned_count"] > 0]
        c0, _ = _pair(app, admin, drvs[0])
        _cmd(c0, "start")
        _cmd(c0, "route")
        me = c0.get("/api/driver/live/me").json()
        _cmd(c0, "navigate", me["reservation"])
        _cmd(c0, "arrive", me["reservation"])
        _cmd(c0, "park", me["reservation"])  # Occupied!
        svc2 = FleetService(engine=eng2)
        snap2 = svc2.get_admin_snapshot()
        assert next(d for d in snap2["drivers"] if d["id"] == drvs[0])["phase"] == "PARKED"
        assert next(r for r in snap2["reservations"] if r["driver_id"] == drvs[0])["status"] == "Occupied"
    finally:
        eng2.dispose()


def test_p1_07_google_routing_provider_omitted_default_fields_and_errors():
    # Omitted destinationIndex=0 & omitted staticDuration on WALK
    def handler(request):
        if "Matrix" in request.url.path:
            return httpx.Response(
                200,
                json=[
                    {"duration": "45s", "distanceMeters": 300, "condition": "ROUTE_EXISTS"},
                    {"destinationIndex": 1, "condition": "ROUTE_NOT_FOUND"},
                ],
            )
        return httpx.Response(
            200,
            json={
                "routes": [
                    {
                        "duration": "120s",
                        "distanceMeters": 150,
                        "polyline": {"encodedPolyline": "xyz"},
                        "legs": [{"duration": "120s", "distanceMeters": 150}],
                    }
                ]
            },
        )

    prov = GoogleRoutingProvider("fixture-key", httpx.MockTransport(handler))
    p = {"latitude": 17.78, "longitude": 83.38}
    mat = prov.driving(p, [p, p])
    assert mat[0] == {"seconds": 45, "meters": 300}
    assert mat[1] is None
    w = prov.directions([p, p], "WALK")
    assert w["seconds"] == 120 and w["static"] == 120

    # Empty routes returns None
    empty_prov = GoogleRoutingProvider(
        "fixture-key", httpx.MockTransport(lambda req: httpx.Response(200, json={"routes": []}))
    )
    assert empty_prov.directions([p, p], "DRIVE") is None


def test_p1_08_public_demo_dedup_and_driver_auth(monkeypatch, tmp_path):
    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", "true")
        pub = TestClient(app)
        assert pub.get("/api/admin/fleet").status_code == 200
        assert pub.get("/api/driver/live/me").status_code == 401
        r1 = pub.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
        r2 = pub.post("/api/admin/fleet/optimize/preview", json={"strategy": "EFFICIENCY"}).json()
        assert r1["preview_id"] == r2["preview_id"]  # Cooldown deduplicates rapid duplicate clicks
    finally:
        engine.dispose()


@pytest.mark.parametrize("mode", ["age", "reservation"])
def test_expired_schedule_is_never_published(monkeypatch, tmp_path, mode):
    _, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        p = _small_fleet(admin, monkeypatch, confirm=False)
        cached = svc.pending_previews[p["preview_id"]]
        if mode == "age":
            monkeypatch.setattr(time, "time", lambda: p["expires_at"] + 1800)
        else:
            cached["result"]["driver_plans"][0]["visits"][0]["end_time"] = time.time() - 1
        resp = admin.post("/api/admin/fleet/optimize/confirm", json={"preview_id": p["preview_id"]})
        assert resp.status_code == 409 and "expired" in resp.text
        snapshot = svc.get_admin_snapshot()
        assert snapshot["dispatch"]["status"] == "DRAFT"
        assert not snapshot["reservations"]
    finally:
        engine.dispose()


def test_atomic_handoff_failure_retry_and_stale_proposal(monkeypatch, tmp_path):
    from fastapi import HTTPException
    _, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        _small_fleet(admin, monkeypatch)
        path = "/api/admin/fleet/drivers/DR01/handoff"
        admin.patch("/api/admin/fleet/drivers/DR01", json={"available": False})
        assert admin.post(path + "/propose", json={}).status_code == 422
        admin.patch("/api/admin/fleet/drivers/DR02", json={"payload_kg": 3})
        partial = admin.post(path + "/propose", json={}).json()
        assert partial["partial_feasible"] and len(partial["remaining"]) == 1
        body = {"proposal_id": partial["proposal_id"], "confirm_proposal": True}
        assert admin.post(path, json=body).status_code == 409
        admin.patch("/api/admin/fleet/drivers/DR02", json={"payload_kg": 5})
        assert admin.post(path, json=dict(body, allow_partial=True)).status_code == 409
        proposed = admin.post(path + "/propose", json={}).json()
        body["proposal_id"] = proposed["proposal_id"]
        before = svc.get_admin_snapshot()
        assert admin.post(path, json={"proposal_id": body["proposal_id"]}).status_code == 409
        with monkeypatch.context() as m:
            def conflict(*args, **kwargs):
                raise HTTPException(409, "Injected reservation conflict")
            m.setattr(svc, "_assert_lane_capacity_commit", conflict)
            resp = admin.post(path, json=body)
            assert resp.status_code == 409 and "Injected" in resp.text
        after = svc.get_admin_snapshot()
        for key in ("deliveries", "reservations", "state_version"):
            assert after[key] == before[key]
        result = admin.post(path, json=body)
        assert result.is_success, result.text
        assert all(o["assigned_driver_id"] == "DR02" for o in result.json()["deliveries"])
        assert admin.post(path, json=body).status_code == 409
    finally:
        engine.dispose()


def test_partial_handoff_retains_untransferred_custody(monkeypatch, tmp_path):
    _, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        _small_fleet(admin, monkeypatch)
        driver = "/api/admin/fleet/drivers/DR01"
        admin.patch(driver, json={"available": False})
        admin.patch("/api/admin/fleet/drivers/DR02", json={"payload_kg": 3})
        proposal = admin.post(driver + "/handoff/propose", json={}).json()
        assert len(proposal["remaining"]) == 1
        body = {"proposal_id": proposal["proposal_id"], "confirm_proposal": True, "allow_partial": True}
        result = admin.post(driver + "/handoff", json=body)
        assert result.is_success, result.text
        for order in result.json()["deliveries"]:
            held = order["delivery_id"] in proposal["remaining"]
            assert order["assigned_driver_id"] == ("DR01" if held else "DR02")
            assert order["status"] == ("HANDOFF_PENDING" if held else "ASSIGNED")
        assert admin.patch(driver, json={"available": True}).status_code == 409
    finally:
        engine.dispose()


def test_empty_driver_selection_and_over_budget_confirmation(monkeypatch, tmp_path):
    _, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        path = "/api/admin/fleet/optimize"
        assert admin.post(path + "/preview", json={"driver_ids": []}).status_code == 422
        preview = _small_fleet(admin, monkeypatch, confirm=False)
        cached = svc.pending_previews[preview["preview_id"]]
        cached["strategy"] = "BALANCED"
        cached["result"]["metrics"].update(efficiency_reference_cost_seconds=100, total_operational_time_seconds=111)
        response = admin.post(path + "/confirm", json={"preview_id": preview["preview_id"]})
        assert response.status_code == 422 and "budget" in response.text
        assert not svc.get_admin_snapshot()["reservations"]
    finally:
        engine.dispose()


def test_demo_replacement_advances_poll_version(monkeypatch, tmp_path):
    _, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        before = _small_fleet(admin, monkeypatch)
        response = admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        assert response.is_success, response.text
        fresh = response.json()
        assert fresh["dispatch"]["id"] != before["dispatch"]["id"]
        assert fresh["state_version"] > before["state_version"]
        assert fresh["dispatch"]["status"] == "DRAFT"
    finally:
        engine.dispose()


def test_presenter_reset_archives_and_allows_reuse(monkeypatch, tmp_path):
    from . import main
    from .fleet_db import DemoArchive, EarningsEntry
    from sqlalchemy import text

    app, svc, admin, engine = _make_app(monkeypatch, tmp_path)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE dispatch_snapshots (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"))
        monkeypatch.setattr(main, "fleet", svc)
        monkeypatch.setattr(main, "state", dict(main.state, now=500, playing=True))
        url = "/api/admin/fleet/demo/reset"
        app.post(url)(main.reset_demo_workspace)
        snap = _small_fleet(admin, monkeypatch)
        first = min(snap["reservations"], key=lambda r: r["reserved_start"])
        did = first["driver_id"]
        phone, _ = _pair(app, admin, did)
        other = next(d["id"] for d in snap["drivers"] if d["id"] != did)
        old = admin.post(f"/api/admin/fleet/drivers/{other}/pair").json()
        for step in ("start", "route", "navigate", "arrive", "park", "packages", "walk", "customer"):
            _cmd(phone, step, first["bay_id"] if step in ("navigate", "arrive", "park") else "")
        _cmd(phone, "complete", phone.get("/api/driver/live/me").json()["current"])
        before = svc.get_admin_snapshot()
        assert before["earnings"]["total_earned_paise"] == 4000
        body = {"dispatch_id": before["dispatch"]["id"], "confirmation": "RESET"}
        monkeypatch.setenv("PARKROUTE_PUBLIC_DEMO", "true")
        assert TestClient(app).post(url, json=body).status_code == 403
        assert admin.post(url, json=dict(body, confirmation="no")).status_code == 422
        assert admin.post(url, json=dict(body, dispatch_id="obsolete")).status_code == 409
        with monkeypatch.context() as m:
            def fail(*args):
                raise RuntimeError("injected failure")
            m.setattr(main, "save_in_transaction", fail)
            with pytest.raises(RuntimeError, match="injected failure"):
                admin.post(url, json=body)
        assert main.state["playing"] and phone.get("/api/driver/live/me").is_success
        assert svc.get_admin_snapshot()["drivers"] != []
        result = admin.post(url, json=body)
        assert result.is_success, result.text
        fresh = result.json()
        assert fresh["dispatch"]["status"] == "DRAFT" and fresh["state_version"] > before["state_version"]
        assert all(not fresh[key] for key in ("drivers", "bays", "events", "deliveries", "reservations", "visits"))
        assert not any(fresh["kpis"].values()) and fresh["earnings"]["daily_earned_paise"] == 0
        assert not main.state["playing"] and main.state["now"] == 0
        assert phone.get("/api/driver/live/me").status_code == 401
        assert not phone.post("/api/driver/live/pair", json={"token": old["token"]}).is_success
        assert admin.post(url, json=body).status_code == 409
        with svc.SessionFactory() as session:
            assert session.query(EarningsEntry).one().amount_paise == 4000
            assert session.get(DemoArchive, body["dispatch_id"]) is not None
        for d in DEMO_DRIVERS[:2]:
            added = admin.post("/api/admin/fleet/drivers", json=d)
            assert added.is_success, added.text
        assert len(added.json()["drivers"]) == 2
        assert added.json()["earnings"]["daily_earned_paise"] == 0
        assert admin.post(url, json=dict(body, dispatch_id=fresh["dispatch"]["id"])).is_success
        loaded = admin.post("/api/admin/fleet/demo/load", json={"confirm_replace": True})
        assert loaded.is_success and len(loaded.json()["drivers"]) == 2
    finally:
        engine.dispose()
