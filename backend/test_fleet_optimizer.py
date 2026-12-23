"""Deterministic unit tests for the OR-Tools CP-SAT fleet optimization engine."""

from __future__ import annotations

import pytest

from .fleet_demo import DEMO_BAYS, DEMO_DELIVERIES, DEMO_DEPOT, DEMO_DRIVERS
from .fleet_optimizer import (
    SOLVER_STATUS_INFEASIBLE,
    SOLVER_STATUS_PROVIDER_UNAVAILABLE,
    LocalEstimateProvider,
    compare_strategies,
    compute_fairness_metrics,
    optimize_fleet,
)
from .routing_provider import RoutingError

NOW = 1700000000.0


def _bays(items=None):
    src = DEMO_BAYS if items is None else items
    return [dict(b, observed_at=NOW) for b in src]


def test_single_two_three_five_drivers_and_twenty_stops():
    deliveries = list(DEMO_DELIVERIES) + [
        {
            "delivery_id": f"D{i}",
            "label": f"Extra {i}",
            "latitude": DEMO_BAYS[i % 5]["latitude"] + 0.0003,
            "longitude": DEMO_BAYS[i % 5]["longitude"] + 0.0003,
            "package_count": 1,
            "weight_kg": 2.0,
            "service_seconds": 60,
            "instructions": "",
            "priority": 2,
        }
        for i in range(16, 21)
    ]
    drivers_5 = list(DEMO_DRIVERS) + [
        {
            "id": "DR04",
            "name": "Driver D",
            "vehicle_id": "AP31GH1111",
            "payload_kg": 200.0,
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
            "payload_kg": 200.0,
            "carry_kg": 15.0,
            "max_packages": 6,
            "max_walk_m": 850,
            "available": True,
            "color": "#DB2777",
        },
    ]
    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=drivers_5,
        deliveries=deliveries,
        bays=_bays(),
        provider=LocalEstimateProvider(),
        strategy="BALANCED",
        now=NOW,
    )
    assert res["served_count"] == 20
    assert res["unassigned_count"] == 0
    seen = []
    for p in res["driver_plans"]:
        for v in p["visits"]:
            seen.extend(v["stop_ids"])
            assert v["weight_kg"] <= 15.0
            assert v["package_count"] <= 6
            assert v["walk_meters"] <= 850
            assert len(v["stop_ids"]) <= 4
        assert p["vehicle_weight_kg"] <= p["payload_kg"]
    assert sorted(seen) == sorted(d["delivery_id"] for d in deliveries)


def test_payload_vs_walking_carry_limit_and_multiple_visits():
    # One driver: walking carry limit = 10 kg, vehicle payload = 25 kg.
    # Three stops of 7 kg each (total 21 kg <= 25 kg) cannot share one walk (7+7=14 > 10),
    # so the driver must perform multiple separate walking visits!
    driver = [
        {
            "id": "DR01",
            "name": "Driver A",
            "vehicle_id": "V1",
            "payload_kg": 25.0,
            "carry_kg": 10.0,
            "max_packages": 4,
            "max_walk_m": 800,
            "available": True,
            "color": "#2563EB",
        }
    ]
    bays = _bays([DEMO_BAYS[0]])
    stops = [
        {
            "delivery_id": f"S{i}",
            "label": f"S{i}",
            "latitude": DEMO_BAYS[0]["latitude"] + 0.0002 * i,
            "longitude": DEMO_BAYS[0]["longitude"] + 0.0002,
            "package_count": 1,
            "weight_kg": 7.0,
            "service_seconds": 40,
            "instructions": "",
            "priority": 1,
        }
        for i in range(1, 4)
    ]
    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=driver,
        deliveries=stops,
        bays=bays,
        provider=LocalEstimateProvider(),
        strategy="EFFICIENCY",
        now=NOW,
    )
    assert res["served_count"] == 3
    assert len(res["visits"]) == 3
    assert res["driver_plans"][0]["vehicle_weight_kg"] == 21.0


