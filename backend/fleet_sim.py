"""Isolated Simulation Fleet Allocation Comparison (Efficiency vs Balanced vs Fairness via CP-SAT shared parking scheduler on synthetic graph)."""

from __future__ import annotations

import math
from random import Random
from typing import Any, Literal

from pydantic import Field

from .domain import Config, Model, coords, dist, n, path
from .fleet_db import DEFAULT_EARNING_RATE_PAISE, DRIVER_COLORS
from .fleet_optimizer import compare_strategies, optimize_fleet

SIM_SCENARIOS = [
    {
        "id": "unequal_workload",
        "name": "Unequal workload distribution",
        "description": "Clustered demand near two bays creates strong efficiency skew toward one driver unless balanced.",
    },
    {
        "id": "three_drivers_limited_parking",
        "name": "Three drivers competing for limited parking",
        "description": "Three drivers share only two constrained bays (capacity 1–2) under CP-SAT shared lane scheduling.",
    },
    {
        "id": "driver_breakdown",
        "name": "Driver breakdown & recovery",
        "description": "One of three drivers becomes unavailable, requiring feasible redistribution across remaining capacity.",
    },
    {
        "id": "dynamic_reassignment",
        "name": "Dynamic parcel reassignment",
        "description": "Compares baseline fleet allocation before and after injecting high-priority urgent deliveries.",
    },
    {
        "id": "high_density_clusters",
        "name": "High-density delivery clusters",
        "description": "20 stops packed around 4 bays testing multi-visit walking circuits and lane concurrency.",
    },
    {
        "id": "efficiency_vs_fairness",
        "name": "Efficiency versus earnings fairness",
        "description": "Demonstrates the exact operational cost tradeoff between 0%, +10%, and +25% cost budgets.",
    },
]


class SyntheticGraphProvider:
    """Routing adapter backed strictly by the 315-node synthetic road/walk graph."""

    key = "synthetic-graph"

    def __init__(self, traffic: float = 1.0, walk_speed_kmh: float = 4.5):
        self.traffic = traffic
        self.walk_speed_kmh = walk_speed_kmh
        self._coord_to_node = {
            (round(lat, 6), round(lng, 6)): idx for idx, (lat, lng) in enumerate(coords)
        }

    def _node(self, pt: dict[str, Any]) -> int:
        key = (round(float(pt["latitude"]), 6), round(float(pt["longitude"]), 6))
        if key in self._coord_to_node:
            return self._coord_to_node[key]
        lat, lng = float(pt["latitude"]), float(pt["longitude"])
        return min(
            range(len(coords)),
            key=lambda i: (lat - coords[i][0]) ** 2 + (lng - coords[i][1]) ** 2,
        )

    def driving(self, origin: dict[str, Any], bays: list[dict[str, Any]]) -> dict[int, dict[str, int]]:
        o_node = self._node(origin)
        out = {}
        for i, b in enumerate(bays):
            b_node = self._node(b)
            edges = len(path(o_node, b_node, True)) - 1
            out[i] = {
                "meters": 40 * edges,
                "seconds": round(edges * 8 * self.traffic),
            }
        return out

    def directions(self, points: list[dict[str, Any]], mode: str) -> dict[str, Any]:
        is_drive = mode == "DRIVE"
        legs = []
        total_m = 0
        total_s = 0
        for p1, p2 in zip(points, points[1:]):
            n1, n2 = self._node(p1), self._node(p2)
            edges = len(path(n1, n2, is_drive)) - 1
            m = 40 * edges
            s = (
                round(edges * 8 * self.traffic)
                if is_drive
                else round(edges * 144 / self.walk_speed_kmh)
            )
            legs.append({"meters": m, "seconds": s})
            total_m += m
            total_s += s
        return {
            "meters": total_m,
            "seconds": total_s,
            "static": total_s,
            "polyline": "",
            "legs": legs,
        }


class SimAllocationRequest(Model):
    scenario_id: Literal[
        "unequal_workload",
        "three_drivers_limited_parking",
        "driver_breakdown",
        "dynamic_reassignment",
        "high_density_clusters",
        "efficiency_vs_fairness",
    ] = "efficiency_vs_fairness"
    seed: int = Field(42, ge=0, le=99999999)
    earning_rate_paise: int = Field(DEFAULT_EARNING_RATE_PAISE, ge=0, le=1000000)
    traffic: float = Field(1.0, ge=0.2, le=5.0)
    parking_multiplier: float = Field(1.0, ge=0.0, le=5.0)


