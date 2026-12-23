"""Constrained multi-driver fleet optimization engine using staged pruning and OR-Tools CP-SAT."""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from itertools import combinations, permutations
from typing import Any

from ortools.sat.python import cp_model

from .routing_provider import RoutingError

IST = timezone(timedelta(hours=5, minutes=30))

SOLVER_STATUS_OPTIMAL = "Optimal"
SOLVER_STATUS_FEASIBLE = "Feasible"
SOLVER_STATUS_INFEASIBLE = "Infeasible"
SOLVER_STATUS_TIMEOUT = "Timed out without a feasible solution"
SOLVER_STATUS_PROVIDER_UNAVAILABLE = "Routing provider unavailable"
SOLVER_STATUS_NO_ROUTE = "Unresolved routing (no provider route exists)"
SOLVER_STATUS_VALIDATION_EXHAUSTED = "Validation budget exhausted"

LANE_BUFFER_SECONDS = 30
STRATEGY_BUDGET_PCT = {
    "EFFICIENCY": 100,
    "BALANCED": 110,
    "FAIRNESS": 125,
}


def _pt_key(p: dict[str, Any]) -> tuple[float, float]:
    return (round(float(p["latitude"]), 6), round(float(p["longitude"]), 6))


def _drive_route_key(
    driver_id: str,
    prev_pt: dict[str, Any],
    bay_id: str,
    bay_pt: dict[str, Any],
) -> tuple[str, tuple[float, float], str, tuple[float, float]]:
    return (driver_id, _pt_key(prev_pt), bay_id, _pt_key(bay_pt))


def _walk_route_key(
    bay_id: str,
    stop_ids: tuple[str, ...] | list[str],
    bay_pt: dict[str, Any],
    stop_pts: list[dict[str, Any]],
) -> tuple[str, tuple[str, ...], tuple[float, float], tuple[tuple[float, float], ...]]:
    return (
        bay_id,
        tuple(stop_ids),
        _pt_key(bay_pt),
        tuple(_pt_key(p) for p in stop_pts),
    )


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in meters between two WGS-84 coordinates."""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def estimate_walk_m(p1: dict[str, Any], p2: dict[str, Any]) -> int:
    return round(1.18 * haversine_m(p1["latitude"], p1["longitude"], p2["latitude"], p2["longitude"]))


def estimate_walk_s(meters: int, walk_speed_mps: float = 1.25) -> int:
    return math.ceil(meters / walk_speed_mps)


def estimate_drive_leg(p1: dict[str, Any], p2: dict[str, Any], speed_mps: float = 7.5) -> dict[str, int]:
    meters = round(1.35 * haversine_m(p1["latitude"], p1["longitude"], p2["latitude"], p2["longitude"]))
    return {"meters": meters, "seconds": max(15, math.ceil(meters / speed_mps)) if meters > 0 else 0}


class LocalEstimateProvider:
    """Deterministic offline routing provider using Haversine road/walk approximations (zero API cost)."""

    key = "local-estimate"

    def __init__(self, traffic_factor: float = 1.0, walk_speed_mps: float = 1.25):
        self.traffic_factor = traffic_factor
        self.walk_speed_mps = walk_speed_mps

    def driving(self, origin: dict[str, Any], bays: list[dict[str, Any]]) -> dict[int, dict[str, int]]:
        out = {}
        for i, b in enumerate(bays):
            leg = estimate_drive_leg(origin, b)
            leg["seconds"] = math.ceil(leg["seconds"] * self.traffic_factor) if leg["seconds"] else 0
            out[i] = leg
        return out

    def directions(self, points: list[dict[str, Any]], mode: str) -> dict[str, Any]:
        legs = []
        total_m = 0
        total_s = 0
        for a, b in zip(points, points[1:]):
            if mode == "WALK":
                m = estimate_walk_m(a, b)
                s = estimate_walk_s(m, self.walk_speed_mps)
            else:
                leg = estimate_drive_leg(a, b)
                m = leg["meters"]
                s = math.ceil(leg["seconds"] * self.traffic_factor) if leg["seconds"] else 0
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


def compute_fairness_metrics(
    driver_earnings_paise: dict[str, int],
    driver_counts: dict[str, int],
    driver_work_seconds: dict[str, int],
) -> dict[str, Any]:
    """Calculate Jain's fairness index and earnings distribution metrics across eligible drivers."""
    ids = list(driver_earnings_paise.keys())
    n = len(ids)
    if n == 0:
        return {
            "eligible_driver_count": 0,
            "min_earnings_paise": 0,
            "max_earnings_paise": 0,
            "avg_earnings_paise": 0,
            "earnings_gap_paise": 0,
            "delivery_distribution": {},
            "workload_distribution_seconds": {},
            "earnings_per_hour_paise": {},
            "jains_fairness_index": None,
            "jains_status": "Unavailable (no eligible drivers)",
            "explanation": "No eligible drivers participated in this optimization.",
        }

    vals = [max(0, int(driver_earnings_paise[d])) for d in ids]
    total = sum(vals)
    sq_total = sum(v * v for v in vals)
    if sq_total == 0:
        jains = None
        jains_status = "Unavailable (all projected earnings are zero)"
    else:
        jains = round((total * total) / (n * sq_total), 4)
        jains_status = "Computed"

    per_hour: dict[str, int] = {}
    for d in ids:
        work_s = driver_work_seconds.get(d, 0)
        per_hour[d] = round(driver_earnings_paise[d] * 3600 / work_s) if work_s > 0 else 0

    return {
        "eligible_driver_count": n,
        "min_earnings_paise": min(vals),
        "max_earnings_paise": max(vals),
        "avg_earnings_paise": round(total / n),
        "earnings_gap_paise": max(vals) - min(vals),
        "delivery_distribution": dict(driver_counts),
        "workload_distribution_seconds": dict(driver_work_seconds),
        "earnings_per_hour_paise": per_hour,
        "jains_fairness_index": jains,
        "jains_status": jains_status,
        "explanation": (
            "Jain's index measures equality of projected demonstration earnings under the "
            "selected per-stop rate across all eligible drivers (including zero-stop drivers). "
            "It does not measure broader economic or social fairness."
        ),
    }


def _bay_is_fresh_and_open(bay: dict[str, Any], now: float) -> tuple[bool, str]:
    if not bay.get("permitted", True):
        return False, "unverified unloading permission"
    status = bay.get("status", "UNKNOWN")
    if status != "AVAILABLE_REPORTED":
        return False, f"status is {status}"
    ttl_end = float(bay.get("observed_at", 0)) + 60.0 * int(bay.get("ttl_minutes", 15))
    if now >= ttl_end:
        return False, "observation freshness expired"
    return True, ""