def test_strategy_budget_bounds_and_unavailable_driver():
    drivers = [dict(d) for d in DEMO_DRIVERS]
    drivers[2]["available"] = False
    comp = compare_strategies(
        depot=DEMO_DEPOT,
        drivers=drivers,
        deliveries=DEMO_DELIVERIES,
        bays=_bays(),
        provider=LocalEstimateProvider(),
        now=NOW,
    )
    eff = comp["strategies"]["EFFICIENCY"]
    bal = comp["strategies"]["BALANCED"]
    fair = comp["strategies"]["FAIRNESS"]
    assert eff["served_count"] == bal["served_count"] == fair["served_count"] == 15
    assert "DR03" not in eff["fairness"]["delivery_distribution"]
    e_cost = eff["metrics"]["total_operational_time_seconds"]
    assert bal["metrics"]["total_operational_time_seconds"] <= e_cost * 110 // 100
    assert fair["metrics"]["total_operational_time_seconds"] <= e_cost * 125 // 100
    assert bal["fairness"]["earnings_gap_paise"] <= eff["fairness"]["earnings_gap_paise"]


def test_infeasible_weights_distance_closed_bays_and_hours():
    bays = _bays([DEMO_BAYS[0]])
    heavy = dict(DEMO_DELIVERIES[0], delivery_id="HEAVY", weight_kg=25.0)
    far = dict(
        DEMO_DELIVERIES[0],
        delivery_id="FAR",
        latitude=DEMO_BAYS[0]["latitude"] + 0.05,
        longitude=DEMO_BAYS[0]["longitude"] + 0.05,
    )
    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS,
        deliveries=[heavy, far],
        bays=bays,
        provider=LocalEstimateProvider(),
        now=NOW,
    )
    assert res["served_count"] == 0
    assert res["unassigned_count"] == 2
    reasons = {u["delivery_id"]: u["reason"] for u in res["unassigned_deliveries"]}
    assert "carrying limit" in reasons["HEAVY"]
    assert "round-trip walk" in reasons["FAR"]

    closed_bays = [dict(b, status="CLOSED") for b in bays]
    res_closed = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS,
        deliveries=[DEMO_DELIVERIES[0]],
        bays=closed_bays,
        provider=LocalEstimateProvider(),
        now=NOW,
    )
    assert res_closed["solver_status"] == SOLVER_STATUS_INFEASIBLE
    assert res_closed["served_count"] == 0


def test_shared_parking_capacity_prevents_overlap():
    # Two drivers competing for a single-lane bay must not overlap in time
    bays = _bays([dict(DEMO_BAYS[0], capacity=1)])
    stops = DEMO_DELIVERIES[:2]
    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=[dict(d, payload_kg=4) for d in DEMO_DRIVERS[:2]],
        deliveries=stops,
        bays=bays,
        provider=LocalEstimateProvider(),
        strategy="FAIRNESS",
        now=NOW,
    )
    assert res["served_count"] == 2
    visits = res["visits"]
    assert len(visits) == 2
    v1, v2 = sorted(visits, key=lambda x: x["start_time"])
    assert v1["end_time"] + 30 <= v2["start_time"]


def test_provider_failure_and_bounded_reoptimization():
    class FailingProvider:
        key = "fixture"

        def driving(self, origin, bays):
            raise RoutingError("Quota exceeded")

    res_fail = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=DEMO_DELIVERIES[:1],
        bays=_bays([DEMO_BAYS[0]]),
        provider=FailingProvider(),
        now=NOW,
    )
    assert res_fail["solver_status"] == SOLVER_STATUS_PROVIDER_UNAVAILABLE

    class RejectingWalkProvider(LocalEstimateProvider):
        def directions(self, points, mode):
            out = super().directions(points, mode)
            # Make 2-stop walks exceed 850 m so bounded reoptimization splits into singletons
            if mode == "WALK" and len(points) > 3:
                out["meters"] = 1500
                out["seconds"] = 1200
            return out

    res_reopt = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=DEMO_DELIVERIES[:2],
        bays=_bays([DEMO_BAYS[0]]),
        provider=RejectingWalkProvider(),
        now=NOW,
    )
    assert res_reopt["served_count"] == 2
    assert all(len(v["stop_ids"]) == 1 for v in res_reopt["visits"])


def test_fairness_all_zero_explicit():
    f = compute_fairness_metrics({"DR01": 0, "DR02": 0}, {"DR01": 0, "DR02": 0}, {"DR01": 0, "DR02": 0})
    assert f["jains_fairness_index"] is None
    assert "zero" in f["jains_status"].lower()