def _node_point(node_id: int) -> tuple[float, float]:
    return coords[node_id][0], coords[node_id][1]


def build_sim_instance(req: SimAllocationRequest) -> dict[str, Any]:
    r = Random(req.seed)
    now = 1700000000.0
    depot_node = n(1, 7)
    d_lat, d_lng = _node_point(depot_node)
    depot = {"name": "Synthetic Depot (Dwaraka Nagar)", "latitude": d_lat, "longitude": d_lng}

    # Driver templates
    num_drivers = 3
    drivers = [
        {
            "id": f"SIM-DR0{i + 1}",
            "name": f"Sim Driver {chr(65 + i)}",
            "vehicle_id": f"SIM-V0{i + 1}",
            "payload_kg": 180.0,
            "carry_kg": 12.0,
            "max_packages": 5,
            "max_walk_m": 650,
            "available": True,
            "color": DRIVER_COLORS[i],
        }
        for i in range(num_drivers)
    ]

    bay_specs = [
        ("P01", n(6, 7), 2, 70, 20),
        ("P02", n(10, 7), 1, 85, 35),
        ("P03", n(15, 10), 2, 60, 15),
        ("P04", n(14, 4), 1, 95, 50),
        ("P05", n(5, 11), 1, 80, 30),
    ]
    if req.scenario_id == "three_drivers_limited_parking":
        bay_specs = [
            ("P01", n(7, 7), 1, 60, 20),
            ("P02", n(13, 7), 1, 90, 40),
        ]
    elif req.scenario_id == "high_density_clusters":
        bay_specs = bay_specs[:4]

    bays = []
    for bid, bnode, cap, srch, fail in bay_specs:
        blat, blng = _node_point(bnode)
        bays.append(
            {
                "id": bid,
                "name": f"Sim Bay {bid}",
                "latitude": blat,
                "longitude": blng,
                "capacity": cap,
                "permitted": True,
                "restricted_vehicle": "",
                "opens": 0,
                "closes": 24,
                "max_minutes": 60,
                "search_seconds": round(srch * req.parking_multiplier),
                "failure_seconds": fail,
                "status": "AVAILABLE_REPORTED",
                "ttl_minutes": 120,
                "observed_at": now,
                "busy_lanes": 0,
                "busy_until": 0.0,
            }
        )

    num_customers = 15
    if req.scenario_id == "high_density_clusters":
        num_customers = 20
    elif req.scenario_id == "three_drivers_limited_parking":
        num_customers = 12

    deliveries = []
    for idx in range(num_customers):
        if req.scenario_id == "unequal_workload":
            # Skew 70% of stops close to P01 and P02
            anchor_bay = bays[0 if idx < 7 else (1 if idx < 11 else idx % len(bays))]
        else:
            anchor_bay = bays[idx % len(bays)]
        anchor_node = min(
            range(len(coords)),
            key=lambda k: (coords[k][0] - anchor_bay["latitude"]) ** 2
            + (coords[k][1] - anchor_bay["longitude"]) ** 2,
        )
        ax, ay = anchor_node % 21, anchor_node // 21
        cand_node = n(
            max(0, min(20, ax + r.randint(-2, 2))),
            max(0, min(14, ay + r.randint(-2, 2))),
        )
        clat, clng = _node_point(cand_node)
        deliveries.append(
            {
                "delivery_id": f"SD{idx + 1:02d}",
                "label": f"Sim Stop {idx + 1}",
                "latitude": clat,
                "longitude": clng,
                "package_count": r.randint(1, 2),
                "weight_kg": round(r.uniform(1.5, 4.0), 1),
                "service_seconds": r.randint(45, 110),
                "instructions": "Simulated stop",
                "priority": r.randint(1, 4),
                "deadline_epoch": now + r.randint(1800, 3600),
            }
        )

    if req.scenario_id == "driver_breakdown":
        drivers[2]["available"] = False

    return {
        "depot": depot,
        "drivers": drivers,
        "deliveries": deliveries,
        "bays": bays,
        "now": now,
    }