def _bay_window_rel(bay: dict[str, Any], base_epoch: int) -> tuple[int, int, int]:
    """Return (open_rel, close_rel, ttl_rel) in seconds relative to base_epoch."""
    opens = int(bay.get("opens", 0))
    closes = int(bay.get("closes", 24))
    ttl_end = float(bay.get("observed_at", base_epoch)) + 60.0 * int(bay.get("ttl_minutes", 30))
    ttl_rel = max(0, int(math.floor(ttl_end - base_epoch)))
    if (opens, closes) == (0, 24):
        return 0, 86400, min(86400, ttl_rel)
    day_start = (
        datetime.fromtimestamp(base_epoch, IST)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    open_epoch = day_start + opens * 3600
    close_epoch = day_start + closes * 3600
    if close_epoch <= base_epoch:
        # Next day's opening window if already past today's closing
        open_epoch += 86400
        close_epoch += 86400
    open_rel = max(0, int(math.ceil(open_epoch - base_epoch)))
    close_rel = max(0, int(math.floor(close_epoch - base_epoch)))
    return open_rel, min(86400, close_rel), min(86400, ttl_rel)


@dataclass
class _CandidateVisit:
    cid: int
    bay_idx: int
    bay_id: str
    stop_indices: tuple[int, ...]
    stop_ids: tuple[str, ...]
    walk_m: int
    walk_s: int
    service_s: int
    search_s: int
    failure_s: int
    occupancy_s: int
    weight_kg: float
    package_count: int
    priority_sum: int
    stop_offsets: tuple[int, ...]  # seconds from visit start to each stop completion
    deadlines_rel: tuple[int | None, ...]
    walk_legs: list[dict[str, int]] = field(default_factory=list)
    walk_polyline: str = ""


class _RequestRoutingCache:
    """Request-scoped cache for Google/local routing responses to avoid redundant calls."""

    def __init__(self, provider: Any):
        self.provider = provider
        self.drive_matrix: dict[tuple[float, float], list[dict[str, int] | None]] = {}
        self.directions_cache: dict[tuple[str, tuple[tuple[float, float], ...]], dict[str, Any] | None] = {}
        self.routing_requests = 0
        self.matrix_elements = 0
        self.provider_time_s = 0.0

    def _pt_key(self, p: dict[str, Any]) -> tuple[float, float]:
        return _pt_key(p)

    def drive_row(self, origin: dict[str, Any], bays: list[dict[str, Any]]) -> list[dict[str, int] | None]:
        key = self._pt_key(origin)
        if key in self.drive_matrix:
            return self.drive_matrix[key]
        if not bays:
            self.drive_matrix[key] = []
            return []
        if hasattr(self.provider, "driving"):
            t0 = time.monotonic()
            try:
                mat = self.provider.driving(origin, bays)
            finally:
                self.provider_time_s += max(0.0, time.monotonic() - t0)
                self.routing_requests += 1
                self.matrix_elements += len(bays)
            row = [mat.get(i) for i in range(len(bays))]
        else:
            row = [self.directions([origin, b], "DRIVE") for b in bays]
        self.drive_matrix[key] = row
        return row

    def directions(self, points: list[dict[str, Any]], mode: str) -> dict[str, Any] | None:
        key = (mode, tuple(self._pt_key(p) for p in points))
        if key in self.directions_cache:
            return self.directions_cache[key]
        t0 = time.monotonic()
        try:
            res = self.provider.directions(points, mode)
        finally:
            self.provider_time_s += max(0.0, time.monotonic() - t0)
            self.routing_requests += 1
        self.directions_cache[key] = res
        return res


def _generate_candidates(
    bays: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    drivers: list[dict[str, Any]],
    base_epoch: int,
    excluded_keys: set[tuple[str, tuple[str, ...]]],
    walk_overrides: dict[tuple[str, tuple[str, ...]], dict[str, Any]],
) -> tuple[list[_CandidateVisit], dict[str, str]]:
    """Stage 1: Geospatial screening & closed walking-circuit generation."""
    if not drivers or not deliveries:
        return [], {}

    max_carry = max(float(d["carry_kg"]) for d in drivers)
    max_pkgs = max(int(d["max_packages"]) for d in drivers)
    max_walk = max(int(d["max_walk_m"]) for d in drivers)

    bay_candidates: list[_CandidateVisit] = []
    cid = 0
    seen_per_bay_subset: set[tuple[int, frozenset[int]]] = set()

    for b_idx, b in enumerate(bays):
        near: list[tuple[int, int]] = []
        for d_idx, d in enumerate(deliveries):
            if float(d["weight_kg"]) > max_carry or int(d["package_count"]) > max_pkgs:
                continue
            round_trip_est = 2 * estimate_walk_m(b, d)
            if round_trip_est <= max_walk * 1.15:
                near.append((round_trip_est, d_idx))
        near.sort(key=lambda x: x[0])
        near_indices = [idx for _, idx in near]
        if not near_indices:
            continue

        local_candidates: list[_CandidateVisit] = []
        # Singletons for all nearby deliveries; multi-stop up to 4 from nearest 10
        multi_pool = near_indices[:10]
        for size in range(1, min(4, len(near_indices)) + 1):
            pool = near_indices if size == 1 else multi_pool
            for combo in combinations(pool, size):
                subset_key = (b_idx, frozenset(combo))
                if subset_key in seen_per_bay_subset:
                    continue
                locked_owners = {
                    deliveries[i]["locked_driver_id"]
                    for i in combo
                    if deliveries[i].get("locked_driver_id")
                }
                if len(locked_owners) > 1:
                    continue
                total_w = sum(float(deliveries[i]["weight_kg"]) for i in combo)
                total_p = sum(int(deliveries[i]["package_count"]) for i in combo)
                if total_w > max_carry or total_p > max_pkgs:
                    continue

                # Exact TSP over <= 4 stops for closed walking loop b -> stops -> b
                best_tour = None
                best_m = 10**9
                for perm in permutations(combo):
                    pts = [b] + [deliveries[i] for i in perm] + [b]
                    m = sum(estimate_walk_m(p1, p2) for p1, p2 in zip(pts, pts[1:]))
                    if m < best_m:
                        best_m = m
                        best_tour = perm
                assert best_tour is not None

                stop_ids = tuple(deliveries[i]["delivery_id"] for i in best_tour)
                if (b["id"], stop_ids) in excluded_keys:
                    continue

                # Apply validated walk override if we already queried provider for this exact circuit
                ov = walk_overrides.get((b["id"], stop_ids))
                if ov is not None:
                    walk_m = int(ov["meters"])
                    walk_s = int(ov["seconds"])
                    walk_legs = ov.get("legs", [])
                    walk_poly = ov.get("polyline", "")
                    if walk_m > max_walk:
                        continue
                else:
                    if best_m > max_walk * 1.12:
                        continue
                    walk_m = best_m
                    walk_legs = []
                    pts = [b] + [deliveries[i] for i in best_tour] + [b]
                    for p1, p2 in zip(pts, pts[1:]):
                        lm = estimate_walk_m(p1, p2)
                        walk_legs.append({"meters": lm, "seconds": estimate_walk_s(lm)})
                    walk_s = sum(lg["seconds"] for lg in walk_legs)
                    walk_poly = ""

                search_s = int(b["search_seconds"])
                service_s = sum(int(deliveries[i]["service_seconds"]) for i in best_tour)
                occupancy_s = search_s + walk_s + service_s
                if occupancy_s > int(b["max_minutes"]) * 60:
                    continue

                seen_per_bay_subset.add(subset_key)
                elapsed = search_s
                offsets = []
                deadlines = []
                for idx_pos, d_idx in enumerate(best_tour):
                    leg_s = walk_legs[idx_pos]["seconds"] if idx_pos < len(walk_legs) else 0
                    elapsed += leg_s + int(deliveries[d_idx]["service_seconds"])
                    offsets.append(elapsed)
                    dl = deliveries[d_idx].get("deadline_epoch")
                    deadlines.append(
                        max(0, int(math.floor(float(dl) - base_epoch))) if dl is not None else None
                    )

                local_candidates.append(
                    _CandidateVisit(
                        cid=-1,
                        bay_idx=b_idx,
                        bay_id=b["id"],
                        stop_indices=best_tour,
                        stop_ids=stop_ids,
                        walk_m=walk_m,
                        walk_s=walk_s,
                        service_s=service_s,
                        search_s=search_s,
                        failure_s=int(b.get("failure_seconds", 0)),
                        occupancy_s=occupancy_s,
                        weight_kg=round(total_w, 4),
                        package_count=total_p,
                        priority_sum=sum(int(deliveries[i].get("priority", 1)) for i in best_tour),
                        stop_offsets=tuple(offsets),
                        deadlines_rel=tuple(deadlines),
                        walk_legs=walk_legs,
                        walk_polyline=walk_poly,
                    )
                )

        # Keep all singletons + top 18 multi-stop candidates per bay so CP-SAT stays fast
        singletons = [c for c in local_candidates if len(c.stop_indices) == 1]
        multis = [c for c in local_candidates if len(c.stop_indices) > 1]
        multis.sort(key=lambda c: (-len(c.stop_indices), -c.priority_sum, c.walk_m))
        kept = singletons + multis[:18]
        for c in kept:
            c.cid = cid
            cid += 1
            bay_candidates.append(c)

    # Diagnose any delivery with zero candidates
    covered_indices = {idx for c in bay_candidates for idx in c.stop_indices}
    reasons: dict[str, str] = {}
    for d_idx, d in enumerate(deliveries):
        if d_idx in covered_indices:
            continue
        did = d["delivery_id"]
        if float(d["weight_kg"]) > max_carry:
            reasons[did] = (
                f"Delivery weight {float(d['weight_kg']):g} kg exceeds maximum "
                f"walking-trip carrying limit ({max_carry:g} kg)."
            )
        elif int(d["package_count"]) > max_pkgs:
            reasons[did] = (
                f"Package count {int(d['package_count'])} exceeds walking-trip package limit ({max_pkgs})."
            )
        elif not bays:
            reasons[did] = "No eligible open parking bay is currently available."
        else:
            min_dist = min(2 * estimate_walk_m(b, d) for b in bays)
            if min_dist > max_walk:
                reasons[did] = (
                    f"Nearest eligible parking bay requires ~{min_dist} m round-trip walk "
                    f"(limit {max_walk} m)."
                )
            else:
                reasons[did] = (
                    "Visit duration exceeds parking bay maximum stay or access/payload limits."
                )

    return bay_candidates, reasons


def _build_canonical_protected_intervals(
    bays: list[dict[str, Any]],
    existing_reservations: list[dict[str, Any]],
    locked_visits: list[dict[str, Any]] | None,
    base_epoch: int,
    horizon: int,
) -> tuple[dict[tuple[int, int], list[tuple[int, int, str]]], list[dict[str, Any]]]:
    """Build deduplicated canonical fixed parking occupancy intervals per (bay_idx, lane)."""
    bay_id_to_idx = {b["id"]: i for i, b in enumerate(bays)}
    intervals: dict[tuple[int, int], list[tuple[int, int, str]]] = {
        (b_idx, lane): []
        for b_idx, b in enumerate(bays)
        for lane in range(max(1, int(b["capacity"])))
    }
    records_meta: list[dict[str, Any]] = []

    # 1. External reported occupancy (deduplicated per (bay_idx, lane))
    for b_idx, b in enumerate(bays):
        cap = int(b["capacity"])
        busy_lanes = min(cap, int(b.get("busy_lanes", 0)))
        busy_until = float(b.get("busy_until", 0.0))
        if busy_lanes > 0 and busy_until > base_epoch:
            busy_end = min(horizon, max(1, int(math.ceil(busy_until - base_epoch))))
            for lane in range(busy_lanes):
                intervals[(b_idx, lane)].append((0, busy_end, f"ext_{b_idx}_{lane}"))
                records_meta.append(
                    {
                        "kind": "EXTERNAL",
                        "bay_id": b["id"],
                        "lane_index": lane,
                        "start_rel": 0,
                        "end_rel": busy_end,
                    }
                )

    # 2. Canonical internal commitments (Reserved / Approaching / Occupied)
    canonical_map: dict[Any, dict[str, Any]] = {}

    def _register_internal(item: dict[str, Any], is_locked_visit: bool) -> None:
        bay_id = item.get("bay_id")
        b_idx = bay_id_to_idx.get(bay_id)
        if b_idx is None:
            return
        lane = int(item.get("lane_index", 0))
        if lane < 0 or lane >= int(bays[b_idx]["capacity"]):
            return

        raw_status = item.get("status")
        st = str(raw_status or ("RESERVED" if is_locked_visit else "")).strip().upper()
        if is_locked_visit and st in ("", "LOCKED", "PLANNED", "EN_ROUTE", "APPROACHING", "PARKED", "WALKING"):
            st = "OCCUPIED" if st in ("PARKED", "WALKING") else "RESERVED"
        if st not in ("RESERVED", "APPROACHING", "OCCUPIED"):
            return

        start_raw = float(item.get("reserved_start", item.get("start_time", base_epoch)))
        end_raw = float(item.get("reserved_end", item.get("end_time", base_epoch)))

        # Ignore genuinely expired future reservations; never silently drop physical Occupied overruns
        if st != "OCCUPIED" and end_raw <= base_epoch:
            return

        r_start = max(0, int(math.floor(start_raw - base_epoch)))
        if st == "OCCUPIED" and end_raw <= base_epoch:
            # Physically occupied overdue vehicle keeps blocking its lane until departure/resolution
            r_start = 0
            r_end = min(horizon, max(900, int(math.ceil(end_raw - base_epoch))))
        else:
            r_end = min(horizon, max(r_start + 1, int(math.ceil(end_raw - base_epoch))))
        if r_end <= 0:
            return

        res_id = str(item.get("reservation_id") or ("" if is_locked_visit else item.get("id") or "")).strip()
        dispatch_id = str(item.get("dispatch_id") or "").strip()
        driver_id = str(item.get("driver_id") or "").strip()
        vehicle_id = str(item.get("vehicle_id") or "").strip()

        # Primary key uses shared reservation_id; fallback physical key keeps distinct drivers/vehicles separate.
        phys_key = (
            "PHYS",
            dispatch_id,
            driver_id,
            vehicle_id,
            bay_id,
            lane,
            int(round(start_raw)),
            int(round(end_raw)),
        )
        key: Any = ("RES", res_id) if res_id else phys_key
        if res_id and key not in canonical_map:
            for existing_k, existing_v in canonical_map.items():
                if existing_v["phys_key"] == phys_key:
                    key = existing_k
                    break
        elif not res_id:
            for existing_k, existing_v in canonical_map.items():
                if existing_v["phys_key"] == phys_key:
                    key = existing_k
                    break

        cur = canonical_map.get(key)
        if cur is None:
            canonical_map[key] = {
                "b_idx": b_idx,
                "bay_id": bay_id,
                "lane": lane,
                "start_rel": r_start,
                "end_rel": r_end,
                "status": st,
                "driver_id": driver_id,
                "vehicle_id": vehicle_id,
                "phys_key": phys_key,
                "name": f"canon_{len(canonical_map)}_{b_idx}_{lane}",
            }
        else:
            cur["start_rel"] = min(cur["start_rel"], r_start)
            cur["end_rel"] = max(cur["end_rel"], r_end)
            if st == "OCCUPIED":
                cur["status"] = "OCCUPIED"

    for res in existing_reservations:
        _register_internal(res, is_locked_visit=False)
    for lv in locked_visits or []:
        _register_internal(lv, is_locked_visit=True)

    for entry in canonical_map.values():
        intervals[(entry["b_idx"], entry["lane"])].append(
            (entry["start_rel"], entry["end_rel"], entry["name"])
        )
        records_meta.append(
            {
                "kind": entry["status"],
                "bay_id": entry["bay_id"],
                "lane_index": entry["lane"],
                "driver_id": entry["driver_id"],
                "vehicle_id": entry["vehicle_id"],
                "start_rel": entry["start_rel"],
                "end_rel": entry["end_rel"],
            }
        )

    return intervals, records_meta


def _solve_cp_sat(
    drivers: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    bays: list[dict[str, Any]],
    candidates: list[_CandidateVisit],
    origin_drive_s: dict[str, list[int]],
    bay_to_bay_drive_s: list[list[int]],
    existing_reservations: list[dict[str, Any]],
    strategy: str,
    base_epoch: int,
    time_budget_s: float,
    locked_visits: list[dict[str, Any]] | None = None,
    efficiency_ref_override: int | None = None,
    skip_stage2_with_hint: dict[str, Any] | None = None,
    excluded_drive_edges: set[tuple[str, str, str]] | None = None,
) -> dict[str, Any]:
    """Build and solve the lexicographic CP-SAT model."""
    t_start = time.perf_counter()
    V = len(drivers)
    N = len(deliveries)
    B = len(bays)
    if V == 0 or N == 0 or B == 0 or not candidates:
        return {
            "solver_status": SOLVER_STATUS_INFEASIBLE if N > 0 else SOLVER_STATUS_OPTIMAL,
            "visits": [],
            "served_indices": set(),
            "efficiency_ref_cost": 0,
            "solver_ms": round((time.perf_counter() - t_start) * 1000, 1),
        }

    S = min(8, N) if V == 1 else min(5, max(2, math.ceil(N / V) + 1))  # max visits per driver
    H = 86400

    bay_open_rel: list[int] = []
    bay_close_rel: list[int] = []
    bay_ttl_rel: list[int] = []
    for b in bays:
        o, cl, tl = _bay_window_rel(b, base_epoch)
        bay_open_rel.append(o)
        bay_close_rel.append(cl)
        bay_ttl_rel.append(tl)

    # Flattened (B+1)*(B+1) drive-time matrix where index B means "unused" (0 seconds)
    flat_bay_drive = []
    for i in range(B + 1):
        for j in range(B + 1):
            if i == B or j == B:
                flat_bay_drive.append(0)
            else:
                flat_bay_drive.append(int(bay_to_bay_drive_s[i][j]))

    # Compatibility matrix: which candidates each driver can execute
    compat: dict[int, list[_CandidateVisit]] = {v: [] for v in range(V)}
    for v_idx, drv in enumerate(drivers):
        rem_payload = max(0.0, float(drv["payload_kg"]) - float(drv.get("locked_weight_kg", 0.0)))
        excl = set(drv.get("excluded_bays") or [])
        for c in candidates:
            b = bays[c.bay_idx]
            if b["id"] in excl:
                continue
            if b.get("restricted_vehicle") and b["restricted_vehicle"] != drv["vehicle_id"]:
                continue
            if any(
                deliveries[d_idx].get("locked_driver_id")
                and deliveries[d_idx]["locked_driver_id"] != drv["id"]
                for d_idx in c.stop_indices
            ):
                continue
            if c.weight_kg > float(drv["carry_kg"]) + 1e-9:
                continue
            if c.package_count > int(drv["max_packages"]):
                continue
            if c.walk_m > int(drv["max_walk_m"]):
                continue
            if c.weight_kg > rem_payload + 1e-9:
                continue
            compat[v_idx].append(c)

    model = cp_model.CpModel()
    use: dict[tuple[int, int, int], cp_model.IntVar] = {}
    slot_used: dict[tuple[int, int], cp_model.IntVar] = {}
    slot_bay: dict[tuple[int, int], cp_model.IntVar] = {}
    lane_choice: dict[tuple[int, int, int, int], cp_model.IntVar] = {}
    drive_var: dict[tuple[int, int], cp_model.IntVar] = {}
    arrival_var: dict[tuple[int, int], cp_model.IntVar] = {}
    start_var: dict[tuple[int, int], cp_model.IntVar] = {}
    end_var: dict[tuple[int, int], cp_model.IntVar] = {}
    wait_var: dict[tuple[int, int], cp_model.IntVar] = {}
    occ_var: dict[tuple[int, int], cp_model.IntVar] = {}
    disrupt_var: dict[tuple[int, int], cp_model.IntVar] = {}

    canonical_fixed, _ = _build_canonical_protected_intervals(
        bays=bays,
        existing_reservations=existing_reservations,
        locked_visits=locked_visits,
        base_epoch=base_epoch,
        horizon=H,
    )
    bay_lane_intervals: dict[tuple[int, int], list[cp_model.IntervalVar]] = {
        (b_idx, lane): [
            model.NewFixedSizeIntervalVar(r_s, max(1, r_e - r_s), name)
            for (r_s, r_e, name) in fixed_list
        ]
        for (b_idx, lane), fixed_list in canonical_fixed.items()
    }

    delivery_cover_vars: dict[int, list[cp_model.IntVar]] = {d: [] for d in range(N)}
    driver_deliveries: list[cp_model.IntVar] = []
    driver_work: list[cp_model.IntVar] = []
    driver_cost: list[cp_model.IntVar] = []
    late_vars: list[cp_model.IntVar] = []
    served_vars: list[cp_model.IntVar] = []

    fleet_finish = model.NewIntVar(0, H, "fleet_finish")

    for d_idx in range(N):
        sv = model.NewBoolVar(f"served_{d_idx}")
        served_vars.append(sv)
        lv = model.NewIntVar(0, H, f"late_{d_idx}")
        late_vars.append(lv)

    for v_idx, drv in enumerate(drivers):
        drv_compat = compat[v_idx]
        ready_rel = max(0, int(math.ceil(float(drv.get("ready_time", base_epoch)) - base_epoch)))
        drv_origin_drives = [int(x) for x in origin_drive_s[drv["id"]]] + [0]
        drv_slots_count_terms = []
        drv_work_terms = []
        drv_disrupt_terms = []

        for s in range(S):
            su = model.NewBoolVar(f"su_{v_idx}_{s}")
            sb = model.NewIntVar(0, B, f"sb_{v_idx}_{s}")
            dv = model.NewIntVar(0, H, f"drv_{v_idx}_{s}")
            av = model.NewIntVar(0, H, f"arr_{v_idx}_{s}")
            sv_time = model.NewIntVar(0, H, f"st_{v_idx}_{s}")
            ev = model.NewIntVar(0, H, f"end_{v_idx}_{s}")
            wv = model.NewIntVar(0, H, f"wait_{v_idx}_{s}")
            ov = model.NewIntVar(0, H, f"occ_{v_idx}_{s}")
            disp = model.NewIntVar(0, H, f"disp_{v_idx}_{s}")

            slot_used[(v_idx, s)] = su
            slot_bay[(v_idx, s)] = sb
            drive_var[(v_idx, s)] = dv
            arrival_var[(v_idx, s)] = av
            start_var[(v_idx, s)] = sv_time
            end_var[(v_idx, s)] = ev
            wait_var[(v_idx, s)] = wv
            occ_var[(v_idx, s)] = ov
            disrupt_var[(v_idx, s)] = disp

            slot_cand_vars = []
            bay_group_vars: dict[int, list[cp_model.IntVar]] = {b_i: [] for b_i in range(B)}

            for c in drv_compat:
                uv = model.NewBoolVar(f"u_{v_idx}_{s}_{c.cid}")
                use[(v_idx, s, c.cid)] = uv
                slot_cand_vars.append(uv)
                bay_group_vars[c.bay_idx].append(uv)
                drv_slots_count_terms.append(len(c.stop_indices) * uv)
                for pos_i, d_idx in enumerate(c.stop_indices):
                    delivery_cover_vars[d_idx].append(uv)
                    dl = c.deadlines_rel[pos_i]
                    if dl is not None:
                        model.Add(
                            late_vars[d_idx] >= sv_time + c.stop_offsets[pos_i] - dl
                        ).OnlyEnforceIf(uv)

            model.Add(sum(slot_cand_vars) == su)
            if s > 0:
                model.Add(su <= slot_used[(v_idx, s - 1)])

            is_b_vars: list[cp_model.IntVar] = []
            for b_i in range(B):
                is_b = model.NewBoolVar(f"isb_{v_idx}_{s}_{b_i}")
                is_b_vars.append(is_b)
                if bay_group_vars[b_i]:
                    model.Add(is_b == sum(bay_group_vars[b_i]))
                else:
                    model.Add(is_b == 0)

            model.Add(sb == B).OnlyEnforceIf(su.Not())
            for b_i in range(B):
                model.Add(sb == b_i).OnlyEnforceIf(is_b_vars[b_i])

            model.Add(ov == sum(c.occupancy_s * use[(v_idx, s, c.cid)] for c in drv_compat))
            model.Add(disp == sum(c.failure_s * use[(v_idx, s, c.cid)] for c in drv_compat))

            if s == 0:
                if excluded_drive_edges:
                    for b_i in range(B):
                        if ("ORIGIN", drv["id"], bays[b_i]["id"]) in excluded_drive_edges or drv_origin_drives[b_i] >= H:
                            model.Add(is_b_vars[b_i] == 0)
                model.Add(
                    dv == sum(drv_origin_drives[b_i] * is_b_vars[b_i] for b_i in range(B))
                )
                model.Add(av == ready_rel + dv)
            else:
                prev_is_b = prev_slot_is_b  # type: ignore[name-defined]
                trans_terms = []
                for b1 in range(B):
                    for b2 in range(B):
                        if (
                            (excluded_drive_edges and ("BAY", bays[b1]["id"], bays[b2]["id"]) in excluded_drive_edges)
                            or int(bay_to_bay_drive_s[b1][b2]) >= H
                        ):
                            model.Add(prev_is_b[b1] + is_b_vars[b2] <= 1)
                        d_sec = int(bay_to_bay_drive_s[b1][b2])
                        if d_sec > 0:
                            t_b = model.NewBoolVar(f"tr_{v_idx}_{s}_{b1}_{b2}")
                            model.Add(t_b >= prev_is_b[b1] + is_b_vars[b2] - 1)
                            trans_terms.append(d_sec * t_b)
                model.Add(dv == sum(trans_terms))
                model.Add(av == end_var[(v_idx, s - 1)] + dv)
            prev_slot_is_b = is_b_vars

            model.Add(
                sv_time >= sum(bay_open_rel[b_i] * is_b_vars[b_i] for b_i in range(B))
            )
            for b_i in range(B):
                if bay_ttl_rel[b_i] < H:
                    model.Add(sv_time <= bay_ttl_rel[b_i]).OnlyEnforceIf(is_b_vars[b_i])
                if bay_close_rel[b_i] < H:
                    model.Add(ev <= bay_close_rel[b_i]).OnlyEnforceIf(is_b_vars[b_i])

            model.Add(sv_time >= av)
            model.Add(sv_time == av).OnlyEnforceIf(su.Not())
            model.Add(ev == sv_time + ov)
            model.Add(wv == sv_time - av)
            model.Add(fleet_finish >= ev).OnlyEnforceIf(su)

            drv_work_terms.extend([dv, wv, ov])
            drv_disrupt_terms.append(disp)

            # Lane assignment for shared parking capacity
            for b_i, b in enumerate(bays):
                if not bay_group_vars[b_i]:
                    continue
                cap = int(b["capacity"])
                lane_bools = []
                for lane in range(cap):
                    lb = model.NewBoolVar(f"ln_{v_idx}_{s}_{b_i}_{lane}")
                    lane_bools.append(lb)
                    lane_choice[(v_idx, s, b_i, lane)] = lb
                    iv = model.NewOptionalIntervalVar(
                        sv_time, ov + LANE_BUFFER_SECONDS, ev + LANE_BUFFER_SECONDS, lb, f"iv_{v_idx}_{s}_{b_i}_{lane}"
                    )
                    bay_lane_intervals[(b_i, lane)].append(iv)
                model.Add(sum(lane_bools) == sum(bay_group_vars[b_i]))

        # Vehicle payload constraint (grams / centigrams -> scale by 100)
        rem_payload_cg = max(
            0, int(round((float(drv["payload_kg"]) - float(drv.get("locked_weight_kg", 0.0))) * 100))
        )
        model.Add(
            sum(
                int(round(c.weight_kg * 100)) * use[(v_idx, s, c.cid)]
                for s in range(S)
                for c in drv_compat
            )
            <= rem_payload_cg
        )

        dc = model.NewIntVar(0, N, f"dc_{v_idx}")
        model.Add(dc == sum(drv_slots_count_terms))
        driver_deliveries.append(dc)

        dw = model.NewIntVar(0, H * S, f"dw_{v_idx}")
        model.Add(dw == sum(drv_work_terms))
        driver_work.append(dw)

        dcost = model.NewIntVar(0, H * S * 2, f"dcost_{v_idx}")
        model.Add(dcost == dw + sum(drv_disrupt_terms))
        driver_cost.append(dcost)

    for d_idx in range(N):
        model.Add(sum(delivery_cover_vars[d_idx]) == served_vars[d_idx])
        if deliveries[d_idx].get("required"):
            model.Add(served_vars[d_idx] == 1)
        model.Add(late_vars[d_idx] == 0).OnlyEnforceIf(served_vars[d_idx].Not())

    for key, intervals in bay_lane_intervals.items():
        if len(intervals) > 1:
            model.AddNoOverlap(intervals)

    served_count = model.NewIntVar(0, N, "served_count")
    model.Add(served_count == sum(served_vars))

    priority_score = model.NewIntVar(0, N * 5, "priority_score")
    model.Add(
        priority_score
        == sum(int(deliveries[d_idx].get("priority", 1)) * served_vars[d_idx] for d_idx in range(N))
    )

    lateness_sum = model.NewIntVar(0, H * N, "lateness_sum")
    model.Add(lateness_sum == sum(late_vars))

    total_cost = model.NewIntVar(0, H * S * 2 * V, "total_cost")
    model.Add(total_cost == sum(driver_cost))

    # Stage 1 & Stage 2: Can be skipped if we already solved EFFICIENCY on identical inputs
    if skip_stage2_with_hint is not None:
        best_served = int(skip_stage2_with_hint["best_served"])
        best_prio = int(skip_stage2_with_hint["best_prio"])
        best_late = int(skip_stage2_with_hint["best_late"])
        e_ref = int(skip_stage2_with_hint["e_ref"])
        overall_status = skip_stage2_with_hint["status"]
        hint_map: dict[tuple[int, int, int], int] = skip_stage2_with_hint["use_values"]
        model.Add(served_count >= best_served)
        model.Add(priority_score >= best_prio)
        model.Add(lateness_sum <= best_late)
        active_solver = None
    else:
        # Stage 1: Maximize served deliveries -> priority -> minimize lateness
        # Greedy warm-start hint so Stage 1 starts immediately with high coverage
        greedy_covered: set[int] = set()
        greedy_slots: list[int] = [0] * V
        greedy_wt: list[float] = [0.0] * V
        greedy_hints: dict[tuple[int, int, int], int] = {}
        ordered_cands = sorted(
            candidates, key=lambda c: (-len(c.stop_indices), -c.priority_sum, c.walk_m)
        )
        for c in ordered_cands:
            if any(idx in greedy_covered for idx in c.stop_indices):
                continue
            best_v = None
            for v_idx in sorted(range(V), key=lambda vi: greedy_slots[vi]):
                if greedy_slots[v_idx] >= S:
                    continue
                if c not in compat[v_idx]:
                    continue
                rem_p = float(drivers[v_idx]["payload_kg"]) - float(drivers[v_idx].get("locked_weight_kg", 0.0))
                if greedy_wt[v_idx] + c.weight_kg <= rem_p + 1e-9:
                    best_v = v_idx
                    break
            if best_v is not None:
                greedy_hints[(best_v, greedy_slots[best_v], c.cid)] = 1
                greedy_slots[best_v] += 1
                greedy_wt[best_v] += c.weight_kg
                greedy_covered.update(c.stop_indices)
        for k, val in greedy_hints.items():
            if k in use:
                model.AddHint(use[k], val)

        model.Maximize(served_count * 10**9 + priority_score * 10**7 - lateness_sum)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 4
        solver.parameters.random_seed = 42
        solver.parameters.max_time_in_seconds = max(
            0.05, min(time_budget_s, max(2.4, time_budget_s * 0.55))
        )

        st1 = solver.Solve(model)
        if st1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            status = (
                SOLVER_STATUS_INFEASIBLE
                if st1 == cp_model.INFEASIBLE
                else SOLVER_STATUS_TIMEOUT
            )
            return {
                "solver_status": status,
                "visits": [],
                "served_indices": set(),
                "efficiency_ref_cost": 0,
                "solver_ms": round((time.perf_counter() - t_start) * 1000, 1),
            }

        best_served = solver.Value(served_count)
        best_prio = solver.Value(priority_score)
        best_late = solver.Value(lateness_sum)

        if best_served == 0:
            return {
                "solver_status": SOLVER_STATUS_INFEASIBLE,
                "visits": [],
                "served_indices": set(),
                "efficiency_ref_cost": 0,
                "solver_ms": round((time.perf_counter() - t_start) * 1000, 1),
            }

        # Lock Stage 1 outcomes
        model.Add(served_count >= best_served)
        model.Add(priority_score >= best_prio)
        model.Add(lateness_sum <= best_late)

        # Stage 2: Efficiency Reference (minimize total operational cost, tie-break fleet_finish)
        model.Minimize(total_cost * 10**5 + fleet_finish)
        rem_budget = max(0.05, time_budget_s - (time.perf_counter() - t_start))
        solver2 = cp_model.CpSolver()
        solver2.parameters.num_search_workers = 4
        solver2.parameters.random_seed = 42
        solver2.parameters.max_time_in_seconds = (
            rem_budget if strategy == "EFFICIENCY" else max(0.05, rem_budget * 0.45)
        )
        model.ClearHints()
        for var in use.values():
            model.AddHint(var, solver.Value(var))

        st2 = solver2.Solve(model)
        if st2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            active_solver = solver
            overall_status = SOLVER_STATUS_FEASIBLE
            e_ref = efficiency_ref_override if efficiency_ref_override is not None else solver.Value(total_cost)
        else:
            active_solver = solver2
            overall_status = (
                SOLVER_STATUS_OPTIMAL
                if st1 == cp_model.OPTIMAL and st2 == cp_model.OPTIMAL
                else SOLVER_STATUS_FEASIBLE
            )
            e_ref = (
                min(efficiency_ref_override, solver2.Value(total_cost))
                if efficiency_ref_override is not None
                else solver2.Value(total_cost)
            )
        hint_map = {k: active_solver.Value(var) for k, var in use.items()}

    if strategy != "EFFICIENCY":
        budget_pct = STRATEGY_BUDGET_PCT[strategy]
        cost_cap = (e_ref * budget_pct) // 100
        model.Add(total_cost <= cost_cap)

        min_deliv = model.NewIntVar(0, N, "min_deliv")
        max_deliv = model.NewIntVar(0, N, "max_deliv")
        for dc in driver_deliveries:
            model.Add(min_deliv <= dc)
            model.Add(max_deliv >= dc)
        gap_stops = model.NewIntVar(0, N, "gap_stops")
        model.Add(gap_stops == max_deliv - min_deliv)

        # Stage 3a: Minimize projected earnings gap (range 0..N)
        model.Minimize(gap_stops)
        rem_budget3 = max(0.05, (time_budget_s - (time.perf_counter() - t_start)) * 0.6)
        solver3 = cp_model.CpSolver()
        solver3.parameters.num_search_workers = 4
        solver3.parameters.random_seed = 42
        solver3.parameters.max_time_in_seconds = rem_budget3
        model.ClearHints()
        if active_solver is None or active_solver.Value(total_cost) <= cost_cap:
            for k, var in use.items():
                if k in hint_map:
                    model.AddHint(var, hint_map[k])

        st3 = solver3.Solve(model)
        if st3 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            best_gap = solver3.Value(gap_stops)
            model.Add(gap_stops <= best_gap)
            # Stage 3b: Break ties using total operational cost, then fleet completion time
            model.Minimize(total_cost * 10**5 + fleet_finish)
            rem_budget4 = max(0.05, time_budget_s - (time.perf_counter() - t_start))
            solver4 = cp_model.CpSolver()
            solver4.parameters.num_search_workers = 4
            solver4.parameters.random_seed = 42
            solver4.parameters.max_time_in_seconds = rem_budget4
            model.ClearHints()
            for var in use.values():
                model.AddHint(var, solver3.Value(var))
            st4 = solver4.Solve(model)
            if st4 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                active_solver = solver4
                overall_status = (
                    SOLVER_STATUS_OPTIMAL
                    if overall_status == SOLVER_STATUS_OPTIMAL
                    and st3 == cp_model.OPTIMAL
                    and st4 == cp_model.OPTIMAL
                    else SOLVER_STATUS_FEASIBLE
                )
            else:
                active_solver = solver3
                overall_status = SOLVER_STATUS_FEASIBLE
        elif active_solver is None:
            # Re-solve Stage 2 if hint failed unexpectedly
            return _solve_cp_sat(
                drivers,
                deliveries,
                bays,
                candidates,
                origin_drive_s,
                bay_to_bay_drive_s,
                existing_reservations,
                "EFFICIENCY",
                base_epoch,
                1.0,
                locked_visits,
            )
        else:
            overall_status = SOLVER_STATUS_FEASIBLE

    assert active_solver is not None
    stage2_snapshot = {
        "best_served": best_served,
        "best_prio": best_prio,
        "best_late": best_late,
        "e_ref": e_ref,
        "status": overall_status,
        "use_values": {k: active_solver.Value(var) for k, var in use.items()},
    }

    # Extract visits
    visits_out: list[dict[str, Any]] = []
    served_indices: set[int] = set()
    for v_idx, drv in enumerate(drivers):
        drv_compat = compat[v_idx]
        for s in range(S):
            chosen = next((c for c in drv_compat if active_solver.Value(use[(v_idx, s, c.cid)])), None)
            if chosen is None:
                continue
            b = bays[chosen.bay_idx]
            ln_found = next(
                (
                    ln
                    for ln in range(int(b["capacity"]))
                    if (v_idx, s, chosen.bay_idx, ln) in lane_choice
                    and active_solver.Value(lane_choice[(v_idx, s, chosen.bay_idx, ln)])
                ),
                0,
            )
            st_val = active_solver.Value(start_var[(v_idx, s)])
            en_val = active_solver.Value(end_var[(v_idx, s)])
            arr_val = active_solver.Value(arrival_var[(v_idx, s)])
            dr_val = active_solver.Value(drive_var[(v_idx, s)])
            wt_val = active_solver.Value(wait_var[(v_idx, s)])
            served_indices.update(chosen.stop_indices)

            visits_out.append(
                {
                    "driver_id": drv["id"],
                    "vehicle_id": drv["vehicle_id"],
                    "bay_id": b["id"],
                    "bay_name": b["name"],
                    "visit_order": s,
                    "lane_index": ln_found,
                    "stop_indices": list(chosen.stop_indices),
                    "stop_ids": list(chosen.stop_ids),
                    "arrival_time": base_epoch + arr_val,
                    "start_time": base_epoch + st_val,
                    "end_time": base_epoch + en_val,
                    "start_rel": st_val,
                    "end_rel": en_val,
                    "drive_seconds": dr_val,
                    "search_seconds": chosen.search_s,
                    "wait_seconds": wt_val,
                    "walk_seconds": chosen.walk_s,
                    "walk_meters": chosen.walk_m,
                    "service_seconds": chosen.service_s,
                    "disruption_seconds": chosen.failure_s,
                    "total_cost_seconds": dr_val + wt_val + chosen.occupancy_s + chosen.failure_s,
                    "weight_kg": chosen.weight_kg,
                    "package_count": chosen.package_count,
                    "walk_legs": chosen.walk_legs,
                    "walk_polyline": chosen.walk_polyline,
                    "stop_offsets": list(chosen.stop_offsets),
                }
            )

    return {
        "solver_status": overall_status,
        "visits": visits_out,
        "served_indices": served_indices,
        "efficiency_ref_cost": e_ref,
        "stage2_snapshot": stage2_snapshot,
        "solver_ms": round((time.perf_counter() - t_start) * 1000, 1),
    }


def optimize_fleet(
    depot: dict[str, Any],
    drivers: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    bays: list[dict[str, Any]],
    provider: Any,
    strategy: str = "BALANCED",
    earning_rate_paise: int = 4000,
    now: float | None = None,
    existing_reservations: list[dict[str, Any]] | None = None,
    locked_visits: list[dict[str, Any]] | None = None,
    time_budget_seconds: float = 8.5,
    efficiency_ref_override: int | None = None,
    _stage2_hint: dict[str, Any] | None = None,
    _route_cache: _RequestRoutingCache | None = None,
) -> dict[str, Any]:
    """Run constrained multi-driver fleet optimization with staged provider validation."""
    if strategy not in STRATEGY_BUDGET_PCT:
        raise ValueError(f"Unsupported optimization strategy: {strategy}")

    req_start_mono = time.monotonic()
    budget_s = min(10.0, max(0.2, float(time_budget_seconds)))
    current_time = time.time() if now is None else float(now)
    base_epoch = int(math.floor(current_time))
    eligible_drivers = [d for d in drivers if d.get("available", True)]
    eligible_bays = []
    bay_rejection_reasons: dict[str, str] = {}
    for b in bays:
        ok, reason = _bay_is_fresh_and_open(b, current_time)
        if ok:
            eligible_bays.append(b)
        else:
            bay_rejection_reasons[b["id"]] = reason

    if not eligible_drivers:
        return _empty_result(
            strategy=strategy,
            status=SOLVER_STATUS_INFEASIBLE,
            deliveries=deliveries,
            drivers=[],
            earning_rate_paise=earning_rate_paise,
            default_unassigned_reason="No available drivers selected for dispatch.",
            warning="Mark at least one driver available before optimizing.",
        )

    if not deliveries:
        return _empty_result(
            strategy=strategy,
            status=SOLVER_STATUS_OPTIMAL,
            deliveries=[],
            drivers=eligible_drivers,
            earning_rate_paise=earning_rate_paise,
            all_routes_validated=True,
        )

    if not eligible_bays:
        return _empty_result(
            strategy=strategy,
            status=SOLVER_STATUS_INFEASIBLE,
            deliveries=deliveries,
            drivers=eligible_drivers,
            earning_rate_paise=earning_rate_paise,
            default_unassigned_reason="No eligible open parking bay satisfies freshness and access rules.",
            warning="Ensure at least one parking bay is AVAILABLE_REPORTED, permitted, and within freshness TTL.",
        )

    if not getattr(provider, "key", ""):
        return _empty_result(
            strategy=strategy,
            status=SOLVER_STATUS_PROVIDER_UNAVAILABLE,
            deliveries=deliveries,
            drivers=eligible_drivers,
            earning_rate_paise=earning_rate_paise,
            default_unassigned_reason="Routing provider is unavailable.",
            warning="Configure GOOGLE_ROUTES_API_KEY on the backend before running live fleet routing.",
        )

    cache = _route_cache if _route_cache is not None else _RequestRoutingCache(provider)
    req_start_reqs = cache.routing_requests
    req_start_elems = cache.matrix_elements
    req_start_prov_s = cache.provider_time_s
    B = len(eligible_bays)
    try:
        # Step 1: Fetch traffic-aware driving matrix from each driver origin + inter-bay matrix
        origin_drive_s: dict[str, list[int]] = {}
        origin_drive_m: dict[str, list[int]] = {}
        for drv in eligible_drivers:
            orig = {
                "latitude": drv.get("origin_lat", depot["latitude"]),
                "longitude": drv.get("origin_lng", depot["longitude"]),
            }
            row = cache.drive_row(orig, eligible_bays)
            origin_drive_s[drv["id"]] = [
                int(cell["seconds"]) if cell is not None else 86400 for cell in row
            ]
            origin_drive_m[drv["id"]] = [
                int(cell["meters"]) if cell is not None else 0 for cell in row
            ]

        bay_to_bay_drive_s: list[list[int]] = [[0] * B for _ in range(B)]
        bay_to_bay_drive_m: list[list[int]] = [[0] * B for _ in range(B)]
        for i, b in enumerate(eligible_bays):
            row = cache.drive_row(b, eligible_bays)
            for j, cell in enumerate(row):
                if i == j:
                    bay_to_bay_drive_s[i][j] = 0
                    bay_to_bay_drive_m[i][j] = 0
                elif cell is not None:
                    bay_to_bay_drive_s[i][j] = int(cell["seconds"])
                    bay_to_bay_drive_m[i][j] = int(cell["meters"])
                else:
                    bay_to_bay_drive_s[i][j] = 86400
                    bay_to_bay_drive_m[i][j] = 0
    except RoutingError as exc:
        return _empty_result(
            strategy=strategy,
            status=SOLVER_STATUS_PROVIDER_UNAVAILABLE,
            deliveries=deliveries,
            drivers=eligible_drivers,
            earning_rate_paise=earning_rate_paise,
            default_unassigned_reason="Routing provider failed while computing road estimates.",
            warning=str(exc),
            telemetry={
                "candidate_gen_ms": 0.0,
                "solver_ms": 0.0,
                "provider_ms": round((cache.provider_time_s - req_start_prov_s) * 1000, 1),
                "total_ms": round((time.monotonic() - req_start_mono) * 1000, 1),
                "refinement_rounds": 0,
                "routing_requests": cache.routing_requests - req_start_reqs,
                "matrix_elements": cache.matrix_elements - req_start_elems,
                "final_solver_status": SOLVER_STATUS_PROVIDER_UNAVAILABLE,
            },
        )

    excluded_keys: set[tuple[str, tuple[str, ...]]] = set()
    excluded_drive_edges: set[tuple[str, str, str]] = set()
    walk_overrides: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    delivery_by_id = {d["delivery_id"]: d for d in deliveries}
    bay_by_id = {b["id"]: b for b in eligible_bays}
    bay_idx_map = {b["id"]: i for i, b in enumerate(eligible_bays)}
    drv_by_id = {d["id"]: d for d in eligible_drivers}
    canonical_fixed, _ = _build_canonical_protected_intervals(
        bays=eligible_bays,
        existing_reservations=existing_reservations or [],
        locked_visits=locked_visits,
        base_epoch=base_epoch,
        horizon=86400,
    )
    bay_windows = {b["id"]: _bay_window_rel(b, base_epoch) for b in eligible_bays}
    max_driver_walk = max(int(d["max_walk_m"]) for d in eligible_drivers)

    # Step 2: Solve + validate selected routes with Google Directions (up to 3 bounded refinement rounds)
    validated_best: dict[str, Any] | None = None
    last_sol: dict[str, Any] | None = None
    last_reasons: dict[str, str] = {}
    extra_stop_reasons: dict[str, str] = {}
    candidate_gen_s = 0.0
    solver_compute_s = 0.0
    refinement_rounds = 0
    budget_exhausted = False
    no_route_rejects = 0
    last_partial_visits: list[dict[str, Any]] = []
    last_partial_drives: dict[Any, dict[str, Any]] = {}
    last_partial_walks: dict[Any, dict[str, Any]] = {}
    last_round_candidates_remaining = False
    active_hint = _stage2_hint

    for _round in range(3):
        solver_spent_s = candidate_gen_s + solver_compute_s
        remaining_solver_s = budget_s - solver_spent_s
        if _round > 0 and remaining_solver_s <= 0.15:
            budget_exhausted = True
            break

        refinement_rounds = _round + 1
        tg0 = time.monotonic()
        candidates, gen_reasons = _generate_candidates(
            eligible_bays,
            deliveries,
            eligible_drivers,
            base_epoch,
            excluded_keys,
            walk_overrides,
        )
        candidate_gen_s += max(0.0, time.monotonic() - tg0)
        remaining_solver_s = max(0.1, budget_s - (candidate_gen_s + solver_compute_s))
        # Reserve budget on Round 0 so a duration-refinement pass (Round 1) can still run if needed.
        round_budget_s = (
            max(2.6, remaining_solver_s * 0.65)
            if (_round == 0 and remaining_solver_s >= 3.5)
            else remaining_solver_s
        )
        round_budget_s = min(remaining_solver_s, round_budget_s)

        ts0 = time.monotonic()
        sol = _solve_cp_sat(
            drivers=eligible_drivers,
            deliveries=deliveries,
            bays=eligible_bays,
            candidates=candidates,
            origin_drive_s=origin_drive_s,
            bay_to_bay_drive_s=bay_to_bay_drive_s,
            existing_reservations=existing_reservations or [],
            strategy=strategy,
            base_epoch=base_epoch,
            time_budget_s=round_budget_s,
            locked_visits=locked_visits,
            efficiency_ref_override=efficiency_ref_override,
            skip_stage2_with_hint=active_hint if _round == 0 else None,
            excluded_drive_edges=excluded_drive_edges,
        )
        solver_compute_s += max(0.0, time.monotonic() - ts0)
        last_sol = sol
        last_reasons = gen_reasons
        if not sol["visits"]:
            break

        # Validate selected driving legs and walking circuits with actual provider directions
        invalidated = False
        active_hint = None
        visits_by_driver: dict[str, list[dict[str, Any]]] = {}
        for v in sol["visits"]:
            visits_by_driver.setdefault(v["driver_id"], []).append(v)

        round_drives: dict[Any, dict[str, Any]] = {}
        round_walks: dict[Any, dict[str, Any]] = {}
        visit_drive_walk: dict[tuple[str, int], tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any]]] = {}

        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                drive_futures: dict[tuple[str, int], tuple[Any, Any, dict[str, Any], str | None]] = {}
                walk_futures: dict[tuple[str, int], tuple[Any, Any]] = {}
                for drv_id, d_visits in visits_by_driver.items():
                    d_visits.sort(key=lambda x: x["visit_order"])
                    drv = drv_by_id[drv_id]
                    prev_pt: dict[str, Any] = {
                        "latitude": drv.get("origin_lat", depot["latitude"]),
                        "longitude": drv.get("origin_lng", depot["longitude"]),
                    }
                    prev_bay_id: str | None = None
                    for v in d_visits:
                        b = bay_by_id[v["bay_id"]]
                        stops = [delivery_by_id[sid] for sid in v["stop_ids"]]
                        d_key = _drive_route_key(drv_id, prev_pt, v["bay_id"], b)
                        w_key = _walk_route_key(v["bay_id"], v["stop_ids"], b, stops)
                        drive_futures[(drv_id, v["visit_order"])] = (
                            pool.submit(cache.directions, [prev_pt, b], "DRIVE"),
                            d_key,
                            v,
                            prev_bay_id,
                        )
                        walk_futures[(drv_id, v["visit_order"])] = (
                            pool.submit(cache.directions, [b, *stops, b], "WALK"),
                            w_key,
                        )
                        prev_pt = b
                        prev_bay_id = v["bay_id"]

                for (drv_id, vo), (w_fut, w_key) in walk_futures.items():
                    w_res = w_fut.result()
                    _, d_key, v, _ = drive_futures[(drv_id, vo)]
                    drv = drv_by_id[drv_id]
                    b = bay_by_id[v["bay_id"]]
                    stop_ids_t = tuple(v["stop_ids"])
                    visit_valid = True
                    if not w_res:
                        no_route_rejects += 1
                        excluded_keys.add((v["bay_id"], stop_ids_t))
                        for sid in stop_ids_t:
                            extra_stop_reasons[sid] = "No provider walking route exists from selected parking bay."
                        visit_valid = False
                        invalidated = True
                    else:
                        actual_walk_m = int(w_res["meters"])
                        actual_walk_s = int(w_res["seconds"])
                        actual_occ_s = int(v["search_seconds"]) + actual_walk_s + int(v["service_seconds"])
                        walk_overrides[(v["bay_id"], stop_ids_t)] = w_res
                        if actual_walk_m > int(drv["max_walk_m"]):
                            if actual_walk_m > max_driver_walk or len(eligible_drivers) == 1:
                                excluded_keys.add((v["bay_id"], stop_ids_t))
                            for sid in stop_ids_t:
                                extra_stop_reasons[sid] = (
                                    f"Validated walk distance {actual_walk_m} m exceeds driver limit ({drv['max_walk_m']} m)."
                                )
                            visit_valid = False
                            invalidated = True
                        elif actual_occ_s > int(b["max_minutes"]) * 60:
                            excluded_keys.add((v["bay_id"], stop_ids_t))
                            for sid in stop_ids_t:
                                extra_stop_reasons[sid] = (
                                    f"Validated walking duration pushes occupancy ({actual_occ_s}s) past bay max stay."
                                )
                            visit_valid = False
                            invalidated = True
                        elif abs(actual_walk_s - int(v["walk_seconds"])) > 5:
                            invalidated = True
                        if visit_valid:
                            round_walks[w_key] = w_res
                    visit_drive_walk[(drv_id, vo)] = (
                        None,
                        w_res if visit_valid else None,
                        {"d_key": d_key, "w_key": w_key, "v": v},
                    )

                for (drv_id, vo), (d_fut, d_key, v, prev_bid) in sorted(drive_futures.items()):
                    d_res = d_fut.result()
                    b_idx = bay_idx_map[v["bay_id"]]
                    prev_b_idx = bay_idx_map[prev_bid] if prev_bid is not None else None
                    _, w_res_ok, meta = visit_drive_walk[(drv_id, vo)]
                    stop_ids_t = tuple(v["stop_ids"])
                    if not d_res:
                        no_route_rejects += 1
                        if prev_b_idx is None:
                            origin_drive_s[drv_id][b_idx] = 86400
                            excluded_drive_edges.add(("ORIGIN", drv_id, v["bay_id"]))
                        else:
                            bay_to_bay_drive_s[prev_b_idx][b_idx] = 86400
                            excluded_drive_edges.add(("BAY", prev_bid or "", v["bay_id"]))
                        for sid in stop_ids_t:
                            extra_stop_reasons.setdefault(
                                sid, "No provider driving route exists to selected parking bay."
                            )
                        invalidated = True
                        visit_drive_walk[(drv_id, vo)] = (None, w_res_ok, meta)
                    else:
                        round_drives[d_key] = d_res
                        exact_s = int(d_res["seconds"])
                        if abs(exact_s - int(v["drive_seconds"])) > 5:
                            if prev_b_idx is None:
                                origin_drive_s[drv_id][b_idx] = exact_s
                                origin_drive_m[drv_id][b_idx] = int(d_res["meters"])
                            else:
                                bay_to_bay_drive_s[prev_b_idx][b_idx] = exact_s
                                bay_to_bay_drive_m[prev_b_idx][b_idx] = int(d_res["meters"])
                            invalidated = True
                        visit_drive_walk[(drv_id, vo)] = (d_res, w_res_ok, meta)
        except RoutingError as exc:
            return _empty_result(
                strategy=strategy,
                status=SOLVER_STATUS_PROVIDER_UNAVAILABLE,
                deliveries=deliveries,
                drivers=eligible_drivers,
                earning_rate_paise=earning_rate_paise,
                default_unassigned_reason="Routing provider failed during route validation.",
                warning=str(exc),
                telemetry={
                    "candidate_gen_ms": round(candidate_gen_s * 1000, 1),
                    "solver_ms": round(solver_compute_s * 1000, 1),
                    "provider_ms": round((cache.provider_time_s - req_start_prov_s) * 1000, 1),
                    "total_ms": round((time.monotonic() - req_start_mono) * 1000, 1),
                    "refinement_rounds": refinement_rounds,
                    "routing_requests": cache.routing_requests - req_start_reqs,
                    "matrix_elements": cache.matrix_elements - req_start_elems,
                    "final_solver_status": SOLVER_STATUS_PROVIDER_UNAVAILABLE,
                },
            )

        # Post-validation schedule, lane overlap, window, and budget recheck
        schedule_ok = True
        occupied_lanes: dict[tuple[int, int], list[tuple[int, int]]] = {
            k: [(s_r, e_r) for s_r, e_r, _ in v_list]
            for k, v_list in canonical_fixed.items()
        }
        round_partial_visits: list[dict[str, Any]] = []
        round_partial_drives: dict[Any, dict[str, Any]] = {}
        round_partial_walks: dict[Any, dict[str, Any]] = {}
        round_total_op = 0

        # Replay the solver's lane order. Grouping by driver can reverse shared slots.
        ready = {key: max(0, math.ceil(float(d.get("ready_time", base_epoch)) - base_epoch))
                 for key, d in drv_by_id.items()}
        blocked = set()
        for v in sorted(sol["visits"], key=lambda visit: (visit["start_rel"], visit["visit_order"])):
            drv_id = v["driver_id"]
            prev_end_rel = ready[drv_id]
            vo = v["visit_order"]
            d_res, w_res, meta = visit_drive_walk[(drv_id, vo)]
            if not d_res or not w_res or drv_id in blocked:
                blocked.add(drv_id)
                schedule_ok = False
                continue
            b_idx = bay_idx_map[v["bay_id"]]
            b = bay_by_id[v["bay_id"]]
            lane = int(v["lane_index"])
            open_rel, close_rel, ttl_rel = bay_windows[v["bay_id"]]
            actual_drive_s = int(d_res["seconds"])
            actual_walk_s = int(w_res["seconds"])
            actual_occ_s = int(v["search_seconds"]) + actual_walk_s + int(v["service_seconds"])
            arr_rel = prev_end_rel + actual_drive_s
            st_rel = max(arr_rel, open_rel)
            lane_ivs = sorted(occupied_lanes.get((b_idx, lane), []))
            for fs, fe in lane_ivs:
                if st_rel + actual_occ_s + LANE_BUFFER_SECONDS <= fs:
                    break
                if fe > st_rel:
                    st_rel = fe
            end_rel = st_rel + actual_occ_s

            # Check bay hours, TTL, and max duration after realistic wait
            win_ok = (
                (ttl_rel >= 86400 or st_rel <= ttl_rel)
                and (close_rel >= 86400 or end_rel <= close_rel)
                and actual_occ_s <= int(b["max_minutes"]) * 60
            )
            if not win_ok:
                blocked.add(drv_id)
                schedule_ok = False
                invalidated = True
                # Push back bay candidate if lane window, close, or TTL exceeded
                if abs(actual_drive_s - int(v["drive_seconds"])) <= 5 and abs(actual_walk_s - int(v["walk_seconds"])) <= 5:
                    excluded_keys.add((v["bay_id"], tuple(v["stop_ids"])))
                for sid in v["stop_ids"]:
                    extra_stop_reasons.setdefault(
                        sid,
                        "Validated route timing conflicts with parking availability, hours, or reservations.",
                    )
                continue

            occupied_lanes.setdefault((b_idx, lane), []).append((st_rel, end_rel + LANE_BUFFER_SECONDS))
            wait_s = st_rel - arr_rel
            round_total_op += (
                actual_drive_s
                + wait_s
                + int(v["search_seconds"])
                + actual_walk_s
                + int(v["service_seconds"])
                + int(v["disruption_seconds"])
            )
            v_adj = dict(v)
            v_adj["arrival_time"] = float(base_epoch + arr_rel)
            v_adj["start_time"] = float(base_epoch + st_rel)
            v_adj["end_time"] = float(base_epoch + end_rel)
            v_adj["wait_seconds"] = wait_s
            round_partial_visits.append(v_adj)
            round_partial_drives[meta["d_key"]] = d_res
            round_partial_walks[meta["w_key"]] = w_res
            ready[drv_id] = end_rel

        reference = efficiency_ref_override or sol.get("efficiency_ref_cost")
        if strategy != "EFFICIENCY" and reference and round_total_op > reference * STRATEGY_BUDGET_PCT[strategy] // 100:
            # Never retain over-budget visits as a publishable partial plan.
            invalidated = True
            schedule_ok = False
            round_partial_visits.clear()

        if round_partial_visits and len(round_partial_visits) >= len(last_partial_visits):
            last_partial_visits = round_partial_visits
            last_partial_drives = round_partial_drives
            last_partial_walks = round_partial_walks

        # Check if alternate un-excluded candidates exist in case loop ends at max rounds
        rem_check, _ = _generate_candidates(
            eligible_bays,
            deliveries,
            eligible_drivers,
            base_epoch,
            excluded_keys,
            walk_overrides,
        )
        last_round_candidates_remaining = len(rem_check) > 0

        if not invalidated and schedule_ok:
            validated_best = {
                "sol": dict(sol, visits=round_partial_visits),
                "gen_reasons": dict(gen_reasons),
                "drives": round_drives,
                "walks": round_walks,
            }
            break

    # Final assembly: NEVER publish an unvalidated route!
    provider_ms = round((cache.provider_time_s - req_start_prov_s) * 1000, 1)
    telemetry = {
        "candidate_gen_ms": round(candidate_gen_s * 1000, 1),
        "solver_ms": round(solver_compute_s * 1000, 1),
        "provider_ms": provider_ms,
        "total_ms": round((time.monotonic() - req_start_mono) * 1000, 1),
        "refinement_rounds": refinement_rounds,
        "routing_requests": cache.routing_requests - req_start_reqs,
        "matrix_elements": cache.matrix_elements - req_start_elems,
    }

    if validated_best is not None:
        chosen_sol = validated_best["sol"]
        chosen_reasons = dict(validated_best["gen_reasons"])
        chosen_reasons.update(extra_stop_reasons)
        chosen_drives = validated_best["drives"]
        chosen_walks = validated_best["walks"]
        all_validated = True
    elif last_partial_visits:
        partial_status = (
            SOLVER_STATUS_VALIDATION_EXHAUSTED
            if (budget_exhausted or last_round_candidates_remaining)
            else SOLVER_STATUS_FEASIBLE
        )
        chosen_sol = dict(last_sol or {}, visits=last_partial_visits, solver_status=partial_status)
        chosen_reasons = dict(last_reasons)
        chosen_reasons.update(extra_stop_reasons)
        chosen_drives = last_partial_drives
        chosen_walks = last_partial_walks
        all_validated = partial_status == SOLVER_STATUS_FEASIBLE
    else:
        # Zero validated visits exist! Classify failure accurately (NEVER Optimal/Feasible)
        if last_sol and last_sol["solver_status"] == SOLVER_STATUS_TIMEOUT and no_route_rejects == 0:
            fail_status = SOLVER_STATUS_TIMEOUT
            warn = "Solver reached time budget before finding a feasible solution."
        elif no_route_rejects > 0 and (budget_exhausted or (refinement_rounds >= 3 and last_round_candidates_remaining)):
            fail_status = SOLVER_STATUS_VALIDATION_EXHAUSTED
            warn = "Route validation budget exhausted after routing provider returned no valid directions."
        elif no_route_rejects > 0:
            fail_status = SOLVER_STATUS_NO_ROUTE
            warn = "Routing provider returned no valid route for any feasible parking candidate."
        else:
            fail_status = (last_sol or {}).get("solver_status") or SOLVER_STATUS_INFEASIBLE
            if fail_status in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE):
                fail_status = SOLVER_STATUS_INFEASIBLE
            warn = "No feasible validated schedule satisfied vehicle capacity, walking, and parking constraints."
        telemetry["final_solver_status"] = fail_status
        merged_reasons = dict(last_reasons)
        merged_reasons.update(extra_stop_reasons)
        out_empty = _empty_result(
            strategy=strategy,
            status=fail_status,
            deliveries=deliveries,
            drivers=eligible_drivers,
            earning_rate_paise=earning_rate_paise,
            default_unassigned_reason=warn,
            warning=warn,
            telemetry=telemetry,
            all_routes_validated=False,
            stop_reasons=merged_reasons,
        )
        return out_empty

    telemetry["final_solver_status"] = chosen_sol["solver_status"]
    out = _assemble_result(
        strategy=strategy,
        sol=chosen_sol,
        depot=depot,
        drivers=eligible_drivers,
        deliveries=deliveries,
        bays=eligible_bays,
        validated_drives=chosen_drives,
        validated_walks=chosen_walks,
        gen_reasons=chosen_reasons,
        earning_rate_paise=earning_rate_paise,
        base_epoch=base_epoch,
        efficiency_ref_override=efficiency_ref_override,
        telemetry=telemetry,
        all_routes_validated=all_validated,
    )
    out["_stage2_snapshot"] = (
        chosen_sol.get("stage2_snapshot") if refinement_rounds == 1 and all_validated else None
    )
    return out