def test_p0_01_experiment_a_all_walk_directions_none_cannot_return_optimal():
    """Experiment A: Every WALK directions call returns None; 5 candidate bays > 3 refinement rounds."""

    class NoWalkProvider(LocalEstimateProvider):
        def directions(self, points, mode):
            if mode == "WALK":
                return None
            return super().directions(points, mode)

    # One driver, one delivery near 5 candidate bays
    d0 = dict(DEMO_DELIVERIES[0])
    five_bays = [
        dict(
            DEMO_BAYS[0],
            id=f"B{i}",
            name=f"Bay {i}",
            latitude=d0["latitude"] + 0.0002 * i,
            longitude=d0["longitude"] + 0.0002 * (i % 2),
            observed_at=NOW,
        )
        for i in range(5)
    ]
    res = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[:1],
        deliveries=[d0],
        bays=five_bays,
        provider=NoWalkProvider(),
        strategy="EFFICIENCY",
        now=NOW,
    )
    assert res["served_count"] == 0
    assert res["visits"] == []
    assert res["solver_status"] != "Optimal"


def test_p0_02_experiment_b_duplicated_reservation_and_locked_visit_equivalent():
    """Experiment B: Same physical parking commitment in existing_reservations and locked_visits must not self-conflict."""
    bay = dict(DEMO_BAYS[0], id="BAY1", capacity=1, observed_at=NOW)
    # Place D2 near BAY1 for new assignment, while DR01 already holds BAY1 [NOW+10, NOW+100]
    stop1 = dict(DEMO_DELIVERIES[0], delivery_id="D1")
    stop2 = dict(
        DEMO_DELIVERIES[1],
        delivery_id="D2",
        latitude=bay["latitude"] + 0.0004,
        longitude=bay["longitude"] + 0.0004,
    )
    existing_res = [
        {
            "id": "res-1",
            "dispatch_id": "disp-1",
            "driver_id": "DR01",
            "vehicle_id": DEMO_DRIVERS[0]["vehicle_id"],
            "bay_id": "BAY1",
            "lane_index": 0,
            "reserved_start": NOW + 10,
            "reserved_end": NOW + 100,
            "status": "Reserved",
        }
    ]
    res_only = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[1:2],
        deliveries=[stop2],
        bays=[bay],
        provider=LocalEstimateProvider(),
        strategy="EFFICIENCY",
        existing_reservations=existing_res,
        now=NOW,
    )
    locked_dup = [
        {
            "id": "visit-1",
            "reservation_id": "res-1",
            "dispatch_id": "disp-1",
            "driver_id": "DR01",
            "vehicle_id": DEMO_DRIVERS[0]["vehicle_id"],
            "bay_id": "BAY1",
            "lane_index": 0,
            "start_time": NOW + 10,
            "end_time": NOW + 100,
            "stop_ids": [stop1["delivery_id"]],
            "weight_kg": 1.0,
            "package_count": 1,
            "status": "Reserved",
        }
    ]
    res_both = optimize_fleet(
        depot=DEMO_DEPOT,
        drivers=DEMO_DRIVERS[1:2],
        deliveries=[stop2],
        bays=[bay],
        provider=LocalEstimateProvider(),
        strategy="EFFICIENCY",
        existing_reservations=existing_res,
        locked_visits=locked_dup,
        now=NOW,
    )
    assert res_only["served_count"] == 1
    assert res_both["served_count"] == res_only["served_count"]
    assert res_both["solver_status"] == res_only["solver_status"]


def test_comparison_falls_back_to_validated_baseline(monkeypatch):
    from . import fleet_optimizer as opt

    def solve(**kwargs):
        mode = kwargs["strategy"]
        return {
            "strategy": mode, "solver_status": "Validation budget exhausted" if mode == "BALANCED" else "Feasible",
            "metrics": {"total_operational_time_seconds": 100 if mode == "EFFICIENCY" else 126},
            "all_routes_validated": True, "solver_ms": 10, "telemetry": {}, "warnings": [],
            "served_count": 2, "fairness": {"earnings_gap_paise": 0}, "visits": [mode],
        }

    monkeypatch.setattr(opt, "optimize_fleet", solve)
    results = opt.compare_strategies(DEMO_DEPOT, DEMO_DRIVERS, DEMO_DELIVERIES, _bays(), LocalEstimateProvider())
    for mode in ("BALANCED", "FAIRNESS"):
        result = results["strategies"][mode]
        assert result["strategy"] == mode and result["solver_status"] == "Feasible"
        assert result["visits"] == ["EFFICIENCY"]
        assert result["metrics"]["total_operational_time_seconds"] == 100
        assert "validated Efficiency plan" in result["warnings"][0]