def run_allocation_comparison(req: SimAllocationRequest) -> dict[str, Any]:
    """Compare Efficiency, Balanced, and Fairness on identical synthetic inputs using CP-SAT shared parking scheduling."""
    inst = build_sim_instance(req)
    provider = SyntheticGraphProvider(traffic=req.traffic)
    comp = compare_strategies(
        depot=inst["depot"],
        drivers=inst["drivers"],
        deliveries=inst["deliveries"],
        bays=inst["bays"],
        provider=provider,
        earning_rate_paise=req.earning_rate_paise,
        now=inst["now"],
    )

    strategies_out = {}
    for key, res in comp["strategies"].items():
        # Strip internal fields and compute lateness / parking utilization / reservation timeline
        visits = res["visits"]
        dl_map = {d["delivery_id"]: d["deadline_epoch"] for d in inst["deliveries"]}
        late_count = 0
        total_lateness_s = 0
        for v in visits:
            for sid, eta in v["stop_etas"].items():
                dl = dl_map.get(sid)
                if dl and eta > dl:
                    late_count += 1
                    total_lateness_s += round(eta - dl)

        finish_s = res["metrics"]["fleet_completion_time_seconds"]
        total_bay_cap = sum(b["capacity"] for b in inst["bays"])
        occ_sum = sum(round(v["end_time"] - v["start_time"]) for v in visits)
        utilization_pct = (
            round(100.0 * occ_sum / (finish_s * total_bay_cap), 1)
            if (finish_s > 0 and total_bay_cap > 0)
            else None
        )

        strategies_out[key] = {
            "strategy": key,
            "solver_status": res["solver_status"],
            "warnings": res["warnings"],
            "solver_ms": res["solver_ms"],
            "served_count": res["served_count"],
            "unassigned_count": res["unassigned_count"],
            "late_deliveries": late_count,
            "total_lateness_seconds": total_lateness_s,
            "parking_utilization_pct": utilization_pct,
            "metrics": res["metrics"],
            "fairness": res["fairness"],
            "driver_plans": [
                {k: v for k, v in p.items() if k != "visits"}
                for p in res["driver_plans"]
            ],
            "visits": [
                {
                    "driver_id": v["driver_id"],
                    "vehicle_id": v["vehicle_id"],
                    "bay_id": v["bay_id"],
                    "lane_index": v["lane_index"],
                    "stop_ids": v["stop_ids"],
                    "start_offset_s": round(v["start_time"] - inst["now"]),
                    "end_offset_s": round(v["end_time"] - inst["now"]),
                    "wait_seconds": v["wait_seconds"],
                    "drive_seconds": v["drive_seconds"],
                    "walk_seconds": v["walk_seconds"],
                    "service_seconds": v["service_seconds"],
                }
                for v in visits
            ],
        }

    dynamic_followup = None
    if req.scenario_id == "dynamic_reassignment":
        # Inject two high-priority urgent stops and re-run Balanced to demonstrate dynamic reallocation
        urgent = list(inst["deliveries"])
        for u_idx in range(2):
            lat, lng = _node_point(n(8 + u_idx * 4, 7))
            urgent.append(
                {
                    "delivery_id": f"URG{u_idx + 1}",
                    "label": f"Urgent Stop {u_idx + 1}",
                    "latitude": lat,
                    "longitude": lng,
                    "package_count": 1,
                    "weight_kg": 2.0,
                    "service_seconds": 60,
                    "instructions": "Urgent dispatch",
                    "priority": 5,
                    "deadline_epoch": inst["now"] + 1200,
                }
            )
        reopt = optimize_fleet(
            depot=inst["depot"],
            drivers=inst["drivers"],
            deliveries=urgent,
            bays=inst["bays"],
            provider=provider,
            strategy="BALANCED",
            earning_rate_paise=req.earning_rate_paise,
            now=inst["now"],
            time_budget_seconds=3.5,
        )
        dynamic_followup = {
            "served_count": reopt["served_count"],
            "fairness": reopt["fairness"],
            "metrics": reopt["metrics"],
        }

    return {
        "label": "Simulated / Projected Allocation Comparison (CP-SAT Shared Parking Scheduler · Synthetic 315-Node Graph)",
        "scheduler_policy": "CP-SAT constrained lane scheduling (distinct from M1-M4 greedy/fixed-route benchmarks)",
        "scenario_id": req.scenario_id,
        "seed": req.seed,
        "earning_rate_paise": req.earning_rate_paise,
        "drivers": inst["drivers"],
        "bays": inst["bays"],
        "deliveries_count": len(inst["deliveries"]),
        "strategies": strategies_out,
        "dynamic_followup": dynamic_followup,
    }


def install_fleet_sim(app) -> None:
    @app.get("/api/simulation/allocation/scenarios")
    def sim_allocation_scenarios():
        return SIM_SCENARIOS

    @app.post("/api/simulation/allocation/compare")
    def sim_allocation_compare(body: SimAllocationRequest):
        return run_allocation_comparison(body)