def _empty_result(
    *,
    strategy: str,
    status: str,
    deliveries: list[dict[str, Any]],
    drivers: list[dict[str, Any]],
    earning_rate_paise: int,
    default_unassigned_reason: str = "",
    warning: str = "",
    telemetry: dict[str, Any] | None = None,
    all_routes_validated: bool = False,
    stop_reasons: dict[str, str] | None = None,
) -> dict[str, Any]:
    fairness = compute_fairness_metrics(
        {d["id"]: 0 for d in drivers},
        {d["id"]: 0 for d in drivers},
        {d["id"]: 0 for d in drivers},
    )
    sr = stop_reasons or {}
    return {
        "strategy": strategy,
        "solver_status": status,
        "solver_ms": (telemetry or {}).get("solver_ms", 0.0),
        "all_routes_validated": all_routes_validated,
        "telemetry": telemetry
        or {
            "candidate_gen_ms": 0.0,
            "solver_ms": 0.0,
            "provider_ms": 0.0,
            "total_ms": 0.0,
            "refinement_rounds": 0,
            "routing_requests": 0,
            "matrix_elements": 0,
            "final_solver_status": status,
        },
        "earning_rate_paise": earning_rate_paise,
        "served_count": 0,
        "unassigned_count": len(deliveries),
        "unassigned_deliveries": [
            {
                "delivery_id": d["delivery_id"],
                "reason": sr.get(d["delivery_id"], default_unassigned_reason or "Unassigned"),
            }
            for d in deliveries
        ],
        "driver_plans": [
            {
                "driver_id": d["id"],
                "driver_name": d["name"],
                "vehicle_id": d["vehicle_id"],
                "color": d.get("color", "#2563EB"),
                "assigned_deliveries": 0,
                "assigned_packages": 0,
                "vehicle_weight_kg": 0.0,
                "payload_kg": float(d["payload_kg"]),
                "parking_visits": 0,
                "driving_meters": 0,
                "walking_meters": 0,
                "estimated_working_seconds": 0,
                "predicted_wait_seconds": 0,
                "expected_earnings_paise": 0,
                "warnings": [warning] if warning else [],
                "visits": [],
            }
            for d in drivers
        ],
        "visits": [],
        "metrics": {
            "total_operational_time_seconds": 0,
            "elapsed_work_time_seconds": 0,
            "expected_disruption_penalty_seconds": 0,
            "fleet_completion_time_seconds": 0,
            "total_driving_seconds": 0,
            "total_parking_search_seconds": 0,
            "total_parking_wait_seconds": 0,
            "total_walking_seconds": 0,
            "total_service_seconds": 0,
            "total_driving_meters": 0,
            "total_walking_meters": 0,
            "efficiency_reference_cost_seconds": 0,
            "cost_vs_efficiency_pct": 0.0,
        },
        "fairness": fairness,
        "warnings": [warning] if warning else [],
        "volatile_polylines": {},
    }


def _assemble_result(
    *,
    strategy: str,
    sol: dict[str, Any],
    depot: dict[str, Any],
    drivers: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    bays: list[dict[str, Any]],
    validated_drives: dict[Any, dict[str, Any]],
    validated_walks: dict[Any, dict[str, Any]],
    gen_reasons: dict[str, str],
    earning_rate_paise: int,
    base_epoch: int,
    efficiency_ref_override: int | None = None,
    telemetry: dict[str, Any] | None = None,
    all_routes_validated: bool = True,
) -> dict[str, Any]:
    bay_map = {b["id"]: b for b in bays}
    delivery_map = {d["delivery_id"]: d for d in deliveries}
    visits = sol["visits"]

    visits_by_driver: dict[str, list[dict[str, Any]]] = {d["id"]: [] for d in drivers}
    for v in visits:
        visits_by_driver[v["driver_id"]].append(v)

    volatile_polylines: dict[tuple[str, int], dict[str, str]] = {}
    all_visits_out: list[dict[str, Any]] = []
    driver_plans: list[dict[str, Any]] = []

    driver_earnings: dict[str, int] = {}
    driver_counts: dict[str, int] = {}
    driver_work: dict[str, int] = {}

    total_drive_s = 0
    total_search_s = 0
    total_wait_s = 0
    total_walk_s = 0
    total_service_s = 0
    total_disrupt_s = 0
    total_drive_m = 0
    total_walk_m = 0
    max_end_rel = 0
    validated_all = all_routes_validated

    for drv in drivers:
        did = drv["id"]
        d_visits = sorted(visits_by_driver[did], key=lambda x: x["visit_order"])
        prev_pt: dict[str, Any] = {
            "latitude": drv.get("origin_lat", depot["latitude"]),
            "longitude": drv.get("origin_lng", depot["longitude"]),
        }
        d_drive_m = 0
        d_walk_m = 0
        d_work_s = 0
        d_wait_s = 0
        d_weight = 0.0
        d_pkgs = 0
        d_stops = 0
        warnings = []
        assembled_d_visits: list[dict[str, Any]] = []

        for seq_idx, v in enumerate(d_visits):
            b = bay_map[v["bay_id"]]
            stops = [delivery_map[sid] for sid in v["stop_ids"]]
            d_key = _drive_route_key(did, prev_pt, v["bay_id"], b)
            w_key = _walk_route_key(v["bay_id"], v["stop_ids"], b, stops)
            v_drive = validated_drives.get(d_key)
            v_walk = validated_walks.get(w_key)

            # Never emit unvalidated visits or fall back to preliminary estimates
            if v_drive is None or v_walk is None:
                validated_all = False
                warnings.append(
                    f"Visit to {v['bay_name']} omitted because live routing validation was incomplete."
                )
                prev_pt = b
                continue

            drive_m = int(v_drive["meters"])
            drive_s = int(v_drive["seconds"])
            walk_m = int(v_walk["meters"])
            walk_s = int(v_walk["seconds"])
            walk_legs = v_walk.get("legs") or v["walk_legs"]

            road_poly = v_drive.get("polyline", "")
            foot_poly = v_walk.get("polyline", "")
            volatile_polylines[(did, seq_idx)] = {
                "road_polyline": road_poly,
                "foot_polyline": foot_poly,
            }

            elapsed_in_bay = int(v["search_seconds"])
            stop_etas: dict[str, float] = {}
            for s_pos, sid in enumerate(v["stop_ids"]):
                leg_s = walk_legs[s_pos]["seconds"] if s_pos < len(walk_legs) else 0
                elapsed_in_bay += leg_s + int(delivery_map[sid]["service_seconds"])
                stop_etas[sid] = float(v["start_time"]) + elapsed_in_bay

            v_out = {
                "driver_id": did,
                "vehicle_id": drv["vehicle_id"],
                "bay_id": v["bay_id"],
                "bay_name": v["bay_name"],
                "visit_order": len(assembled_d_visits),
                "lane_index": v["lane_index"],
                "stop_ids": v["stop_ids"],
                "stop_etas": stop_etas,
                "arrival_time": v["arrival_time"],
                "start_time": v["start_time"],
                "end_time": v["end_time"],
                "drive_seconds": drive_s,
                "drive_meters": drive_m,
                "search_seconds": v["search_seconds"],
                "wait_seconds": v["wait_seconds"],
                "walk_seconds": walk_s,
                "walk_meters": walk_m,
                "service_seconds": v["service_seconds"],
                "disruption_seconds": v["disruption_seconds"],
                "total_cost_seconds": (
                    drive_s
                    + v["wait_seconds"]
                    + v["search_seconds"]
                    + walk_s
                    + v["service_seconds"]
                    + v["disruption_seconds"]
                ),
                "weight_kg": v["weight_kg"],
                "package_count": v["package_count"],
                "legs": walk_legs,
                "validated": True,
                "reason": (
                    f"{strategy.title()} plan · {len(v['stop_ids'])} stop(s) via {v['bay_name']} "
                    f"(lane {v['lane_index'] + 1}, {walk_m} m closed walking circuit)."
                ),
            }
            all_visits_out.append(v_out)
            assembled_d_visits.append(v_out)

            d_drive_m += drive_m
            d_walk_m += walk_m
            d_work_s += drive_s + v["wait_seconds"] + v["search_seconds"] + walk_s + v["service_seconds"]
            d_wait_s += v["wait_seconds"]
            d_weight += v["weight_kg"]
            d_pkgs += v["package_count"]
            d_stops += len(v["stop_ids"])

            total_drive_s += drive_s
            total_search_s += v["search_seconds"]
            total_wait_s += v["wait_seconds"]
            total_walk_s += walk_s
            total_service_s += v["service_seconds"]
            total_disrupt_s += v["disruption_seconds"]
            total_drive_m += drive_m
            total_walk_m += walk_m
            max_end_rel = max(max_end_rel, int(round(v["end_time"] - base_epoch)))
            prev_pt = b

        if d_stops == 0:
            warnings.append("No deliveries allocated under current capacity, location, and strategy constraints.")

        earned_p = d_stops * earning_rate_paise
        driver_earnings[did] = earned_p
        driver_counts[did] = d_stops
        driver_work[did] = d_work_s

        driver_plans.append(
            {
                "driver_id": did,
                "driver_name": drv["name"],
                "vehicle_id": drv["vehicle_id"],
                "color": drv.get("color", "#2563EB"),
                "assigned_deliveries": d_stops,
                "assigned_packages": d_pkgs,
                "vehicle_weight_kg": round(d_weight, 2),
                "payload_kg": float(drv["payload_kg"]),
                "parking_visits": len(assembled_d_visits),
                "driving_meters": d_drive_m,
                "walking_meters": d_walk_m,
                "estimated_working_seconds": d_work_s,
                "predicted_wait_seconds": d_wait_s,
                "expected_earnings_paise": earned_p,
                "warnings": warnings,
                "visits": assembled_d_visits,
            }
        )

    served_ids = {sid for v in all_visits_out for sid in v["stop_ids"]}
    unassigned = []
    for d in deliveries:
        did = d["delivery_id"]
        if did not in served_ids:
            reason = gen_reasons.get(
                did,
                "Could not be scheduled within vehicle payload, parking lane capacity, or deadline windows.",
            )
            unassigned.append({"delivery_id": did, "reason": reason})

    elapsed_work = total_drive_s + total_search_s + total_wait_s + total_walk_s + total_service_s
    total_op = elapsed_work + total_disrupt_s
    e_ref = int(efficiency_ref_override or sol.get("efficiency_ref_cost") or total_op)
    pct_diff = round(100.0 * (total_op - e_ref) / e_ref, 2) if e_ref > 0 else 0.0

    fairness = compute_fairness_metrics(driver_earnings, driver_counts, driver_work)
    if fairness["earnings_gap_paise"] > 0 and strategy in ("BALANCED", "FAIRNESS"):
        fairness["reason_for_gap"] = (
            "Full earnings equality was constrained by vehicle payload, walking-circuit limits, "
            "parking bay capacity, or the strategy operational cost budget."
        )

    warnings_out = (
        [f"{len(unassigned)} delivery stop(s) could not be assigned."] if unassigned else []
    )
    if efficiency_ref_override and strategy != "EFFICIENCY":
        cap_limit = (int(efficiency_ref_override) * STRATEGY_BUDGET_PCT[strategy]) // 100
        if total_op > cap_limit:
            warnings_out.append(
                f"Post-validation operational time ({total_op}s) exceeded {STRATEGY_BUDGET_PCT[strategy]}% efficiency budget ({cap_limit}s)."
            )

    solver_status = sol["solver_status"]
    if not all_visits_out and deliveries and solver_status in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE):
        solver_status = SOLVER_STATUS_NO_ROUTE

    return {
        "strategy": strategy,
        "solver_status": solver_status,
        "solver_ms": (telemetry or {}).get("solver_ms", sol["solver_ms"]),
        "all_routes_validated": validated_all and bool(all_visits_out or not deliveries),
        "telemetry": telemetry
        or {
            "candidate_gen_ms": 0.0,
            "solver_ms": sol["solver_ms"],
            "provider_ms": 0.0,
            "total_ms": sol["solver_ms"],
            "refinement_rounds": 1,
            "routing_requests": 0,
            "matrix_elements": 0,
            "final_solver_status": solver_status,
        },
        "earning_rate_paise": earning_rate_paise,
        "served_count": len(served_ids),
        "unassigned_count": len(unassigned),
        "unassigned_deliveries": unassigned,
        "driver_plans": driver_plans,
        "visits": all_visits_out,
        "metrics": {
            "total_operational_time_seconds": total_op,
            "elapsed_work_time_seconds": elapsed_work,
            "expected_disruption_penalty_seconds": total_disrupt_s,
            "fleet_completion_time_seconds": max_end_rel,
            "total_driving_seconds": total_drive_s,
            "total_parking_search_seconds": total_search_s,
            "total_parking_wait_seconds": total_wait_s,
            "total_walking_seconds": total_walk_s,
            "total_service_seconds": total_service_s,
            "total_driving_meters": total_drive_m,
            "total_walking_meters": total_walk_m,
            "efficiency_reference_cost_seconds": e_ref,
            "cost_vs_efficiency_pct": pct_diff,
        },
        "fairness": fairness,
        "warnings": warnings_out,
        "volatile_polylines": volatile_polylines,
    }


def compare_strategies(
    depot: dict[str, Any],
    drivers: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    bays: list[dict[str, Any]],
    provider: Any,
    earning_rate_paise: int = 4000,
    now: float | None = None,
    existing_reservations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run Efficiency, Balanced, and Fairness on identical inputs for side-by-side comparison."""
    fixed_now = time.time() if now is None else float(now)
    shared_cache = _RequestRoutingCache(provider)
    eff = optimize_fleet(
        depot=depot,
        drivers=drivers,
        deliveries=deliveries,
        bays=bays,
        provider=provider,
        strategy="EFFICIENCY",
        earning_rate_paise=earning_rate_paise,
        now=fixed_now,
        existing_reservations=existing_reservations,
        time_budget_seconds=5.5,
        _route_cache=shared_cache,
    )
    hint = eff.pop("_stage2_snapshot", None)
    e_ref = eff["metrics"]["total_operational_time_seconds"] or None
    results = {"EFFICIENCY": eff}
    for strat in ("BALANCED", "FAIRNESS"):
        res = optimize_fleet(
            depot=depot,
            drivers=drivers,
            deliveries=deliveries,
            bays=bays,
            provider=provider,
            strategy=strat,
            earning_rate_paise=earning_rate_paise,
            now=fixed_now,
            existing_reservations=existing_reservations,
            time_budget_seconds=5.0,
            efficiency_ref_override=e_ref,
            _stage2_hint=hint,
            _route_cache=shared_cache,
        )
        res.pop("_stage2_snapshot", None)
        # The validated baseline is also feasible under either relaxed budget.
        # Keep coverage and fairness at least as good as the baseline on timeout.
        if (eff["all_routes_validated"] and eff["solver_status"] in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE)
                and e_ref and (
                    res["solver_status"] not in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE)
                    or not res["all_routes_validated"]
                    or res["served_count"] < eff["served_count"]
                    or res["metrics"]["total_operational_time_seconds"] > e_ref * STRATEGY_BUDGET_PCT[strat] // 100
                    or res["fairness"]["earnings_gap_paise"] > eff["fairness"]["earnings_gap_paise"]
                )):
            res = dict(eff, strategy=strat, solver_status=SOLVER_STATUS_FEASIBLE,
                       solver_ms=res["solver_ms"],
                       telemetry=dict(res["telemetry"], final_solver_status=SOLVER_STATUS_FEASIBLE),
                       metrics=dict(eff["metrics"], efficiency_reference_cost_seconds=e_ref, cost_vs_efficiency_pct=0.0),
                       warnings=[*eff["warnings"], f"{strat.title()} used the validated Efficiency plan. No qualifying alternative was found within the solve limit."])
        results[strat] = res
    return {
        "strategies": results,
        "recommended": "BALANCED",
        "compared_at": fixed_now,
    }
