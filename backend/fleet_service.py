"""Multi-driver fleet coordination service, shared parking calendar, and earnings ledger."""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import datetime
from threading import Lock, RLock
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from . import live_dispatch as legacy_live
from .fleet_db import (
    DEFAULT_EARNING_RATE_PAISE,
    IST,
    ActivityEvent,
    DemoArchive,
    DeliveryOrder,
    DriverRequestLog,
    DriverSession,
    DriverShift,
    EarningsEntry,
    FleetDispatch,
    FleetDriver,
    FleetSettings,
    FleetVehicle,
    OptimizationSummary,
    PairingInvitation,
    ParkingBay,
    ParkingObservation,
    ParkingReservation,
    ParkingVisit,
    init_fleet_db,
    ist_date_str,
    make_session_factory,
)
from .fleet_demo import (
    DEMO_BAYS,
    DEMO_CSV_TEMPLATE,
    DEMO_DELIVERIES,
    DEMO_DEPOT,
    DEMO_DRIVERS,
    DEMO_EARNING_RATE_PAISE,
)
from .fleet_optimizer import (
    SOLVER_STATUS_FEASIBLE,
    STRATEGY_BUDGET_PCT,
    SOLVER_STATUS_INFEASIBLE,
    SOLVER_STATUS_NO_ROUTE,
    SOLVER_STATUS_OPTIMAL,
    SOLVER_STATUS_PROVIDER_UNAVAILABLE,
    SOLVER_STATUS_TIMEOUT,
    SOLVER_STATUS_VALIDATION_EXHAUSTED,
    compare_strategies,
    compute_fairness_metrics,
    haversine_m,
    optimize_fleet,
)
from .fleet_schemas import (
    BayUpsert,
    ParkingCsvRequest,
    parse_parking_csv,
    CsvImportRequest,
    DeliveryCreate,
    DeliveryPatch,
    DemoLoadRequest,
    DriverCreate,
    DriverPatch,
    FleetSettingsUpdate,
    HandoffRequest,
    IssueResolveRequest,
    OptimizeConfirmRequest,
    OptimizePreviewRequest,
    ReplanRequest,
    parse_and_validate_csv,
)
from .operations import FAILURE, PARKING, bearer, check, digest

COOKIE = legacy_live.COOKIE
MAX_ACTIVE_DRIVERS = 5
MAX_DISPATCH_STOPS = 20
PREVIEW_TTL = 120


def _bay_condition(b: ParkingBay, now: float) -> str:
    if b.status in ("AVAILABLE_REPORTED", "OCCUPIED_REPORTED") and now >= b.observed_at + 60 * b.ttl_minutes:
        return "STALE"
    return b.status


def _bay_is_open_at(b: ParkingBay, now: float) -> bool:
    if (b.opens, b.closes) == (0, 24):
        return True
    hr = datetime.fromtimestamp(now, IST).hour
    return b.opens <= hr < b.closes


def _bay_dict(b: ParkingBay, now: float) -> dict[str, Any]:
    return {
        "id": b.id,
        "name": b.name,
        "latitude": b.latitude,
        "longitude": b.longitude,
        "capacity": b.capacity,
        "access": b.access,
        "permitted": b.permitted,
        "restricted_vehicle": b.restricted_vehicle,
        "opens": b.opens,
        "closes": b.closes,
        "max_minutes": b.max_minutes,
        "search_seconds": b.search_seconds,
        "failure_seconds": b.failure_seconds,
        "status": b.status,
        "condition": _bay_condition(b, now),
        "ttl_minutes": b.ttl_minutes,
        "observed_at": b.observed_at,
        "reporter": b.reporter,
        "busy_lanes": b.busy_lanes,
        "busy_until": b.busy_until,
        "is_fictional_demo": b.is_fictional_demo,
    }


def _extract_driver_token(request: Request) -> str:
    token = bearer(request)
    if not token and request.headers.get("x-parkroute-session") == "cookie":
        token = request.cookies.get(COOKIE, "")
    return token


class FleetService:
    """Thread-safe coordinator for ParkRoute 2.0 multi-driver operations."""

    def __init__(self, engine=None):
        self.engine = engine
        init_fleet_db(engine)
        self.SessionFactory = make_session_factory(engine)
        self.lock = RLock()
        # Volatile geography & route polylines (never persisted to SQLite).
        self.volatile_locations: dict[tuple[str, str], dict[str, Any]] = {}
        self.volatile_polylines: dict[tuple[str, str, str], dict[str, str]] = {}
        self.handoff_proposals: dict[str, dict[str, Any]] = {}
        self.pending_previews: dict[str, dict[str, Any]] = {}
        self.last_replan_time: dict[tuple[str, str], float] = {}
        self.numeric_pair_failures: dict[str, int] = {}
        self.active_opt_count = 0
        self.opt_cooldown_cache: dict[tuple[Any, ...], tuple[float, str]] = {}
        self.replan_publish_lock = Lock()
        self._startup_recovery()

    def _provider(self):
        return legacy_live.provider

    def _startup_recovery(self) -> None:
        """On restart, preserve completed decisions/earnings and flag unparked active shifts for location refresh."""
        now = time.time()
        with self.SessionFactory() as session:
            with session.begin():
                dispatch = self._get_or_create_current_dispatch(session)
                if dispatch.status in ("CONFIRMED", "ACTIVE"):
                    shifts = session.scalars(
                        select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                    ).all()
                    changed = False
                    for sh in shifts:
                        if sh.phase in ("ROUTE_ASSIGNED", "DRIVING", "ARRIVED") and not sh.parked_bay_id:
                            sh.phase = "BLOCKED"
                            sh.error_message = "Server restarted. Refresh GPS/manual position and replan."
                            sh.route_version += 1
                            sh.updated_at = now
                            changed = True
                            # Release unparked future reservations so stale plans don't block bays
                            res_list = session.scalars(
                                select(ParkingReservation).where(
                                    ParkingReservation.dispatch_id == dispatch.id,
                                    ParkingReservation.driver_id == sh.driver_id,
                                    ParkingReservation.status.in_(["Reserved", "Approaching"]),
                                )
                            ).all()
                            for r in res_list:
                                r.status = "Released"
                                r.revision += 1
                                r.updated_at = now
                    if changed:
                        dispatch.state_version += 1

    def _get_or_create_current_dispatch(self, session) -> FleetDispatch:
        dispatch = session.scalars(
            select(FleetDispatch)
            .where(FleetDispatch.status.in_(["ACTIVE", "CONFIRMED", "DRAFT"]))
            .order_by(FleetDispatch.created_at.desc())
        ).first()
        if dispatch is not None:
            return dispatch
        settings = session.get(FleetSettings, 1)
        if settings is None:
            settings = FleetSettings(id=1, updated_at=time.time())
            session.add(settings)
            session.flush()
        dispatch = FleetDispatch(
            id=f"disp-{uuid4().hex[:12]}",
            name="Fleet Dispatch",
            status="DRAFT",
            strategy=settings.default_strategy,
            depot_name=settings.depot_name,
            depot_lat=settings.depot_lat,
            depot_lng=settings.depot_lng,
            earning_rate_paise=settings.earning_rate_paise,
            state_version=1,
            ops_revision=1,
            route_version=1,
            created_at=time.time(),
        )
        session.add(dispatch)
        session.flush()
        return dispatch

    def _bump_state(self, session, dispatch: FleetDispatch, ops: bool = True) -> None:
        dispatch.state_version += 1
        if ops:
            dispatch.ops_revision += 1

    def _assert_lane_capacity_commit(
        self,
        session,
        dispatch_id: str,
        new_reservations: list[ParkingReservation],
        ignored_res_ids: set[str],
        bay_map: dict[str, ParkingBay],
        now: float,
    ) -> None:
        """Validate every reservation against bay capacity, external busy_lanes, and existing active reservations."""
        existing = session.scalars(
            select(ParkingReservation).where(
                ParkingReservation.dispatch_id == dispatch_id,
                ParkingReservation.status.in_(["Occupied", "Reserved", "Approaching"]),
            )
        ).all()
        surviving = [
            r
            for r in existing
            if r.id not in ignored_res_ids
            and (r.status == "Occupied" or r.reserved_end > now)
        ]
        all_checked: list[ParkingReservation] = list(surviving)
        for pr in new_reservations:
            if pr.reserved_end <= now or pr.reserved_end <= pr.reserved_start:
                raise HTTPException(409, "Parking reservation expired. Recalculate routes before confirming.")
            b = bay_map.get(pr.bay_id)
            if b is None or not b.permitted or _bay_condition(b, now) != "AVAILABLE_REPORTED":
                raise HTTPException(
                    409,
                    f"Parking bay {pr.bay_id} is closed, restricted, or stale.",
                )
            if pr.lane_index < 0 or pr.lane_index >= b.capacity:
                raise HTTPException(
                    409,
                    f"Parking bay {pr.bay_id} lane {pr.lane_index + 1} does not exist.",
                )
            # Check if external occupancy overlaps reservation window [reserved_start, reserved_end)
            if b.busy_lanes > 0 and b.busy_until > pr.reserved_start and pr.lane_index < b.busy_lanes:
                raise HTTPException(
                    409,
                    f"Parking bay {pr.bay_id} lane {pr.lane_index + 1} is externally occupied.",
                )
            for er in all_checked:
                if er.bay_id != pr.bay_id or er.lane_index != pr.lane_index:
                    continue
                er_end = max(er.reserved_end, now + 900) if er.status == "Occupied" and er.reserved_end <= now else er.reserved_end
                if not (pr.reserved_end <= er.reserved_start or er_end <= pr.reserved_start):
                    raise HTTPException(
                        409,
                        f"Parking bay {pr.bay_id} lane {pr.lane_index + 1} reservation conflict detected.",
                    )
            all_checked.append(pr)

    def _log_event(
        self,
        session,
        dispatch_id: str | None,
        message: str,
        kind: str = "activity",
        driver_id: str | None = None,
        vehicle_id: str | None = None,
        delivery_id: str | None = None,
        bay_id: str | None = None,
        note: str = "",
    ) -> ActivityEvent:
        ev = ActivityEvent(
            id=uuid4().hex,
            dispatch_id=dispatch_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            delivery_id=delivery_id,
            bay_id=bay_id,
            kind=kind,
            message=message[:255],
            note=note[:255],
            resolved=False,
            created_at=time.time(),
        )
        session.add(ev)
        return ev

    # ------------------------------------------------------------------
    # Admin state snapshot
    # ------------------------------------------------------------------
    def get_admin_snapshot(self, since: int = -1) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                dispatch = self._get_or_create_current_dispatch(session)
                if since == dispatch.state_version:
                    return {"state_version": since}
                settings = session.get(FleetSettings, 1)
                drivers = session.scalars(select(FleetDriver).where(FleetDriver.operational_status != "ARCHIVED").order_by(FleetDriver.id)).all()
                vehicles = {
                    v.id: v for v in session.scalars(select(FleetVehicle)).all()
                }
                shifts = {
                    sh.driver_id: sh
                    for sh in session.scalars(
                        select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                    ).all()
                }
                orders = session.scalars(
                    select(DeliveryOrder)
                    .where(DeliveryOrder.dispatch_id == dispatch.id)
                    .order_by(DeliveryOrder.created_at, DeliveryOrder.delivery_id)
                ).all()
                bays = session.scalars(select(ParkingBay).order_by(ParkingBay.id)).all()
                visits = session.scalars(
                    select(ParkingVisit)
                    .where(ParkingVisit.dispatch_id == dispatch.id)
                    .order_by(ParkingVisit.driver_id, ParkingVisit.visit_order)
                ).all()
                reservations = session.scalars(
                    select(ParkingReservation)
                    .where(ParkingReservation.dispatch_id == dispatch.id)
                    .order_by(ParkingReservation.reserved_start)
                ).all()
                sessions_active = session.scalars(
                    select(DriverSession).where(
                        DriverSession.dispatch_id == dispatch.id,
                        DriverSession.revoked_at.is_(None),
                        DriverSession.expires_at > now,
                    )
                ).all()
                invitations_active = session.scalars(
                    select(PairingInvitation).where(
                        PairingInvitation.dispatch_id == dispatch.id,
                        PairingInvitation.consumed_at.is_(None),
                        PairingInvitation.revoked_at.is_(None),
                        PairingInvitation.expires_at > now,
                    )
                ).all()
                earnings = session.scalars(
                    select(EarningsEntry)
                    .where(EarningsEntry.dispatch_id == dispatch.id)
                    .order_by(EarningsEntry.created_at.desc())
                ).all()
                today_ist = ist_date_str(now)
                daily_earnings = session.scalars(
                    select(EarningsEntry).where(
                        EarningsEntry.ist_date == today_ist,
                        EarningsEntry.created_at >= select(func.coalesce(func.max(DemoArchive.reset_at), 0)).scalar_subquery(),
                    )
                ).all()
                events = session.scalars(
                    select(ActivityEvent)
                    .where(ActivityEvent.dispatch_id == dispatch.id)
                    .order_by(ActivityEvent.created_at.desc())
                    .limit(80)
                ).all()
                opt_summary = None
                if dispatch.optimization_summary_json:
                    opt_summary = json.loads(dispatch.optimization_summary_json)

                session_by_driver = {s.driver_id: s for s in sessions_active}
                inv_by_driver = {i.driver_id: i for i in invitations_active}

                rate = dispatch.earning_rate_paise
                earnings_by_driver: dict[str, int] = {}
                for e in earnings:
                    earnings_by_driver[e.driver_id] = earnings_by_driver.get(e.driver_id, 0) + e.amount_paise

                daily_by_driver: dict[str, int] = {}
                for e in daily_earnings:
                    daily_by_driver[e.driver_id] = daily_by_driver.get(e.driver_id, 0) + e.amount_paise

                driver_views = []
                for drv in drivers:
                    veh = vehicles.get(drv.vehicle_id)
                    sh = shifts.get(drv.id)
                    sess = session_by_driver.get(drv.id)
                    inv = inv_by_driver.get(drv.id)
                    loc = self.volatile_locations.get((dispatch.id, drv.id))
                    drv_orders = [o for o in orders if o.assigned_driver_id == drv.id]
                    orig_orders = [o for o in orders if o.original_driver_id == drv.id]
                    completed_cnt = sum(1 for o in orders if o.assigned_driver_id == drv.id and o.status == "COMPLETED")
                    failed_cnt = sum(1 for o in orders if o.assigned_driver_id == drv.id and o.status == "FAILED")
                    pending_cnt = sum(
                        1
                        for o in drv_orders
                        if o.status in ("ASSIGNED", "IN_PROGRESS", "PENDING")
                    )
                    earned_p = earnings_by_driver.get(drv.id, 0)
                    rem_p = pending_cnt * rate
                    orig_cnt = sh.original_assigned_count if sh and sh.original_assigned_count else len(orig_orders)
                    orig_proj_p = orig_cnt * rate

                    gps_state = "OFF"
                    if loc:
                        gps_state = "STALE" if now - loc["timestamp"] > 90 else loc.get("source", "GPS")

                    driver_views.append(
                        {
                            "id": drv.id,
                            "name": drv.name,
                            "vehicle_id": drv.vehicle_id,
                            "vehicle_type": veh.vehicle_type if veh else "Van",
                            "payload_kg": veh.payload_kg if veh else 250.0,
                            "carry_kg": drv.carry_kg,
                            "max_packages": drv.max_packages,
                            "max_walk_m": drv.max_walk_m,
                            "available": drv.available,
                            "color": drv.color,
                            "operational_status": drv.operational_status,
                            "phase": sh.phase if sh else "OFF_SHIFT",
                            "route_version": sh.route_version if sh else 1,
                            "revision": sh.revision if sh else 0,
                            "started_at": sh.started_at if sh else None,
                            "ended_at": sh.ended_at if sh else None,
                            "parked_bay_id": sh.parked_bay_id if sh else None,
                            "previous_bay_id": sh.previous_bay_id if sh else None,
                            "current_visit_id": sh.current_visit_id if sh else None,
                            "error_message": sh.error_message if sh else "",
                            "dropped_out": sh.dropped_out if sh else False,
                            "handoff_confirmed": sh.handoff_confirmed if sh else False,
                            "connected": sess is not None,
                            "last_contact_at": sess.last_contact_at if sess else None,
                            "invitation": {
                                "id": inv.id,
                                "expires_at": inv.expires_at,
                            }
                            if inv
                            else None,
                            "gps_status": gps_state,
                            "location": loc,
                            "assigned_count": len(drv_orders),
                            "completed_count": completed_cnt,
                            "failed_count": failed_cnt,
                            "pending_count": pending_cnt,
                            "earned_paise": earned_p,
                            "daily_earned_paise": daily_by_driver.get(drv.id, 0),
                            "remaining_paise": rem_p,
                            "max_achievable_paise": earned_p + rem_p,
                            "original_projected_paise": orig_proj_p,
                        }
                    )

                earning_by_order = {e.delivery_id: e.amount_paise for e in earnings}
                order_views = [
                    {
                        "delivery_id": o.delivery_id,
                        "label": o.label or o.delivery_id,
                        "latitude": o.latitude,
                        "longitude": o.longitude,
                        "package_count": o.package_count,
                        "weight_kg": o.weight_kg,
                        "service_seconds": o.service_seconds,
                        "instructions": o.instructions,
                        "priority": o.priority,
                        "deadline_epoch": o.deadline_epoch,
                        "status": o.status,
                        "custody_state": o.custody_state,
                        "assigned_driver_id": o.assigned_driver_id,
                        "original_driver_id": o.original_driver_id,
                        "assigned_bay_id": o.assigned_bay_id,
                        "visit_id": o.visit_id,
                        "sequence_index": o.sequence_index,
                        "estimated_arrival": o.estimated_arrival,
                        "completed_at": o.completed_at,
                        "failure_reason": o.failure_reason,
                        "unassigned_reason": o.unassigned_reason,
                        "earnings_paise": earning_by_order.get(o.delivery_id, 0),
                    }
                    for o in orders
                ]

                visit_views = []
                for v in visits:
                    polys = self.volatile_polylines.get((dispatch.id, v.driver_id, v.id), {})
                    visit_views.append(
                        {
                            "id": v.id,
                            "driver_id": v.driver_id,
                            "vehicle_id": v.vehicle_id,
                            "bay_id": v.bay_id,
                            "bay_name": v.bay_name,
                            "visit_order": v.visit_order,
                            "lane_index": v.lane_index,
                            "stop_ids": json.loads(v.stop_ids_json),
                            "arrival_time": v.arrival_time,
                            "start_time": v.start_time,
                            "end_time": v.end_time,
                            "drive_seconds": v.drive_seconds,
                            "drive_meters": v.drive_meters,
                            "search_seconds": v.search_seconds,
                            "wait_seconds": v.wait_seconds,
                            "walk_seconds": v.walk_seconds,
                            "walk_meters": v.walk_meters,
                            "service_seconds": v.service_seconds,
                            "disruption_seconds": v.disruption_seconds,
                            "total_cost_seconds": v.total_cost_seconds,
                            "status": v.status,
                            "reason": v.reason,
                            "legs": json.loads(v.legs_json),
                            "road_polyline": polys.get("road_polyline", ""),
                            "foot_polyline": polys.get("foot_polyline", ""),
                        }
                    )

                res_views = [
                    {
                        "id": r.id,
                        "driver_id": r.driver_id,
                        "vehicle_id": r.vehicle_id,
                        "bay_id": r.bay_id,
                        "visit_id": r.visit_id,
                        "lane_index": r.lane_index,
                        "estimated_arrival": r.estimated_arrival,
                        "reserved_start": r.reserved_start,
                        "reserved_end": r.reserved_end,
                        "status": r.status,
                        "revision": r.revision,
                        "actual_arrival": r.actual_arrival,
                        "actual_departure": r.actual_departure,
                        "overrun_flagged": r.overrun_flagged,
                    }
                    for r in reservations
                ]

                bay_views = []
                for b in bays:
                    bd = _bay_dict(b, now)
                    active_res = [
                        r
                        for r in res_views
                        if r["bay_id"] == b.id
                        and r["status"] in ("Reserved", "Approaching", "Occupied")
                    ]
                    bd["active_reservations_count"] = len(active_res)
                    bd["occupied_count"] = sum(1 for r in active_res if r["status"] == "Occupied")
                    bd["overrun_count"] = sum(1 for r in active_res if r["overrun_flagged"])
                    bay_views.append(bd)

                total_earned = sum(e.amount_paise for e in earnings)
                total_remaining = sum(d["remaining_paise"] for d in driver_views)
                total_projected = sum(d["original_projected_paise"] for d in driver_views)
                participating = [d for d in driver_views if d["available"] or d["assigned_count"] > 0 or d["earned_paise"] > 0]
                earned_vals = [d["earned_paise"] for d in participating] or [0]

                fairness_actual = compute_fairness_metrics(
                    {d["id"]: d["earned_paise"] for d in participating},
                    {d["id"]: d["completed_count"] for d in participating},
                    {
                        d["id"]: sum(
                            v["drive_seconds"] + v["wait_seconds"] + v["search_seconds"] + v["walk_seconds"] + v["service_seconds"]
                            for v in visit_views
                            if v["driver_id"] == d["id"]
                        )
                        for d in participating
                    },
                )

                earnings_summary = {
                    "label": "Demonstration Earnings (Non-payroll)",
                    "rate_paise": rate,
                    "settings_rate_paise": settings.earning_rate_paise if settings else DEFAULT_EARNING_RATE_PAISE,
                    "ist_date": today_ist,
                    "total_earned_paise": total_earned,
                    "daily_earned_paise": sum(e.amount_paise for e in daily_earnings),
                    "total_remaining_paise": total_remaining,
                    "total_max_achievable_paise": total_earned + total_remaining,
                    "total_original_projected_paise": total_projected,
                    "avg_earned_paise": round(sum(earned_vals) / len(earned_vals)),
                    "highest_earned_paise": max(earned_vals),
                    "lowest_earned_paise": min(earned_vals),
                    "earnings_gap_paise": max(earned_vals) - min(earned_vals),
                    "completed_count": sum(1 for o in orders if o.status == "COMPLETED"),
                    "failed_count": sum(1 for o in orders if o.status == "FAILED"),
                    "pending_count": sum(1 for o in orders if o.status in ("PENDING", "ASSIGNED", "IN_PROGRESS")),
                    "by_driver": [
                        {
                            "driver_id": d["id"],
                            "driver_name": d["name"],
                            "vehicle_id": d["vehicle_id"],
                            "color": d["color"],
                            "assigned": d["assigned_count"],
                            "completed": d["completed_count"],
                            "failed": d["failed_count"],
                            "pending": d["pending_count"],
                            "earned_paise": d["earned_paise"],
                            "remaining_paise": d["remaining_paise"],
                            "max_achievable_paise": d["max_achievable_paise"],
                            "original_projected_paise": d["original_projected_paise"],
                        }
                        for d in driver_views
                    ],
                    "entries": [
                        {
                            "id": e.id,
                            "delivery_id": e.delivery_id,
                            "driver_id": e.driver_id,
                            "vehicle_id": e.vehicle_id,
                            "amount_paise": e.amount_paise,
                            "rate_paise": e.rate_paise,
                            "ist_date": e.ist_date,
                            "created_at": e.created_at,
                        }
                        for e in earnings
                    ],
                    "fairness_actual": fairness_actual,
                }

                event_views = [
                    {
                        "id": ev.id,
                        "driver_id": ev.driver_id,
                        "vehicle_id": ev.vehicle_id,
                        "delivery_id": ev.delivery_id,
                        "bay_id": ev.bay_id,
                        "kind": ev.kind,
                        "message": ev.message,
                        "note": ev.note,
                        "resolved": ev.resolved,
                        "created_at": ev.created_at,
                    }
                    for ev in events
                ]

                open_issues = [
                    e
                    for e in event_views
                    if not e["resolved"] and e["kind"] in ("parking", "issue", "help", "failure", "overrun", "dropout")
                ]

                provider = self._provider()
                return {
                    "state_version": dispatch.state_version,
                    "route_version": dispatch.route_version,
                    "updated_at": now,
                    "configured": bool(getattr(provider, "key", "")),
                    "public_demo": os.getenv("PARKROUTE_PUBLIC_DEMO", "").strip().lower() == "true",
                    "mobile": {
                        "enabled": os.getenv("PARKROUTE_MOBILE") == "1",
                        "origin": legacy_live.mobile_origin(),
                    },
                    "settings": {
                        "earning_rate_paise": settings.earning_rate_paise if settings else DEFAULT_EARNING_RATE_PAISE,
                        "depot_name": settings.depot_name if settings else DEMO_DEPOT["name"],
                        "depot_lat": settings.depot_lat if settings else DEMO_DEPOT["latitude"],
                        "depot_lng": settings.depot_lng if settings else DEMO_DEPOT["longitude"],
                        "default_strategy": settings.default_strategy if settings else "BALANCED",
                        "max_stops_per_dispatch": settings.max_stops_per_dispatch if settings else MAX_DISPATCH_STOPS,
                    },
                    "dispatch": {
                        "id": dispatch.id,
                        "name": dispatch.name,
                        "status": dispatch.status,
                        "strategy": dispatch.strategy,
                        "depot_name": dispatch.depot_name,
                        "depot_lat": dispatch.depot_lat,
                        "depot_lng": dispatch.depot_lng,
                        "earning_rate_paise": dispatch.earning_rate_paise,
                        "created_at": dispatch.created_at,
                        "confirmed_at": dispatch.confirmed_at,
                        "completed_at": dispatch.completed_at,
                    },
                    "kpis": {
                        "registered_drivers": len(driver_views),
                        "available_drivers": sum(1 for d in driver_views if d["available"]),
                        "connected_drivers": sum(1 for d in driver_views if d["connected"]),
                        "drivers_on_shift": sum(
                            1
                            for d in driver_views
                            if d["phase"] not in ("OFF_SHIFT", "FINISHED", "UNAVAILABLE")
                        ),
                        "active_deliveries": sum(
                            1 for o in order_views if o["status"] in ("ASSIGNED", "IN_PROGRESS")
                        ),
                        "completed_deliveries": earnings_summary["completed_count"],
                        "failed_deliveries": earnings_summary["failed_count"],
                        "pending_deliveries": sum(
                            1 for o in order_views if o["status"] in ("PENDING", "UNASSIGNED", "HANDOFF_PENDING")
                        ),
                        "active_reservations": sum(
                            1 for r in res_views if r["status"] in ("Reserved", "Approaching", "Occupied")
                        ),
                        "occupied_bays": len(
                            {r["bay_id"] for r in res_views if r["status"] == "Occupied"}
                        ),
                        "total_earned_paise": total_earned,
                        "projected_remaining_paise": total_remaining,
                        "open_issues": len(open_issues),
                    },
                    "drivers": driver_views,
                    "deliveries": order_views,
                    "bays": bay_views,
                    "visits": visit_views,
                    "reservations": res_views,
                    "earnings": earnings_summary,
                    "optimization_summary": opt_summary,
                    "events": event_views,
                    "open_issues": open_issues,
                    "setup_checklist": {
                        "depot_configured": True,
                        "drivers_ready": any(d["available"] for d in driver_views),
                        "bays_ready": any(b["condition"] == "AVAILABLE_REPORTED" and b["permitted"] for b in bay_views),
                        "deliveries_ready": len(order_views) > 0,
                        "optimized": opt_summary is not None,
                        "confirmed": dispatch.status in ("CONFIRMED", "ACTIVE", "COMPLETED"),
                        "paired": any(d["connected"] for d in driver_views),
                    },
                }

    # ------------------------------------------------------------------
    # Settings & Depot
    # ------------------------------------------------------------------
    def update_settings(self, body: FleetSettingsUpdate) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    settings = session.get(FleetSettings, 1)
                    if settings is None:
                        settings = FleetSettings(id=1)
                        session.add(settings)
                    depot_changed = (
                        abs(settings.depot_lat - body.depot_lat) > 1e-6
                        or abs(settings.depot_lng - body.depot_lng) > 1e-6
                        or settings.depot_name != body.depot_name
                    )
                    settings.earning_rate_paise = body.earning_rate_paise
                    settings.depot_name = body.depot_name
                    settings.depot_lat = body.depot_lat
                    settings.depot_lng = body.depot_lng
                    settings.default_strategy = body.default_strategy
                    settings.revision += 1
                    settings.updated_at = now

                    dispatch = self._get_or_create_current_dispatch(session)
                    if dispatch.status == "DRAFT":
                        dispatch.depot_name = body.depot_name
                        dispatch.depot_lat = body.depot_lat
                        dispatch.depot_lng = body.depot_lng
                        dispatch.strategy = body.default_strategy
                        dispatch.earning_rate_paise = body.earning_rate_paise
                    elif depot_changed and dispatch.status in ("CONFIRMED", "ACTIVE"):
                        # Changing depot after confirmation invalidates unstarted plans.
                        dispatch.depot_name = body.depot_name
                        dispatch.depot_lat = body.depot_lat
                        dispatch.depot_lng = body.depot_lng
                        shifts = session.scalars(
                            select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                        ).all()
                        for sh in shifts:
                            if sh.phase in ("OFF_SHIFT", "SHIFT_STARTED", "ROUTE_ASSIGNED"):
                                sh.phase = "BLOCKED"
                                sh.error_message = "Depot location changed. Re-optimize and confirm fleet plan."
                                sh.route_version += 1
                                sh.updated_at = now
                                res_list = session.scalars(
                                    select(ParkingReservation).where(
                                        ParkingReservation.dispatch_id == dispatch.id,
                                        ParkingReservation.driver_id == sh.driver_id,
                                        ParkingReservation.status.in_(["Reserved", "Approaching"]),
                                    )
                                ).all()
                                for r in res_list:
                                    r.status = "Released"
                                    r.revision += 1
                                    r.updated_at = now
                        self._log_event(
                            session,
                            dispatch.id,
                            f"Depot updated to {body.depot_name}; unstarted plans require re-optimization",
                            kind="depot",
                        )
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Driver & Vehicle CRUD + Dropout / Handoff
    # ------------------------------------------------------------------
    def create_driver(self, body: DriverCreate) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    previous = session.get(FleetDriver, body.id)
                    if previous is not None and previous.operational_status != "ARCHIVED":
                        raise HTTPException(409, f"Driver ID '{body.id}' already exists.")
                    if session.get(FleetVehicle, body.vehicle_id) is not None:
                        raise HTTPException(409, f"Vehicle ID '{body.vehicle_id}' is already registered.")
                    total_drivers = session.query(FleetDriver).filter(FleetDriver.operational_status != "ARCHIVED").count()
                    if total_drivers >= MAX_ACTIVE_DRIVERS:
                        raise HTTPException(
                            422,
                            f"Live fleet capacity supports up to {MAX_ACTIVE_DRIVERS} simultaneous drivers.",
                        )
                    session.add(
                        FleetVehicle(
                            id=body.vehicle_id,
                            vehicle_type=body.vehicle_type,
                            payload_kg=body.payload_kg,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    session.flush()
                    placeholder = previous.vehicle_id if previous else None
                    session.merge(
                        FleetDriver(
                            id=body.id,
                            name=body.name,
                            vehicle_id=body.vehicle_id,
                            carry_kg=body.carry_kg,
                            max_packages=body.max_packages,
                            max_walk_m=body.max_walk_m,
                            available=body.available,
                            color=body.color,
                            operational_status="READY" if body.available else "UNAVAILABLE",
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    if placeholder:
                        session.flush()
                        session.execute(delete(FleetVehicle).where(FleetVehicle.id == placeholder))
                    dispatch = self._get_or_create_current_dispatch(session)
                    self._log_event(
                        session,
                        dispatch.id,
                        f"Registered driver {body.id} ({body.name}) with vehicle {body.vehicle_id}",
                        driver_id=body.id,
                        vehicle_id=body.vehicle_id,
                    )
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def patch_driver(self, driver_id: str, body: DriverPatch) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    drv = session.get(FleetDriver, driver_id)
                    if drv is None or drv.operational_status == "ARCHIVED":
                        raise HTTPException(404, f"Unknown driver '{driver_id}'.")
                    veh = session.get(FleetVehicle, drv.vehicle_id)
                    if body.name is not None:
                        drv.name = body.name
                    if body.carry_kg is not None:
                        drv.carry_kg = body.carry_kg
                    if body.max_packages is not None:
                        drv.max_packages = body.max_packages
                    if body.max_walk_m is not None:
                        drv.max_walk_m = body.max_walk_m
                    if body.color is not None:
                        drv.color = body.color
                    if veh is not None:
                        if body.vehicle_type is not None:
                            veh.vehicle_type = body.vehicle_type
                        if body.payload_kg is not None:
                            veh.payload_kg = body.payload_kg
                        veh.updated_at = now
                    drv.updated_at = now

                    dispatch = self._get_or_create_current_dispatch(session)
                    if body.available is not None and body.available != drv.available:
                        if body.available and session.scalar(select(DeliveryOrder.uid).where(
                            DeliveryOrder.dispatch_id == dispatch.id,
                            DeliveryOrder.assigned_driver_id == driver_id,
                            DeliveryOrder.custody_state.in_(["INTERRUPTED_CUSTODY", "AWAITING_HANDOFF"]),
                        )):
                            raise HTTPException(409, "Resolve outstanding parcel custody before reactivating this driver.")
                        drv.available = body.available
                        drv.operational_status = "READY" if body.available else "UNAVAILABLE"
                        if not body.available:
                            self._mark_driver_dropout(session, dispatch, drv, now)
                        else:
                            sh = session.scalars(
                                select(DriverShift).where(
                                    DriverShift.dispatch_id == dispatch.id,
                                    DriverShift.driver_id == drv.id,
                                )
                            ).first()
                            if sh and sh.dropped_out:
                                sh.dropped_out = False
                                sh.phase = "OFF_SHIFT" if not sh.started_at else "SHIFT_STARTED"
                                sh.error_message = ""
                                sh.updated_at = now
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def _mark_driver_dropout(
        self, session, dispatch: FleetDispatch, drv: FleetDriver, now: float
    ) -> None:
        """Flag only eligible unstarted deliveries for handoff; flag interrupted in-progress custody separately."""
        sh = session.scalars(
            select(DriverShift).where(
                DriverShift.dispatch_id == dispatch.id,
                DriverShift.driver_id == drv.id,
            )
        ).first()
        unstarted = session.scalars(
            select(DeliveryOrder).where(
                DeliveryOrder.dispatch_id == dispatch.id,
                DeliveryOrder.assigned_driver_id == drv.id,
                DeliveryOrder.status == "ASSIGNED",
            )
        ).all()
        for o in unstarted:
            o.status = "HANDOFF_PENDING"
            o.custody_state = "AWAITING_HANDOFF"
            o.updated_at = now

        interrupted = session.scalars(
            select(DeliveryOrder).where(
                DeliveryOrder.dispatch_id == dispatch.id,
                DeliveryOrder.assigned_driver_id == drv.id,
                DeliveryOrder.status == "IN_PROGRESS",
            )
        ).all()
        for o in interrupted:
            o.custody_state = "INTERRUPTED_CUSTODY"
            o.updated_at = now

        # Release unparked future reservations; preserve physically Occupied parking.
        res_list = session.scalars(
            select(ParkingReservation).where(
                ParkingReservation.dispatch_id == dispatch.id,
                ParkingReservation.driver_id == drv.id,
                ParkingReservation.status.in_(["Reserved", "Approaching"]),
            )
        ).all()
        for r in res_list:
            r.status = "Released"
            r.revision += 1
            r.updated_at = now
        if sh:
            sh.dropped_out = True
            sh.handoff_confirmed = False
            sh.phase = "UNAVAILABLE"
            msg_parts = []
            if unstarted:
                msg_parts.append(f"{len(unstarted)} unstarted stop(s) awaiting handoff")
            if interrupted:
                msg_parts.append(
                    f"{len(interrupted)} in-progress parcel(s) interrupted in custody — confirm physical recovery before reassignment"
                )
            sh.error_message = (
                "Driver marked unavailable: " + "; ".join(msg_parts)
                if msg_parts
                else "Driver marked unavailable."
            )
            sh.route_version += 1
            sh.updated_at = now
        # Revoke active sessions for dropped-out driver
        sess_list = session.scalars(
            select(DriverSession).where(
                DriverSession.dispatch_id == dispatch.id,
                DriverSession.driver_id == drv.id,
                DriverSession.revoked_at.is_(None),
            )
        ).all()
        for s_row in sess_list:
            s_row.revoked_at = now
        self.volatile_locations.pop((dispatch.id, drv.id), None)
        self._log_event(
            session,
            dispatch.id,
            (
                f"Driver {drv.id} marked unavailable · {len(unstarted)} stop(s) awaiting handoff"
                + (
                    f", {len(interrupted)} in-progress parcel(s) interrupted"
                    if interrupted
                    else ""
                )
            ),
            kind="custody_alert" if interrupted else "dropout",
            driver_id=drv.id,
            vehicle_id=drv.vehicle_id,
        )

    def propose_handoff(self, driver_id: str, body: HandoffRequest) -> dict[str, Any]:
        return self._plan_replacement(
            ReplanRequest(driver_ids=body.target_driver_ids, reason=f"Parcel transfer from {driver_id}"),
            source=driver_id, recover=body.recover_in_progress,
        )

    def confirm_handoff(self, driver_id: str, body: HandoffRequest) -> dict[str, Any]:
        if not body.proposal_id or not body.confirm_proposal:
            raise HTTPException(409, "Review the proposed recipients and confirm physical handoff first.")
        with self.lock:
            saved = self.handoff_proposals.get(body.proposal_id)
            if not saved or saved["source"] != driver_id or time.time() >= saved["expires_at"]:
                raise HTTPException(409, "Handoff proposal expired or missing. Review a new proposal.")
            if saved["recover"] != body.recover_in_progress:
                raise HTTPException(409, "Confirm physical recovery for the reviewed parcels.")
            if saved["remaining"] and not body.allow_partial:
                raise HTTPException(409, "Confirm the partial transfer or review a new proposal.")
        # Publish exactly the reviewed plan. No second solve or intermediate ownership change.
        snapshot = self._publish_replacement(**saved["publication"], handoff=saved)
        with self.lock:
            self.handoff_proposals.pop(body.proposal_id, None)
        return snapshot

    def _prepare_transfer(self, session, dispatch, shifts, handoff, now):
        if now >= handoff["expires_at"]:
            raise HTTPException(409, "Handoff expired. Review a new proposal.")
        source = handoff["source"]
        sh = shifts.get(source)
        if not sh or not sh.dropped_out:
            raise HTTPException(409, "Driver availability changed. Review a new proposal.")
        orders = session.scalars(select(DeliveryOrder).where(
            DeliveryOrder.dispatch_id == dispatch.id,
            DeliveryOrder.assigned_driver_id == source,
            DeliveryOrder.status.in_(["HANDOFF_PENDING", "IN_PROGRESS"]),
        )).all()
        current = {o.delivery_id: o.status for o in orders}
        if current != handoff["custody"]:
            raise HTTPException(409, "Parcel custody changed. Review a new proposal.")
        remaining = set(current) - handoff["transferred"]
        sh.handoff_confirmed = not remaining
        sh.error_message = f"{len(remaining)} stop(s) still require recovery or handoff." if remaining else ""
        sh.updated_at = now
        for visit in session.scalars(select(ParkingVisit).where(
            ParkingVisit.dispatch_id == dispatch.id, ParkingVisit.driver_id == source,
            ParkingVisit.status.in_(["PLANNED", "ACTIVE"]),
        )):
            stops = json.loads(visit.stop_ids_json)
            if remaining.isdisjoint(stops):
                visit.status = "CANCELLED"
                if sh.current_visit_id == visit.id and not sh.parked_bay_id:
                    sh.current_visit_id = None
            else:
                visit.stop_ids_json = json.dumps([sid for sid in stops if sid not in handoff["transferred"]])
        for row in handoff["recipients"]:
            self._log_event(session, dispatch.id,
                f"{source} handed {', '.join(row['stop_ids'])} to {row['driver_id']}",
                kind="handoff", driver_id=source)

    def delete_driver(self, driver_id: str) -> dict[str, Any]:
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    drv = session.get(FleetDriver, driver_id)
                    if drv is None or drv.operational_status == "ARCHIVED":
                        raise HTTPException(404, f"Unknown driver '{driver_id}'.")
                    dispatch = self._get_or_create_current_dispatch(session)
                    active_orders = session.scalars(
                        select(DeliveryOrder).where(
                            DeliveryOrder.dispatch_id == dispatch.id,
                            DeliveryOrder.assigned_driver_id == driver_id,
                            DeliveryOrder.status.in_(["ASSIGNED", "IN_PROGRESS", "HANDOFF_PENDING"]),
                        )
                    ).all()
                    if active_orders:
                        raise HTTPException(
                            409,
                            f"Cannot delete {driver_id} while {len(active_orders)} active/pending deliveries remain assigned. Mark unavailable and confirm handoff first.",
                        )
                    has_history = (
                        session.query(DriverShift).filter(DriverShift.driver_id == driver_id).count() > 0
                        or session.query(EarningsEntry).filter(EarningsEntry.driver_id == driver_id).count() > 0
                    )
                    if has_history:
                        raise HTTPException(
                            409,
                            f"Cannot delete {driver_id} because dispatch or earnings history exists. Mark unavailable instead.",
                        )
                    veh = session.get(FleetVehicle, drv.vehicle_id)
                    session.delete(drv)
                    if veh is not None:
                        session.delete(veh)
                    self._log_event(
                        session,
                        dispatch.id,
                        f"Removed driver {driver_id}",
                        driver_id=driver_id,
                    )
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Pairing & Session Management
    # ------------------------------------------------------------------
    def create_pairing_invitation(self, driver_id: str) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    drv = session.get(FleetDriver, driver_id)
                    if drv is None or drv.operational_status == "ARCHIVED":
                        raise HTTPException(404, f"Unknown driver '{driver_id}'.")
                    dispatch = self._get_or_create_current_dispatch(session)
                    if dispatch.status not in ("CONFIRMED", "ACTIVE"):
                        raise HTTPException(
                            409,
                            "Confirm fleet allocation before pairing drivers.",
                        )
                    sh = session.scalars(
                        select(DriverShift).where(
                            DriverShift.dispatch_id == dispatch.id,
                            DriverShift.driver_id == driver_id,
                        )
                    ).first()
                    if sh is None or sh.dropped_out:
                        raise HTTPException(
                            409,
                            f"Driver {driver_id} has no active allocation in this dispatch.",
                        )
                    # Revoke prior unconsumed invitations ONLY for this driver
                    old_invs = session.scalars(
                        select(PairingInvitation).where(
                            PairingInvitation.dispatch_id == dispatch.id,
                            PairingInvitation.driver_id == driver_id,
                            PairingInvitation.consumed_at.is_(None),
                            PairingInvitation.revoked_at.is_(None),
                        )
                    ).all()
                    for inv in old_invs:
                        inv.revoked_at = now
                    active_code_hashes = {
                        row.code_hash
                        for row in session.scalars(
                            select(PairingInvitation).where(
                                PairingInvitation.dispatch_id == dispatch.id,
                                PairingInvitation.consumed_at.is_(None),
                                PairingInvitation.revoked_at.is_(None),
                                PairingInvitation.expires_at > now,
                            )
                        ).all()
                    }
                    raw_token = secrets.token_urlsafe(32)
                    code = f"{secrets.randbelow(1000000):06d}"
                    for _ in range(32):
                        if digest(code) not in active_code_hashes:
                            break
                        code = f"{secrets.randbelow(1000000):06d}"
                    expires = now + 300
                    inv_id = uuid4().hex
                    session.add(
                        PairingInvitation(
                            id=inv_id,
                            dispatch_id=dispatch.id,
                            driver_id=driver_id,
                            token_hash=digest(raw_token),
                            code_hash=digest(code),
                            expires_at=expires,
                            attempts=0,
                            created_at=now,
                        )
                    )
                    self._bump_state(session, dispatch)
                    return {
                        "driver_id": driver_id,
                        "driver_name": drv.name,
                        "vehicle_id": drv.vehicle_id,
                        "token": raw_token,
                        "code": code,
                        "expires": expires,
                        "invitation": inv_id,
                        "origin": legacy_live.mobile_origin(),
                    }

    def revoke_driver_session(self, driver_id: str) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    sess_list = session.scalars(
                        select(DriverSession).where(
                            DriverSession.dispatch_id == dispatch.id,
                            DriverSession.driver_id == driver_id,
                            DriverSession.revoked_at.is_(None),
                        )
                    ).all()
                    for s_row in sess_list:
                        s_row.revoked_at = now
                    self.volatile_locations.pop((dispatch.id, driver_id), None)
                    self._log_event(
                        session,
                        dispatch.id,
                        f"Revoked session for driver {driver_id}",
                        driver_id=driver_id,
                    )
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Delivery Management & CSV Import
    # ------------------------------------------------------------------
    def create_delivery(self, body: DeliveryCreate) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    if dispatch.status not in ("DRAFT", "CONFIRMED", "ACTIVE"):
                        raise HTTPException(409, "Start a new draft dispatch before adding deliveries.")
                    existing = session.scalars(
                        select(DeliveryOrder).where(DeliveryOrder.dispatch_id == dispatch.id)
                    ).all()
                    if len(existing) >= MAX_DISPATCH_STOPS:
                        raise HTTPException(
                            422,
                            f"Live dispatch limit is {MAX_DISPATCH_STOPS} delivery stops.",
                        )
                    if any(o.delivery_id == body.delivery_id for o in existing):
                        raise HTTPException(
                            409,
                            f"Delivery reference '{body.delivery_id}' already exists in this dispatch.",
                        )
                    if body.deadline_epoch is not None and body.deadline_epoch <= now:
                        raise HTTPException(422, "Delivery deadline must be in the future.")
                    avail_drivers = session.scalars(
                        select(FleetDriver).where(FleetDriver.available.is_(True))
                    ).all()
                    if avail_drivers:
                        max_carry = max(d.carry_kg for d in avail_drivers)
                        max_pkgs = max(d.max_packages for d in avail_drivers)
                        if body.weight_kg > max_carry:
                            raise HTTPException(
                                422,
                                f"Delivery weight {body.weight_kg:g} kg exceeds all available drivers' walking carrying limit (max {max_carry:g} kg).",
                            )
                        if body.package_count > max_pkgs:
                            raise HTTPException(
                                422,
                                f"Package count {body.package_count} exceeds all available drivers' walking trip limit (max {max_pkgs} packages).",
                            )
                        vehs = {
                            v.id: v
                            for v in session.scalars(select(FleetVehicle)).all()
                        }
                        total_cap = sum(vehs[d.vehicle_id].payload_kg for d in avail_drivers if d.vehicle_id in vehs)
                        new_total_wt = sum(o.weight_kg for o in existing) + body.weight_kg
                        if new_total_wt > total_cap + 1e-6:
                            raise HTTPException(
                                422,
                                f"Total fleet demand {new_total_wt:g} kg exceeds combined available vehicle payload ({total_cap:g} kg).",
                            )

                    session.add(
                        DeliveryOrder(
                            uid=uuid4().hex,
                            dispatch_id=dispatch.id,
                            delivery_id=body.delivery_id,
                            label=body.label or body.delivery_id,
                            latitude=body.latitude,
                            longitude=body.longitude,
                            package_count=body.package_count,
                            weight_kg=body.weight_kg,
                            service_seconds=body.service_seconds,
                            instructions=body.instructions,
                            priority=body.priority,
                            deadline_epoch=body.deadline_epoch,
                            status="PENDING",
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def patch_delivery(self, delivery_id: str, body: DeliveryPatch) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    order = session.scalars(
                        select(DeliveryOrder).where(
                            DeliveryOrder.dispatch_id == dispatch.id,
                            DeliveryOrder.delivery_id == delivery_id,
                        )
                    ).first()
                    if order is None:
                        raise HTTPException(404, f"Unknown delivery '{delivery_id}'.")
                    if order.status in ("COMPLETED", "FAILED", "IN_PROGRESS"):
                        raise HTTPException(
                            409,
                            f"Delivery {delivery_id} is {order.status} and cannot be edited.",
                        )
                    for k, v in body.model_dump(exclude_none=True).items():
                        setattr(order, k, v)
                    order.updated_at = now
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def delete_delivery(self, delivery_id: str) -> dict[str, Any]:
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    order = session.scalars(
                        select(DeliveryOrder).where(
                            DeliveryOrder.dispatch_id == dispatch.id,
                            DeliveryOrder.delivery_id == delivery_id,
                        )
                    ).first()
                    if order is None:
                        raise HTTPException(404, f"Unknown delivery '{delivery_id}'.")
                    if order.status in ("COMPLETED", "FAILED", "IN_PROGRESS"):
                        raise HTTPException(
                            409,
                            f"Delivery {delivery_id} is {order.status} and cannot be removed.",
                        )
                    session.delete(order)
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def import_csv(self, body: CsvImportRequest) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                avail_drivers = session.scalars(
                    select(FleetDriver).where(FleetDriver.available.is_(True))
                ).all()
                max_carry = max((d.carry_kg for d in avail_drivers), default=None)
                max_pkgs = max((d.max_packages for d in avail_drivers), default=None)

            parsed = parse_and_validate_csv(
                body.csv_text,
                now_epoch=now,
                max_stops=MAX_DISPATCH_STOPS,
                max_carry_kg=max_carry,
                max_packages=max_pkgs,
            )
            if not body.confirm:
                return parsed
            if not parsed["valid"]:
                raise HTTPException(
                    422,
                    parsed["errors"][0]["message"] if parsed["errors"] else "Invalid CSV data.",
                )

            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    if dispatch.status != "DRAFT":
                        raise HTTPException(
                            409,
                            "Complete or reset the active dispatch before importing a new delivery batch.",
                        )
                    if body.replace_existing:
                        old_orders = session.scalars(
                            select(DeliveryOrder).where(DeliveryOrder.dispatch_id == dispatch.id)
                        ).all()
                        for old in old_orders:
                            session.delete(old)
                        session.flush()
                    existing_ids = {
                        o.delivery_id
                        for o in session.scalars(
                            select(DeliveryOrder).where(DeliveryOrder.dispatch_id == dispatch.id)
                        ).all()
                    }
                    if len(existing_ids) + len(parsed["rows"]) > MAX_DISPATCH_STOPS:
                        raise HTTPException(
                            422,
                            f"Importing {len(parsed['rows'])} stops would exceed the {MAX_DISPATCH_STOPS}-stop limit.",
                        )
                    for row in parsed["rows"]:
                        if row["delivery_id"] in existing_ids:
                            raise HTTPException(
                                409,
                                f"Delivery ID '{row['delivery_id']}' already exists in dispatch.",
                            )
                        session.add(
                            DeliveryOrder(
                                uid=uuid4().hex,
                                dispatch_id=dispatch.id,
                                delivery_id=row["delivery_id"],
                                label=row["label"],
                                latitude=row["latitude"],
                                longitude=row["longitude"],
                                package_count=row["package_count"],
                                weight_kg=row["weight_kg"],
                                service_seconds=row["service_seconds"],
                                instructions=row["instructions"],
                                priority=row["priority"],
                                deadline_epoch=row["deadline_epoch"],
                                status="PENDING",
                                created_at=now,
                                updated_at=now,
                            )
                        )
                    self._log_event(
                        session,
                        dispatch.id,
                        f"Imported {len(parsed['rows'])} validated delivery stops from CSV",
                    )
                    self._bump_state(session, dispatch)
        return {"imported": len(parsed["rows"]), "snapshot": self.get_admin_snapshot()}

    # ------------------------------------------------------------------
    # Parking Bay Management
    # ------------------------------------------------------------------
    @staticmethod
    def _record_bay(session, body: BayUpsert, now: float) -> ParkingBay:
        bay = session.get(ParkingBay, body.id)
        if bay is None:
            bay = ParkingBay(id=body.id)
            session.add(bay)
        bay.name = body.name
        bay.latitude = body.latitude
        bay.longitude = body.longitude
        bay.capacity = body.capacity
        bay.access = body.access
        bay.permitted = body.permitted
        bay.restricted_vehicle = body.restricted_vehicle
        bay.opens = body.opens
        bay.closes = body.closes
        bay.max_minutes = body.max_minutes
        bay.search_seconds = body.search_seconds
        bay.failure_seconds = body.failure_seconds
        bay.status = body.status
        bay.ttl_minutes = body.ttl_minutes
        bay.observed_at = now
        bay.reporter = "Dispatcher"
        bay.busy_lanes = body.busy_lanes
        bay.busy_until = body.busy_until
        bay.is_fictional_demo = body.is_fictional_demo
        bay.updated_at = now

        session.add(
            ParkingObservation(
                id=uuid4().hex,
                bay_id=bay.id,
                status=bay.status,
                reporter="Dispatcher",
                ttl_minutes=bay.ttl_minutes,
                busy_lanes=bay.busy_lanes,
                busy_until=bay.busy_until,
                note=body.note,
                observed_at=now,
            )
        )
        return bay

    def import_parking(self, body: ParkingCsvRequest) -> dict[str, Any]:
        with self.lock:
            now = time.time()
            try:
                bays = parse_parking_csv(body.csv_text, now)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            with self.SessionFactory() as session, session.begin():
                existing = session.scalars(
                    select(ParkingBay.id).where(ParkingBay.id.in_([bay.id for bay in bays]))
                ).all()
                if not body.confirm:
                    return {"rows": [bay.model_dump() for bay in bays], "existing": existing}
                dispatch = self._get_or_create_current_dispatch(session)
                if dispatch.status != "DRAFT":
                    raise HTTPException(409, "Import parking before confirming dispatch. Use observations during a live route.")
                if set(existing) != set(body.update_ids):
                    raise HTTPException(409, "Preview again and confirm updates to existing bays.")
                for bay in bays:
                    self._record_bay(session, bay, now)
                self._log_event(session, dispatch.id, f"Imported {len(bays)} parking bays from CSV")
                self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def upsert_bay(self, body: BayUpsert) -> dict[str, Any]:
        now = time.time()
        affected_drivers: list[str] = []
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    if body.busy_lanes and body.busy_until <= now:
                        raise HTTPException(422, "Reserved busy_until timestamp must be in the future.")
                    dispatch = self._get_or_create_current_dispatch(session)
                    bay = self._record_bay(session, body, now)
                    # Clear driver exclusions for this bay when dispatcher refreshes observation
                    shifts = session.scalars(
                        select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                    ).all()
                    for sh in shifts:
                        excl = json.loads(sh.excluded_bays_json or "{}")
                        if bay.id in excl:
                            excl.pop(bay.id, None)
                            sh.excluded_bays_json = json.dumps(excl)
                    # Check if any Reserved/Approaching reservations on this bay are now invalid
                    active_res = session.scalars(
                        select(ParkingReservation).where(
                            ParkingReservation.dispatch_id == dispatch.id,
                            ParkingReservation.bay_id == bay.id,
                            ParkingReservation.status.in_(["Reserved", "Approaching"]),
                        )
                    ).all()
                    for r in active_res:
                        if (
                            bay.status in ("CLOSED", "OCCUPIED_REPORTED", "UNKNOWN")
                            or not bay.permitted
                            or r.lane_index >= bay.capacity
                            or (bay.restricted_vehicle and bay.restricted_vehicle != r.vehicle_id)
                        ):
                            r.status = "Blocked" if bay.status == "CLOSED" else "Released"
                            r.revision += 1
                            r.updated_at = now
                            if r.driver_id not in affected_drivers:
                                affected_drivers.append(r.driver_id)
                    self._log_event(
                        session,
                        dispatch.id,
                        f"{bay.id} ({bay.name}) · {bay.status}",
                        kind="parking",
                        bay_id=bay.id,
                        note=body.note,
                    )
                    self._bump_state(session, dispatch)
        if affected_drivers:
            return self.replan(
                ReplanRequest(
                    driver_ids=affected_drivers,
                    reason=f"Parking bay {body.id} updated to {body.status}",
                )
            )
        return self.get_admin_snapshot()

    def delete_bay(self, bay_id: str) -> dict[str, Any]:
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    bay = session.get(ParkingBay, bay_id)
                    if bay is None:
                        raise HTTPException(404, f"Unknown parking bay '{bay_id}'.")
                    dispatch = self._get_or_create_current_dispatch(session)
                    in_use = session.scalars(
                        select(ParkingReservation).where(
                            ParkingReservation.dispatch_id == dispatch.id,
                            ParkingReservation.bay_id == bay_id,
                            ParkingReservation.status.in_(["Reserved", "Approaching", "Occupied"]),
                        )
                    ).first()
                    if in_use is not None:
                        raise HTTPException(
                            409,
                            f"Cannot delete bay {bay_id} while active or occupied reservations exist.",
                        )
                    session.delete(bay)
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Optimization Preview, Comparison & Confirmation
    # ------------------------------------------------------------------
    def _build_optimizer_inputs(
        self, session, dispatch: FleetDispatch, driver_ids: list[str] | None, now: float
    ) -> dict[str, Any]:
        settings = session.get(FleetSettings, 1)
        all_drivers = session.scalars(select(FleetDriver).where(FleetDriver.operational_status != "ARCHIVED").order_by(FleetDriver.id)).all()
        vehs = {v.id: v for v in session.scalars(select(FleetVehicle)).all()}
        selected = [
            d
            for d in all_drivers
            if d.available and (driver_ids is None or d.id in driver_ids)
        ]
        orders = session.scalars(
            select(DeliveryOrder).where(
                DeliveryOrder.dispatch_id == dispatch.id,
                DeliveryOrder.status.in_(["PENDING", "ASSIGNED", "UNASSIGNED"]),
            )
        ).all()
        bays = session.scalars(select(ParkingBay).order_by(ParkingBay.id)).all()

        driver_dicts = []
        for d in selected:
            v = vehs.get(d.vehicle_id)
            loc = self.volatile_locations.get((dispatch.id, d.id))
            use_loc = loc and (now - loc["timestamp"] <= 90)
            driver_dicts.append(
                {
                    "id": d.id,
                    "name": d.name,
                    "vehicle_id": d.vehicle_id,
                    "vehicle_type": v.vehicle_type if v else "Van",
                    "payload_kg": v.payload_kg if v else 250.0,
                    "carry_kg": d.carry_kg,
                    "max_packages": d.max_packages,
                    "max_walk_m": d.max_walk_m,
                    "available": d.available,
                    "color": d.color,
                    "origin_lat": loc["latitude"] if use_loc else dispatch.depot_lat,
                    "origin_lng": loc["longitude"] if use_loc else dispatch.depot_lng,
                }
            )
        delivery_dicts = [
            {
                "delivery_id": o.delivery_id,
                "label": o.label,
                "latitude": o.latitude,
                "longitude": o.longitude,
                "package_count": o.package_count,
                "weight_kg": o.weight_kg,
                "service_seconds": o.service_seconds,
                "instructions": o.instructions,
                "priority": o.priority,
                "deadline_epoch": o.deadline_epoch,
            }
            for o in orders
        ]
        bay_dicts = [_bay_dict(b, now) for b in bays]
        depot = {
            "name": dispatch.depot_name,
            "latitude": dispatch.depot_lat,
            "longitude": dispatch.depot_lng,
        }
        rate = settings.earning_rate_paise if (settings and dispatch.status == "DRAFT") else dispatch.earning_rate_paise
        return {
            "dispatch_id": dispatch.id,
            "state_version": dispatch.state_version,
            "ops_revision": dispatch.ops_revision,
            "depot": depot,
            "drivers": driver_dicts,
            "deliveries": delivery_dicts,
            "bays": bay_dicts,
            "rate_paise": rate,
        }

    def preview_optimization(self, body: OptimizePreviewRequest) -> dict[str, Any]:
        now = time.time()
        is_demo = os.getenv("PARKROUTE_PUBLIC_DEMO", "").lower() == "true"
        max_concurrent = 2 if is_demo else 4
        with self.lock:
            if self.active_opt_count >= max_concurrent:
                raise HTTPException(
                    429,
                    "Optimization already running. Wait a moment before starting another run.",
                    headers={"Retry-After": "3"},
                )
            with self.SessionFactory() as session:
                dispatch = self._get_or_create_current_dispatch(session)
                if dispatch.status not in ("DRAFT", "CONFIRMED"):
                    raise HTTPException(
                        409,
                        "Active dispatch is already underway. Use Replan for in-progress adjustments.",
                    )
                inputs = self._build_optimizer_inputs(session, dispatch, body.driver_ids, now)
                provider = self._provider()
            dedup_key = (
                inputs["dispatch_id"],
                inputs["ops_revision"],
                body.strategy,
                tuple(sorted(body.driver_ids or [])),
                bool(body.compare_all),
            )
            cached_entry = self.opt_cooldown_cache.get(dedup_key)
            if cached_entry and now - cached_entry[0] <= (3.0 if is_demo else 1.0):
                prev_existing = self.pending_previews.get(cached_entry[1])
                if prev_existing is not None:
                    return {
                        "preview_id": cached_entry[1],
                        "expires_at": prev_existing["created_at"] + PREVIEW_TTL,
                        "state_version": prev_existing["state_version"],
                        "ops_revision": prev_existing["ops_revision"],
                        "depot": prev_existing["depot"],
                        "strategy": body.strategy,
                        "result": prev_existing["result"],
                        "comparisons": prev_existing["comparisons"],
                    }
            self.active_opt_count += 1

        try:
            # Run CP-SAT + Google routing OUTSIDE self.lock!
            if body.compare_all:
                comp = compare_strategies(
                    depot=inputs["depot"],
                    drivers=inputs["drivers"],
                    deliveries=inputs["deliveries"],
                    bays=inputs["bays"],
                    provider=provider,
                    earning_rate_paise=inputs["rate_paise"],
                    now=now,
                )
                primary = comp["strategies"][body.strategy]
                comparisons = {
                    k: {
                        kk: vv
                        for kk, vv in v.items()
                        if kk not in ("volatile_polylines", "_stage2_snapshot")
                    }
                    for k, v in comp["strategies"].items()
                }
                polylines_by_strategy = {
                    k: v.get("volatile_polylines", {}) for k, v in comp["strategies"].items()
                }
            else:
                primary = optimize_fleet(
                    depot=inputs["depot"],
                    drivers=inputs["drivers"],
                    deliveries=inputs["deliveries"],
                    bays=inputs["bays"],
                    provider=provider,
                    strategy=body.strategy,
                    earning_rate_paise=inputs["rate_paise"],
                    now=now,
                )
                primary.pop("_stage2_snapshot", None)
                comparisons = None
                polylines_by_strategy = {
                    body.strategy: primary.get("volatile_polylines", {})
                }
        finally:
            with self.lock:
                self.active_opt_count = max(0, self.active_opt_count - 1)

        preview_id = uuid4().hex
        clean_primary = {
            k: v
            for k, v in primary.items()
            if k not in ("volatile_polylines", "_stage2_snapshot")
        }
        with self.lock:
            if len(self.pending_previews) >= 10:
                oldest = sorted(self.pending_previews.items(), key=lambda x: x[1]["created_at"])[:5]
                for k, _ in oldest:
                    self.pending_previews.pop(k, None)
            self.pending_previews[preview_id] = {
                "dispatch_id": inputs["dispatch_id"],
                "state_version": inputs["state_version"],
                "ops_revision": inputs["ops_revision"],
                "strategy": body.strategy,
                "depot": inputs["depot"],
                "driver_ids": [d["id"] for d in inputs["drivers"]],
                "rate_paise": inputs["rate_paise"],
                "result": clean_primary,
                "comparisons": comparisons,
                "polylines_by_strategy": polylines_by_strategy,
                "created_at": now,
            }
            self.opt_cooldown_cache[dedup_key] = (time.time(), preview_id)

        return {
            "preview_id": preview_id,
            "expires_at": now + PREVIEW_TTL,
            "state_version": inputs["state_version"],
            "ops_revision": inputs["ops_revision"],
            "depot": inputs["depot"],
            "strategy": body.strategy,
            "result": clean_primary,
            "comparisons": comparisons,
        }

    def confirm_optimization(self, body: OptimizeConfirmRequest) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            preview = self.pending_previews.get(body.preview_id)
            if preview is None:
                raise HTTPException(
                    404,
                    "Optimization preview expired or not found. Run optimization again.",
                )
            now = time.time()
            if now >= preview["created_at"] + PREVIEW_TTL:
                self.pending_previews.pop(body.preview_id, None)
                raise HTTPException(409, "Allocation preview expired. Recalculate routes to refresh parking reservations.")
            chosen_strategy = body.strategy or preview["strategy"]
            if preview.get("comparisons") and chosen_strategy in preview["comparisons"]:
                result = preview["comparisons"][chosen_strategy]
                polys = preview["polylines_by_strategy"].get(chosen_strategy, {})
            elif chosen_strategy == preview["strategy"]:
                result = preview["result"]
                polys = preview["polylines_by_strategy"].get(chosen_strategy, {})
            else:
                raise HTTPException(422, f"Strategy {chosen_strategy} was not computed in this preview.")

            if result["solver_status"] == SOLVER_STATUS_PROVIDER_UNAVAILABLE:
                raise HTTPException(
                    503,
                    "Cannot confirm allocation while the routing provider is unavailable.",
                )
            if result["solver_status"] not in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE):
                raise HTTPException(
                    422,
                    f"Cannot confirm allocation with solver status '{result['solver_status']}'.",
                )
            if not result.get("all_routes_validated", False) or any(
                not v.get("validated", False)
                for plan in result["driver_plans"]
                for v in plan["visits"]
            ):
                raise HTTPException(
                    422,
                    "Cannot confirm allocation containing unvalidated live routes.",
                )
            metrics = result["metrics"]
            reference = metrics.get("efficiency_reference_cost_seconds")
            if (chosen_strategy != "EFFICIENCY" and reference and
                    metrics["total_operational_time_seconds"] > reference * STRATEGY_BUDGET_PCT[chosen_strategy] // 100):
                raise HTTPException(422, "Allocation exceeds the selected strategy budget. Run optimization again.")
            if result["served_count"] == 0:
                raise HTTPException(
                    422,
                    "Cannot confirm an allocation with zero served deliveries.",
                )

            pending_polys: dict[tuple[str, str, str], dict[str, str]] = {}
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    if (
                        dispatch.id != preview["dispatch_id"]
                        or dispatch.state_version != preview["state_version"]
                        or dispatch.ops_revision != preview["ops_revision"]
                    ):
                        raise HTTPException(
                            409,
                            "Fleet state changed since optimization preview was generated. Re-run optimization before confirming.",
                        )
                    settings = session.get(FleetSettings, 1)
                    rate_snapshot = settings.earning_rate_paise if settings else preview["rate_paise"]
                    dispatch.strategy = chosen_strategy
                    dispatch.earning_rate_paise = rate_snapshot
                    dispatch.status = "CONFIRMED"
                    dispatch.confirmed_at = now
                    dispatch.route_version += 1
                    dispatch.optimization_summary_json = json.dumps(
                        {
                            "strategy": chosen_strategy,
                            "solver_status": result["solver_status"],
                            "solver_ms": result["solver_ms"],
                            "metrics": result["metrics"],
                            "fairness": result["fairness"],
                            "served_count": result["served_count"],
                            "unassigned_count": result["unassigned_count"],
                            "confirmed_at": now,
                        }
                    )
                    session.add(
                        OptimizationSummary(
                            id=uuid4().hex,
                            dispatch_id=dispatch.id,
                            strategy=chosen_strategy,
                            status=result["solver_status"],
                            summary_json=dispatch.optimization_summary_json,
                            created_at=now,
                        )
                    )

                    # Clear any prior draft visits/reservations/shifts before persisting confirmed plan
                    for model_cls in (ParkingReservation, ParkingVisit, DriverShift):
                        old_rows = session.scalars(
                            select(model_cls).where(model_cls.dispatch_id == dispatch.id)
                        ).all()
                        for r in old_rows:
                            session.delete(r)
                    session.flush()

                    bay_map = {
                        b.id: b
                        for b in session.scalars(select(ParkingBay)).all()
                    }
                    inserted_res: list[ParkingReservation] = []

                    first_visit_by_driver: dict[str, str] = {}
                    for plan in result["driver_plans"]:
                        drv_id = plan["driver_id"]
                        veh_id = plan["vehicle_id"]
                        sh = DriverShift(
                            id=uuid4().hex,
                            dispatch_id=dispatch.id,
                            driver_id=drv_id,
                            vehicle_id=veh_id,
                            phase="OFF_SHIFT" if plan["assigned_deliveries"] > 0 else "ALL_RESOLVED",
                            route_version=dispatch.route_version,
                            revision=0,
                            original_assigned_count=plan["assigned_deliveries"],
                            updated_at=now,
                        )
                        session.add(sh)
                        for v in plan["visits"]:
                            vid = uuid4().hex
                            if drv_id not in first_visit_by_driver:
                                first_visit_by_driver[drv_id] = vid
                            pv = ParkingVisit(
                                id=vid,
                                dispatch_id=dispatch.id,
                                driver_id=drv_id,
                                vehicle_id=veh_id,
                                bay_id=v["bay_id"],
                                bay_name=v["bay_name"],
                                visit_order=v["visit_order"],
                                lane_index=v["lane_index"],
                                stop_ids_json=json.dumps(v["stop_ids"]),
                                arrival_time=v["arrival_time"],
                                start_time=v["start_time"],
                                end_time=v["end_time"],
                                drive_seconds=v["drive_seconds"],
                                drive_meters=v["drive_meters"],
                                search_seconds=v["search_seconds"],
                                wait_seconds=v["wait_seconds"],
                                walk_seconds=v["walk_seconds"],
                                walk_meters=v["walk_meters"],
                                service_seconds=v["service_seconds"],
                                disruption_seconds=v["disruption_seconds"],
                                total_cost_seconds=v["total_cost_seconds"],
                                status="PLANNED",
                                reason=v["reason"],
                                legs_json=json.dumps(v["legs"]),
                            )
                            session.add(pv)

                            pr = ParkingReservation(
                                id=uuid4().hex,
                                dispatch_id=dispatch.id,
                                driver_id=drv_id,
                                vehicle_id=veh_id,
                                bay_id=v["bay_id"],
                                visit_id=vid,
                                lane_index=v["lane_index"],
                                estimated_arrival=v["arrival_time"],
                                reserved_start=v["start_time"],
                                reserved_end=v["end_time"],
                                status="Reserved",
                                revision=1,
                                updated_at=now,
                            )
                            inserted_res.append(pr)

                            poly_pair = polys.get((drv_id, v["visit_order"]))
                            if poly_pair:
                                pending_polys[(dispatch.id, drv_id, vid)] = poly_pair

                            for seq_pos, sid in enumerate(v["stop_ids"]):
                                order = session.scalars(
                                    select(DeliveryOrder).where(
                                        DeliveryOrder.dispatch_id == dispatch.id,
                                        DeliveryOrder.delivery_id == sid,
                                    )
                                ).first()
                                if order:
                                    order.status = "ASSIGNED"
                                    order.custody_state = "ASSIGNED_UNSTARTED"
                                    order.assigned_driver_id = drv_id
                                    order.original_driver_id = drv_id
                                    order.assigned_bay_id = v["bay_id"]
                                    order.visit_id = vid
                                    order.sequence_index = seq_pos
                                    order.estimated_arrival = v["stop_etas"].get(sid, v["start_time"])
                                    order.unassigned_reason = None
                                    order.updated_at = now
                        sh.current_visit_id = first_visit_by_driver.get(drv_id)

                    self._assert_lane_capacity_commit(
                        session, dispatch.id, inserted_res, set(), bay_map, now
                    )
                    for pr in inserted_res:
                        session.add(pr)

                    unassigned_map = {
                        u["delivery_id"]: u["reason"] for u in result["unassigned_deliveries"]
                    }
                    for sid, reason in unassigned_map.items():
                        order = session.scalars(
                            select(DeliveryOrder).where(
                                DeliveryOrder.dispatch_id == dispatch.id,
                                DeliveryOrder.delivery_id == sid,
                            )
                        ).first()
                        if order:
                            order.status = "UNASSIGNED"
                            order.custody_state = "UNASSIGNED"
                            order.assigned_driver_id = None
                            order.assigned_bay_id = None
                            order.visit_id = None
                            order.unassigned_reason = reason
                            order.updated_at = now

                    self._log_event(
                        session,
                        dispatch.id,
                        f"Confirmed {chosen_strategy} allocation · {result['served_count']} stop(s) across {sum(1 for p in result['driver_plans'] if p['assigned_deliveries'] > 0)} driver(s)",
                        kind="optimization",
                    )
                    self._bump_state(session, dispatch, ops=True)
            self.pending_previews.pop(body.preview_id, None)
            # Only populate volatile polyline cache AFTER DB transaction commits!
            self.volatile_polylines.update(pending_polys)
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Dynamic Replanning & Shared Parking Overrun Checks
    # ------------------------------------------------------------------
    def replan(self, body: ReplanRequest) -> dict[str, Any]:
        return self._plan_replacement(body)

    def _plan_replacement(self, body: ReplanRequest, source: str | None = None,
                          recover: bool = False) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                dispatch = self._get_or_create_current_dispatch(session)
                if dispatch.status not in ("CONFIRMED", "ACTIVE"):
                    raise HTTPException(409, "Confirm a fleet allocation before replanning.")
                settings = session.get(FleetSettings, 1)
                all_drivers = session.scalars(select(FleetDriver).where(FleetDriver.operational_status != "ARCHIVED").order_by(FleetDriver.id)).all()
                vehs = {v.id: v for v in session.scalars(select(FleetVehicle)).all()}
                shifts = {
                    sh.driver_id: sh
                    for sh in session.scalars(
                        select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                    ).all()
                }
                orders = session.scalars(
                    select(DeliveryOrder).where(DeliveryOrder.dispatch_id == dispatch.id)
                ).all()
                visits = session.scalars(
                    select(ParkingVisit).where(ParkingVisit.dispatch_id == dispatch.id)
                ).all()
                reservations = session.scalars(
                    select(ParkingReservation).where(ParkingReservation.dispatch_id == dispatch.id)
                ).all()
                bays = session.scalars(select(ParkingBay).order_by(ParkingBay.id)).all()

                # Identify affected drivers (not dropped out, not parked/finished)
                target_driver_ids = set(body.driver_ids or [])
                if body.delay_driver_id:
                    target_driver_ids.add(body.delay_driver_id)
                if not target_driver_ids:
                    target_driver_ids = {
                        d.id
                        for d in all_drivers
                        if d.available
                        and not (shifts.get(d.id) and shifts[d.id].dropped_out)
                        and not (shifts.get(d.id) and shifts[d.id].ended_at)
                    }

                target_driver_ids = {
                    d.id for d in all_drivers if d.available and d.id in target_driver_ids
                    and d.id != source and not (shifts.get(d.id) and (
                        shifts[d.id].dropped_out or shifts[d.id].ended_at or shifts[d.id].parked_bay_id
                    ))
                }
                custody = {}
                transfers = set()
                if source:
                    if source not in shifts or not shifts[source].dropped_out:
                        raise HTTPException(409, "Mark the source driver unavailable before handoff.")
                    custody = {o.delivery_id: o.status for o in orders if o.assigned_driver_id == source
                               and o.status in ("HANDOFF_PENDING", "IN_PROGRESS")}
                    transfers = {sid for sid, status in custody.items() if recover or status == "HANDOFF_PENDING"}
                    if not transfers:
                        raise HTTPException(409, "No unstarted stops. Confirm recovery of interrupted parcels first.")
                    if not target_driver_ids:
                        raise HTTPException(422, "No eligible recipient is available. Custody is unchanged.")

                # Preserve completed, failed, parked/in-progress orders & visits of unaffected drivers
                locked_visit_rows: list[dict[str, Any]] = []
                locked_order_ids: set[str] = set()
                locked_weight_by_driver: dict[str, float] = {}
                for o in orders:
                    if o.status in ("COMPLETED", "FAILED", "IN_PROGRESS", "HANDOFF_PENDING"):
                        locked_order_ids.add(o.delivery_id)
                        if o.status == "IN_PROGRESS" and o.assigned_driver_id:
                            locked_weight_by_driver[o.assigned_driver_id] = (
                                locked_weight_by_driver.get(o.assigned_driver_id, 0.0) + o.weight_kg
                            )
                    elif o.assigned_driver_id and o.assigned_driver_id not in target_driver_ids and o.status == "ASSIGNED":
                        locked_order_ids.add(o.delivery_id)

                res_by_visit = {r.visit_id: r for r in reservations if r.visit_id}
                for pv in visits:
                    sh = shifts.get(pv.driver_id)
                    is_parked_here = sh and sh.parked_bay_id == pv.bay_id and sh.current_visit_id == pv.id
                    if pv.status == "COMPLETED" or is_parked_here or (
                        pv.driver_id not in target_driver_ids and pv.status in ("PLANNED", "ACTIVE")
                    ):
                        linked_r = res_by_visit.get(pv.id)
                        locked_visit_rows.append(
                            {
                                "id": pv.id,
                                "dispatch_id": pv.dispatch_id,
                                "reservation_id": linked_r.id if linked_r else "",
                                "driver_id": pv.driver_id,
                                "vehicle_id": pv.vehicle_id,
                                "bay_id": pv.bay_id,
                                "lane_index": pv.lane_index,
                                "start_time": pv.start_time,
                                "end_time": pv.end_time,
                                "status": linked_r.status if linked_r else pv.status,
                            }
                        )
                        if is_parked_here:
                            for sid in json.loads(pv.stop_ids_json):
                                locked_order_ids.add(sid)

                # Build candidate drivers from target_driver_ids (if available & not dropped out & not parked)
                replan_drivers = []
                snapshot_origins: dict[str, tuple[float, float, bool]] = {}
                for d in all_drivers:
                    if d.id not in target_driver_ids or not d.available:
                        continue
                    sh = shifts.get(d.id)
                    if sh and (sh.dropped_out or sh.ended_at or sh.parked_bay_id):
                        continue
                    v = vehs.get(d.vehicle_id)
                    loc = self.volatile_locations.get((dispatch.id, d.id))
                    use_loc = bool(loc and (now - loc["timestamp"] <= 90))
                    orig_lat = loc["latitude"] if use_loc else dispatch.depot_lat
                    orig_lng = loc["longitude"] if use_loc else dispatch.depot_lng
                    snapshot_origins[d.id] = (orig_lat, orig_lng, use_loc)
                    excl = json.loads(sh.excluded_bays_json) if sh else {}
                    ready_t = now + (body.delay_minutes * 60 if body.delay_driver_id == d.id else 0)
                    replan_drivers.append(
                        {
                            "id": d.id,
                            "name": d.name,
                            "vehicle_id": d.vehicle_id,
                            "payload_kg": v.payload_kg if v else 250.0,
                            "carry_kg": d.carry_kg,
                            "max_packages": d.max_packages,
                            "max_walk_m": d.max_walk_m,
                            "available": True,
                            "color": d.color,
                            "origin_lat": orig_lat,
                            "origin_lng": orig_lng,
                            "locked_weight_kg": locked_weight_by_driver.get(d.id, 0.0),
                            "ready_time": ready_t,
                            "excluded_bays": [bid for bid, exp in excl.items() if exp > now],
                        }
                    )

                replan_orders = []
                for o in orders:
                    if o.delivery_id not in transfers:
                        if o.delivery_id in locked_order_ids or (source and o.status != "ASSIGNED"):
                            continue
                    locked_drv = None
                    if (
                        o.status == "ASSIGNED"
                        and o.custody_state != "HANDOFF_CONFIRMED"
                        and o.assigned_driver_id
                    ):
                        osh = shifts.get(o.assigned_driver_id)
                        if source or (osh and osh.started_at is not None and not osh.dropped_out):
                            # Driver has already departed with loaded vehicle: keep parcel ownership fixed!
                            locked_drv = o.assigned_driver_id
                    replan_orders.append(
                        {
                            "delivery_id": o.delivery_id,
                            "label": o.label,
                            "latitude": o.latitude,
                            "longitude": o.longitude,
                            "package_count": o.package_count,
                            "weight_kg": o.weight_kg,
                            "service_seconds": o.service_seconds,
                            "instructions": o.instructions,
                            "priority": o.priority,
                            "deadline_epoch": o.deadline_epoch,
                            "locked_driver_id": locked_drv,
                            "required": bool(source and o.delivery_id not in transfers),
                        }
                    )
                bay_dicts = [_bay_dict(b, now) for b in bays]
                existing_res = [
                    {
                        "id": r.id,
                        "dispatch_id": r.dispatch_id,
                        "bay_id": r.bay_id,
                        "lane_index": r.lane_index,
                        "reserved_start": r.reserved_start,
                        "reserved_end": r.reserved_end,
                        "driver_id": r.driver_id,
                        "vehicle_id": r.vehicle_id,
                        "status": r.status,
                    }
                    for r in reservations
                    if r.status in ("Occupied", "Reserved", "Approaching")
                    and (r.driver_id not in target_driver_ids or r.status == "Occupied")
                ]
                depot = {
                    "name": dispatch.depot_name,
                    "latitude": dispatch.depot_lat,
                    "longitude": dispatch.depot_lng,
                }
                base_dispatch_id = dispatch.id
                base_ops_rev = dispatch.ops_revision
                strategy = dispatch.strategy
                rate = dispatch.earning_rate_paise
                provider = self._provider()

        if not replan_drivers or not replan_orders:
            return self.get_admin_snapshot()

        # Run optimizer OUTSIDE self.lock
        result = optimize_fleet(
            depot=depot,
            drivers=replan_drivers,
            deliveries=replan_orders,
            bays=bay_dicts,
            provider=provider,
            strategy=strategy,
            earning_rate_paise=rate,
            now=now,
            existing_reservations=existing_res,
            locked_visits=locked_visit_rows,
            time_budget_seconds=6.0,
        )

        publication = dict(body=body, result=result, base_dispatch_id=base_dispatch_id,
                           base_ops_rev=base_ops_rev, snapshot_origins=snapshot_origins,
                           replan_drivers=replan_drivers, replan_orders=replan_orders)
        if not source:
            return self._publish_replacement(**publication)

        if (result["solver_status"] not in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE)
                or not result.get("all_routes_validated")):
            raise HTTPException(422, f"No validated transfer route ({result['solver_status']}). Custody is unchanged.")
        previous_drive = {}
        for visit in visits:
            if visit.status in ("PLANNED", "ACTIVE"):
                previous_drive[visit.driver_id] = previous_drive.get(visit.driver_id, 0) + visit.drive_seconds
        recipients = []
        transferred = set()
        by_id = {o["delivery_id"]: o for o in replan_orders}
        vehicles = {d["id"]: d for d in replan_drivers}
        covered = set()
        for plan in result["driver_plans"]:
            owner = plan["driver_id"]
            ids = [sid for visit in plan["visits"] for sid in visit["stop_ids"]]
            for sid in ids:
                if sid in covered or (sid not in transfers and by_id[sid]["locked_driver_id"] != owner):
                    raise HTTPException(409, "A replacement would change another parcel's custody.")
                covered.add(sid)
            received = sorted(transfers.intersection(ids))
            if received:
                transferred.update(received)
                remaining_kg = vehicles[owner]["payload_kg"] - sum(by_id[s]["weight_kg"] for s in ids)
                if remaining_kg < -1e-8:
                    raise HTTPException(422, "Recipient payload would be exceeded.")
                recipients.append(dict(driver_id=owner, stop_ids=received,
                    remaining_kg=round(remaining_kg, 3), work_seconds=plan["estimated_working_seconds"],
                    drive_delta_seconds=sum(v["drive_seconds"] for v in plan["visits"]) - previous_drive.get(owner, 0)))
        if not transferred or (set(by_id) - transfers - covered):
            raise HTTPException(422, "Insufficient capacity or no feasible route without displacing existing work.")
        # Unserved handoff stops stay with their original custodian.
        publication["result"] = dict(result, unassigned_deliveries=[])
        publication["replan_orders"] = [o for o in replan_orders if o["delivery_id"] in covered]
        proposal_id = uuid4().hex
        remaining = sorted(set(custody) - transferred)
        expires_at = min(now + PREVIEW_TTL, min(v["end_time"] for v in result["visits"]))
        with self.lock:
            for key in list(self.handoff_proposals):
                if self.handoff_proposals[key]["expires_at"] <= time.time():
                    del self.handoff_proposals[key]
            if len(self.handoff_proposals) >= 20:
                self.handoff_proposals.pop(next(iter(self.handoff_proposals)))
            self.handoff_proposals[proposal_id] = dict(source=source, custody=custody, recover=recover,
                recipients=recipients, transferred=transferred, remaining=remaining,
                expires_at=expires_at, publication=publication)
        return dict(proposal_id=proposal_id, driver_id=source, recipients=recipients,
                    served_count=len(transferred), remaining=remaining,
                    partial_feasible=bool(remaining), expires_at=expires_at)

    def _publish_replacement(self, *, body, result, base_dispatch_id, base_ops_rev,
                             snapshot_origins, replan_drivers, replan_orders, handoff=None):
        pending_polys: dict[tuple[str, str, str], dict[str, str]] = {}
        with self.replan_publish_lock:
            with self.lock:
                with self.SessionFactory() as session:
                    with session.begin():
                        dispatch = self._get_or_create_current_dispatch(session)
                        if (
                            dispatch.id != base_dispatch_id
                            or dispatch.status not in ("CONFIRMED", "ACTIVE")
                            or dispatch.ops_revision != base_ops_rev
                        ):
                            raise HTTPException(
                                409,
                                "Fleet operational state changed while replanning; stale replan result discarded.",
                            )
                        pub_now = time.time()
                        for drv_id, (snap_lat, snap_lng, was_loc) in snapshot_origins.items():
                            cur_loc = self.volatile_locations.get((dispatch.id, drv_id))
                            is_loc_fresh = bool(cur_loc and (pub_now - cur_loc["timestamp"] <= 90))
                            if cur_loc and is_loc_fresh:
                                if haversine_m(snap_lat, snap_lng, cur_loc["latitude"], cur_loc["longitude"]) > 250.0:
                                    raise HTTPException(
                                        409,
                                        f"Driver {drv_id} position shifted materially (>250m) during replanning; retry replan.",
                                    )
                            elif was_loc:
                                raise HTTPException(
                                    409,
                                    f"Driver {drv_id} GPS became stale during replanning; refresh location and retry.",
                                )

                        replanned_ids = [d["id"] for d in replan_drivers]
                        bay_map = {b.id: b for b in session.scalars(select(ParkingBay)).all()}
                        cur_shifts = {
                            sh.driver_id: sh
                            for sh in session.scalars(
                                select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                            ).all()
                        }

                        # Evaluate unsuccessful / unvalidated / partial solver outcomes safely!
                        failed_outcome = (
                            result["solver_status"] not in (SOLVER_STATUS_OPTIMAL, SOLVER_STATUS_FEASIBLE)
                            or not result.get("all_routes_validated", False)
                            or result["served_count"] == 0
                            or any(
                                not v.get("validated", False)
                                for p in result["driver_plans"]
                                for v in p["visits"]
                            )
                        )
                        if handoff:
                            if failed_outcome:
                                raise HTTPException(409, "Handoff route invalid. Review a new proposal.")
                            self._prepare_transfer(session, dispatch, cur_shifts, handoff, pub_now)
                        if failed_outcome or (
                            result["served_count"] < len(replan_orders) and not body.allow_partial
                        ):
                            blocked_any = False
                            for drv_id in replanned_ids:
                                sh = cur_shifts.get(drv_id)
                                if sh is None or sh.parked_bay_id:
                                    continue
                                cur_v = session.get(ParkingVisit, sh.current_visit_id) if sh.current_visit_id else None
                                bay_ok = True
                                if cur_v is not None:
                                    b_obj = bay_map.get(cur_v.bay_id)
                                    excl = json.loads(sh.excluded_bays_json or "{}")
                                    if (
                                        b_obj is None
                                        or not b_obj.permitted
                                        or _bay_condition(b_obj, pub_now) != "AVAILABLE_REPORTED"
                                        or float(excl.get(cur_v.bay_id, 0)) > pub_now
                                        or not _bay_is_open_at(b_obj, pub_now)
                                        or (b_obj.busy_lanes >= b_obj.capacity and b_obj.busy_until > pub_now)
                                    ):
                                        bay_ok = False
                                if not bay_ok:
                                    blocked_any = True
                                    sh.phase = "BLOCKED"
                                    sh.route_version += 1
                                    sh.error_message = (
                                        f"Existing route blocked (bay unavailable) and replan returned '{result['solver_status']}'."
                                    )
                                    sh.updated_at = pub_now
                                    if cur_v is not None:
                                        cur_v.status = "CANCELLED"
                                        bad_res = session.scalars(
                                            select(ParkingReservation).where(
                                                ParkingReservation.visit_id == cur_v.id,
                                                ParkingReservation.status.in_(["Reserved", "Approaching"]),
                                            )
                                        ).all()
                                        for r in bad_res:
                                            r.status = "Released"
                                            r.revision += 1
                                            r.updated_at = pub_now
                                else:
                                    sh.error_message = (
                                        f"Replan unsuccessful ({result['solver_status']}). Keeping previous valid route."
                                    )
                                    sh.updated_at = pub_now
                            self._log_event(
                                session,
                                dispatch.id,
                                f"Replan did not replace valid routes ({result['solver_status']} · {body.reason})",
                                kind="issue",
                            )
                            self._bump_state(session, dispatch, ops=blocked_any)
                            if not failed_outcome and result["served_count"] < len(replan_orders) and not body.allow_partial:
                                raise HTTPException(
                                    409,
                                    f"Replacement route would drop {len(replan_orders) - result['served_count']} stop(s); keeping existing assignments unless allow_partial=true.",
                                )
                        else:
                            # Validated acceptable replacement: publish atomically
                            old_visits = session.scalars(
                                select(ParkingVisit).where(
                                    ParkingVisit.dispatch_id == dispatch.id,
                                    ParkingVisit.driver_id.in_(replanned_ids),
                                    ParkingVisit.status.in_(["PLANNED", "ACTIVE"]),
                                )
                            ).all()
                            old_visit_ids = [v.id for v in old_visits]
                            old_res = (
                                session.scalars(
                                    select(ParkingReservation).where(
                                        ParkingReservation.visit_id.in_(old_visit_ids),
                                        ParkingReservation.status.in_(["Reserved", "Approaching"]),
                                    )
                                ).all()
                                if old_visit_ids
                                else []
                            )
                            ignored_res_ids = {r.id for r in old_res}

                            polys = result.get("volatile_polylines", {})
                            new_visits: list[ParkingVisit] = []
                            inserted_res: list[ParkingReservation] = []
                            for plan in result["driver_plans"]:
                                drv_id = plan["driver_id"]
                                veh_id = plan["vehicle_id"]
                                sh = cur_shifts.get(drv_id)
                                if sh is None:
                                    sh = DriverShift(
                                        id=uuid4().hex,
                                        dispatch_id=dispatch.id,
                                        driver_id=drv_id,
                                        vehicle_id=veh_id,
                                        phase="OFF_SHIFT",
                                        route_version=dispatch.route_version,
                                        revision=0,
                                        updated_at=pub_now,
                                    )
                                    session.add(sh)
                                    cur_shifts[drv_id] = sh

                                prev_bay = None
                                old_cur_visit = session.get(ParkingVisit, sh.current_visit_id) if sh.current_visit_id else None
                                if old_cur_visit:
                                    prev_bay = old_cur_visit.bay_id

                                new_first_vid = None
                                for v in plan["visits"]:
                                    vid = uuid4().hex
                                    if new_first_vid is None:
                                        new_first_vid = vid
                                    pv = ParkingVisit(
                                        id=vid,
                                        dispatch_id=dispatch.id,
                                        driver_id=drv_id,
                                        vehicle_id=veh_id,
                                        bay_id=v["bay_id"],
                                        bay_name=v["bay_name"],
                                        visit_order=v["visit_order"],
                                        lane_index=v["lane_index"],
                                        stop_ids_json=json.dumps(v["stop_ids"]),
                                        arrival_time=v["arrival_time"],
                                        start_time=v["start_time"],
                                        end_time=v["end_time"],
                                        drive_seconds=v["drive_seconds"],
                                        drive_meters=v["drive_meters"],
                                        search_seconds=v["search_seconds"],
                                        wait_seconds=v["wait_seconds"],
                                        walk_seconds=v["walk_seconds"],
                                        walk_meters=v["walk_meters"],
                                        service_seconds=v["service_seconds"],
                                        disruption_seconds=v["disruption_seconds"],
                                        total_cost_seconds=v["total_cost_seconds"],
                                        status="PLANNED",
                                        reason=v["reason"],
                                        legs_json=json.dumps(v["legs"]),
                                    )
                                    new_visits.append(pv)
                                    pr = ParkingReservation(
                                        id=uuid4().hex,
                                        dispatch_id=dispatch.id,
                                        driver_id=drv_id,
                                        vehicle_id=veh_id,
                                        bay_id=v["bay_id"],
                                        visit_id=vid,
                                        lane_index=v["lane_index"],
                                        estimated_arrival=v["arrival_time"],
                                        reserved_start=v["start_time"],
                                        reserved_end=v["end_time"],
                                        status="Reserved",
                                        revision=1,
                                        updated_at=pub_now,
                                    )
                                    inserted_res.append(pr)
                                    poly_pair = polys.get((drv_id, v["visit_order"]))
                                    if poly_pair:
                                        pending_polys[(dispatch.id, drv_id, vid)] = poly_pair

                                    for seq_pos, sid in enumerate(v["stop_ids"]):
                                        order = session.scalars(
                                            select(DeliveryOrder).where(
                                                DeliveryOrder.dispatch_id == dispatch.id,
                                                DeliveryOrder.delivery_id == sid,
                                            )
                                        ).first()
                                        if order:
                                            order.status = "ASSIGNED"
                                            order.custody_state = (
                                                "LOADED_IN_VEHICLE"
                                                if sh.started_at is not None
                                                else "ASSIGNED_UNSTARTED"
                                            )
                                            order.assigned_driver_id = drv_id
                                            if not order.original_driver_id:
                                                order.original_driver_id = drv_id
                                            order.assigned_bay_id = v["bay_id"]
                                            order.visit_id = vid
                                            order.sequence_index = seq_pos
                                            order.estimated_arrival = v["stop_etas"].get(sid, v["start_time"])
                                            order.unassigned_reason = None
                                            order.updated_at = pub_now

                                sh.route_version += 1
                                sh.current_visit_id = new_first_vid
                                if new_first_vid is None:
                                    if sh.phase not in ("OFF_SHIFT", "FINISHED", "ALL_RESOLVED"):
                                        sh.phase = "BLOCKED"
                                        sh.error_message = "No feasible parking route available. Contact dispatch."
                                else:
                                    sh.error_message = ""
                                    if prev_bay and prev_bay != plan["visits"][0]["bay_id"]:
                                        sh.previous_bay_id = prev_bay
                                    if sh.phase == "ALL_RESOLVED":
                                        sh.phase = "ROUTE_ASSIGNED" if sh.started_at else "OFF_SHIFT"
                                    if sh.phase in ("BLOCKED", "DRIVING", "ARRIVED"):
                                        sh.phase = "ROUTE_ASSIGNED"
                                sh.updated_at = pub_now

                            # Validate full lane capacity BEFORE cancelling/inserting
                            self._assert_lane_capacity_commit(
                                session, dispatch.id, inserted_res, ignored_res_ids, bay_map, pub_now
                            )
                            for v in old_visits:
                                v.status = "CANCELLED"
                            for r in old_res:
                                r.status = "Released"
                                r.revision += 1
                                r.updated_at = pub_now
                            for pv in new_visits:
                                session.add(pv)
                            for pr in inserted_res:
                                session.add(pr)

                            for u in result["unassigned_deliveries"]:
                                order = session.scalars(
                                    select(DeliveryOrder).where(
                                        DeliveryOrder.dispatch_id == dispatch.id,
                                        DeliveryOrder.delivery_id == u["delivery_id"],
                                    )
                                ).first()
                                if order:
                                    order.status = "UNASSIGNED"
                                    order.custody_state = "UNASSIGNED"
                                    order.assigned_driver_id = None
                                    order.assigned_bay_id = None
                                    order.visit_id = None
                                    order.unassigned_reason = u["reason"]
                                    order.updated_at = pub_now

                            self._log_event(
                                session,
                                dispatch.id,
                                f"Replanned {', '.join(replanned_ids)} ({body.reason})",
                                kind="replan",
                            )
                            self._bump_state(session, dispatch, ops=True)
                # Only update volatile polylines AFTER DB transaction commits cleanly!
                if pending_polys:
                    self.volatile_polylines.update(pending_polys)
        return self.get_admin_snapshot()

    def check_reservation_overruns(self, current_time: float | None = None) -> dict[str, Any]:
        now = time.time() if current_time is None else float(current_time)
        affected_drivers: list[str] = []
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    occupied = session.scalars(
                        select(ParkingReservation).where(
                            ParkingReservation.dispatch_id == dispatch.id,
                            ParkingReservation.status == "Occupied",
                        )
                    ).all()
                    for occ in occupied:
                        if now > occ.reserved_end:
                            if not occ.overrun_flagged:
                                occ.overrun_flagged = True
                                occ.revision += 1
                                occ.updated_at = now
                                self._log_event(
                                    session,
                                    dispatch.id,
                                    f"Parking duration overrun at {occ.bay_id} by {occ.driver_id}",
                                    kind="overrun",
                                    driver_id=occ.driver_id,
                                    bay_id=occ.bay_id,
                                )
                            # Check future reservations on the same bay & lane that now overlap!
                            future = session.scalars(
                                select(ParkingReservation).where(
                                    ParkingReservation.dispatch_id == dispatch.id,
                                    ParkingReservation.bay_id == occ.bay_id,
                                    ParkingReservation.lane_index == occ.lane_index,
                                    ParkingReservation.status.in_(["Reserved", "Approaching"]),
                                    ParkingReservation.reserved_start < now + 120,
                                )
                            ).all()
                            for fr in future:
                                fr.status = "Released"
                                fr.revision += 1
                                fr.updated_at = now
                                if fr.driver_id not in affected_drivers:
                                    affected_drivers.append(fr.driver_id)
                    if affected_drivers or occupied:
                        self._bump_state(session, dispatch)
        if affected_drivers:
            return self.replan(
                ReplanRequest(
                    driver_ids=affected_drivers,
                    reason="Parking occupancy overrun impacted upcoming reservation",
                )
            )
        return self.get_admin_snapshot()

    def resolve_issue(self, event_id: str, body: IssueResolveRequest) -> dict[str, Any]:
        replan_driver = None
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    ev = session.get(ActivityEvent, event_id)
                    if ev is None:
                        raise HTTPException(404, "Issue event not found.")
                    if ev.resolved:
                        raise HTTPException(409, "Issue already resolved.")
                    ev.resolved = True
                    dispatch = self._get_or_create_current_dispatch(session)
                    if body.clear_exclusion and ev.driver_id and ev.bay_id:
                        sh = session.scalars(
                            select(DriverShift).where(
                                DriverShift.dispatch_id == dispatch.id,
                                DriverShift.driver_id == ev.driver_id,
                            )
                        ).first()
                        if sh:
                            excl = json.loads(sh.excluded_bays_json or "{}")
                            excl.pop(ev.bay_id, None)
                            sh.excluded_bays_json = json.dumps(excl)
                            if body.replan and not sh.parked_bay_id:
                                replan_driver = ev.driver_id
                    self._log_event(
                        session,
                        dispatch.id,
                        f"Dispatcher acknowledged · {ev.message}",
                        driver_id=ev.driver_id,
                        bay_id=ev.bay_id,
                        note=body.note,
                    )
                    self._bump_state(session, dispatch)
        if replan_driver:
            return self.replan(ReplanRequest(driver_ids=[replan_driver], reason="Cleared bay exclusion"))
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Demo Dataset & Dispatch Lifecycle
    # ------------------------------------------------------------------
    def load_demo_fleet(self, body: DemoLoadRequest) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    has_orders = session.query(DeliveryOrder).filter(
                        DeliveryOrder.dispatch_id == dispatch.id
                    ).count() > 0
                    if (dispatch.status in ("CONFIRMED", "ACTIVE") or has_orders) and not body.confirm_replace:
                        raise HTTPException(
                            409,
                            "Active fleet or staged orders exist. Confirm replacement before loading demonstration data.",
                        )
                    # Close current active dispatch cleanly without erasing past completed earnings/history
                    if dispatch.status != "DRAFT":
                        dispatch.status = "CANCELLED"
                        dispatch.completed_at = now
                        old_sess = session.scalars(
                            select(DriverSession).where(
                                DriverSession.dispatch_id == dispatch.id,
                                DriverSession.revoked_at.is_(None),
                            )
                        ).all()
                        for s_row in old_sess:
                            s_row.revoked_at = now
                        dispatch = FleetDispatch(
                            id=f"demo-{uuid4().hex[:10]}",
                            name="Rushikonda Demo Fleet",
                            status="DRAFT",
                            strategy="BALANCED",
                            depot_name=DEMO_DEPOT["name"],
                            depot_lat=DEMO_DEPOT["latitude"],
                            depot_lng=DEMO_DEPOT["longitude"],
                            earning_rate_paise=DEMO_EARNING_RATE_PAISE,
                            # Polling clients discard older snapshots across dispatch changes.
                            state_version=dispatch.state_version + 1,
                            route_version=1,
                            created_at=now,
                        )
                        session.add(dispatch)
                        session.flush()
                    else:
                        # Clear staged orders in current draft
                        for old in session.scalars(
                            select(DeliveryOrder).where(DeliveryOrder.dispatch_id == dispatch.id)
                        ).all():
                            session.delete(old)
                        session.flush()
                        dispatch.name = "Rushikonda Demo Fleet"
                        dispatch.strategy = "BALANCED"
                        dispatch.depot_name = DEMO_DEPOT["name"]
                        dispatch.depot_lat = DEMO_DEPOT["latitude"]
                        dispatch.depot_lng = DEMO_DEPOT["longitude"]
                        dispatch.earning_rate_paise = DEMO_EARNING_RATE_PAISE

                    settings = session.get(FleetSettings, 1)
                    if settings:
                        settings.depot_name = DEMO_DEPOT["name"]
                        settings.depot_lat = DEMO_DEPOT["latitude"]
                        settings.depot_lng = DEMO_DEPOT["longitude"]
                        settings.earning_rate_paise = DEMO_EARNING_RATE_PAISE
                        settings.default_strategy = "BALANCED"
                        settings.updated_at = now

                    for d in DEMO_DRIVERS:
                        veh = session.get(FleetVehicle, d["vehicle_id"])
                        if veh is None:
                            veh = FleetVehicle(id=d["vehicle_id"], created_at=now)
                            session.add(veh)
                        veh.vehicle_type = d["vehicle_type"]
                        veh.payload_kg = d["payload_kg"]
                        veh.updated_at = now

                        drv = session.get(FleetDriver, d["id"])
                        if drv is None:
                            drv = FleetDriver(id=d["id"], vehicle_id=d["vehicle_id"], created_at=now)
                            session.add(drv)
                        elif drv.operational_status == "ARCHIVED":
                            placeholder = drv.vehicle_id
                            session.flush()
                            drv.vehicle_id = d["vehicle_id"]
                            session.flush()
                            session.execute(delete(FleetVehicle).where(FleetVehicle.id == placeholder))
                        drv.name = d["name"]
                        drv.carry_kg = d["carry_kg"]
                        drv.max_packages = d["max_packages"]
                        drv.max_walk_m = d["max_walk_m"]
                        drv.available = True
                        drv.color = d["color"]
                        drv.operational_status = "READY"
                        drv.updated_at = now

                    for b in DEMO_BAYS:
                        bay = session.get(ParkingBay, b["id"])
                        if bay is None:
                            bay = ParkingBay(id=b["id"])
                            session.add(bay)
                        for k, v in b.items():
                            if k != "id":
                                setattr(bay, k, v)
                        bay.observed_at = now
                        bay.reporter = "Demo Seed"
                        bay.updated_at = now

                    for o in DEMO_DELIVERIES:
                        session.add(
                            DeliveryOrder(
                                uid=uuid4().hex,
                                dispatch_id=dispatch.id,
                                delivery_id=o["delivery_id"],
                                label=o["label"],
                                latitude=o["latitude"],
                                longitude=o["longitude"],
                                package_count=o["package_count"],
                                weight_kg=o["weight_kg"],
                                service_seconds=o["service_seconds"],
                                instructions=o["instructions"],
                                priority=o["priority"],
                                status="PENDING",
                                created_at=now,
                                updated_at=now,
                            )
                        )
                    self._log_event(
                        session,
                        dispatch.id,
                        "Loaded Rushikonda demonstration fleet (3 drivers, 15 stops, 5 fictional bays)",
                        kind="demo",
                    )
                    self._bump_state(session, dispatch)
        return self.get_admin_snapshot()

    def _archive_registry(self, session, dispatch, now):
        # Keep the original driver keys referenced by historical shifts and earnings.
        # A reserved vehicle namespace frees real plates for any new driver.
        drivers = session.scalars(select(FleetDriver).where(FleetDriver.operational_status != "ARCHIVED")).all()
        def record(row):
            return {col.name: getattr(row, col.name) for col in row.__table__.columns}

        registry = {
            "drivers": [record(d) for d in drivers],
            "vehicles": [record(session.get(FleetVehicle, d.vehicle_id)) for d in drivers],
            "bays": [record(b) for b in session.scalars(select(ParkingBay))],
            "observations": [record(o) for o in session.scalars(select(ParkingObservation))],
            "settings": record(session.get(FleetSettings, 1)),
        }
        session.add(DemoArchive(dispatch_id=dispatch.id, reset_at=now, registry_json=json.dumps(registry)))
        session.execute(delete(ParkingObservation))
        session.execute(delete(ParkingBay))
        for model in (DriverSession, PairingInvitation):
            session.execute(update(model).where(model.revoked_at.is_(None)).values(revoked_at=now))
        for driver in drivers:
            placeholder = ":" + uuid4().hex[:31]
            session.add(FleetVehicle(id=placeholder, vehicle_type="Archived"))
            session.flush()
            driver.vehicle_id = placeholder
            driver.available = False
            driver.operational_status = "ARCHIVED"
            driver.updated_at = now
        session.flush()
        session.execute(delete(FleetVehicle).where(~FleetVehicle.id.startswith(":")))
        session.execute(delete(FleetSettings).where(FleetSettings.id == 1))
        session.add(FleetSettings(id=1, updated_at=now))
        session.flush()

    def complete_dispatch(self, *, reset_id=None, save_simulation=None) -> dict[str, Any]:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    dispatch = self._get_or_create_current_dispatch(session)
                    if reset_id is not None:
                        if dispatch.id != reset_id:
                            raise HTTPException(409, "Dispatch changed. Review the current workspace and try again.")
                        self._archive_registry(session, dispatch, now)
                        save_simulation(session.connection())
                    dispatch.status = "CANCELLED" if reset_id else "COMPLETED"
                    dispatch.completed_at = now
                    for sh in session.scalars(
                        select(DriverShift).where(DriverShift.dispatch_id == dispatch.id)
                    ).all():
                        if not sh.ended_at:
                            sh.ended_at = now
                            sh.phase = "FINISHED"
                            sh.updated_at = now
                    for r in session.scalars(
                        select(ParkingReservation).where(
                            ParkingReservation.dispatch_id == dispatch.id,
                            ParkingReservation.status.in_(["Reserved", "Approaching", "Occupied"]),
                        )
                    ).all():
                        r.status = "Completed" if r.status == "Occupied" else "Cancelled"
                        r.revision += 1
                        r.updated_at = now
                    for s_row in session.scalars(
                        select(DriverSession).where(
                            DriverSession.dispatch_id == dispatch.id,
                            DriverSession.revoked_at.is_(None),
                        )
                    ).all():
                        s_row.revoked_at = now
                    self._log_event(session, dispatch.id, "Demo workspace reset" if reset_id else "Fleet dispatch completed")
                    self._bump_state(session, dispatch)
                    # Prepare fresh draft for next run while preserving historical earnings in DB
                    settings = session.get(FleetSettings, 1)
                    session.add(
                        FleetDispatch(
                            id=f"disp-{uuid4().hex[:12]}",
                            name="Fleet Dispatch",
                            status="DRAFT",
                            strategy=settings.default_strategy if settings else "BALANCED",
                            depot_name=settings.depot_name if settings else DEMO_DEPOT["name"],
                            depot_lat=settings.depot_lat if settings else DEMO_DEPOT["latitude"],
                            depot_lng=settings.depot_lng if settings else DEMO_DEPOT["longitude"],
                            earning_rate_paise=settings.earning_rate_paise if settings else DEFAULT_EARNING_RATE_PAISE,
                            state_version=dispatch.state_version + 1,
                            route_version=1,
                            created_at=now,
                        )
                    )
            # Invalidate access only after a successful database commit.
            for cache in (self.volatile_locations, self.volatile_polylines, self.last_replan_time):
                for key in list(cache):
                    if reset_id or key[0] == dispatch.id:
                        cache.pop(key, None)
            if reset_id:
                self.pending_previews.clear()
                self.handoff_proposals.clear()
                self.opt_cooldown_cache.clear()
        return self.get_admin_snapshot()

    # ------------------------------------------------------------------
    # Multi-Driver Mobile Endpoints (Bridge for /api/driver/live/*)
    # ------------------------------------------------------------------
    def _auth_driver_session(self, session, request: Request) -> DriverSession | None:
        raw_token = _extract_driver_token(request)
        if not raw_token:
            return None
        sess = session.scalars(
            select(DriverSession).where(DriverSession.token_hash == digest(raw_token))
        ).first()
        return sess

    def try_pair(self, body, request: Request, response: Response) -> dict[str, Any] | None:
        now = time.time()
        tok_hash = digest(body.token)
        err_status: int | None = None
        err_msg = ""
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    inv = session.scalars(
                        select(PairingInvitation).where(PairingInvitation.token_hash == tok_hash)
                    ).first()
                    is_qr = inv is not None
                    if inv is None:
                        inv = session.scalars(
                            select(PairingInvitation).where(
                                PairingInvitation.code_hash == tok_hash,
                                PairingInvitation.consumed_at.is_(None),
                                PairingInvitation.revoked_at.is_(None),
                            )
                        ).first()
                    if inv is None:
                        open_invs = session.scalars(
                            select(PairingInvitation).where(
                                PairingInvitation.consumed_at.is_(None),
                                PairingInvitation.revoked_at.is_(None),
                                PairingInvitation.expires_at > now,
                            )
                        ).all()
                        if open_invs and body.token.isdigit():
                            if len(open_invs) == 1:
                                inv_only = open_invs[0]
                                if inv_only.attempts >= 5:
                                    err_status, err_msg = 429, "Too many attempts. Scan the QR or request a new code."
                                else:
                                    inv_only.attempts += 1
                                    err_status, err_msg = 401, "Invalid code. Check the six digits or request a new code."
                            else:
                                did = open_invs[0].dispatch_id
                                fails = self.numeric_pair_failures.get(did, 0) + 1
                                self.numeric_pair_failures[did] = fails
                                if fails > 5:
                                    err_status, err_msg = 429, "Too many attempts. Scan the QR or request a new code."
                                else:
                                    err_status, err_msg = 401, "Invalid code. Check the six digits or request a new code."
                        else:
                            return None
                    elif inv.revoked_at is not None or inv.consumed_at is not None or inv.expires_at <= now:
                        err_status, err_msg = 401, "Invalid or expired code. Ask dispatch for a new one."
                    elif not is_qr and (
                        inv.attempts >= 5
                        or self.numeric_pair_failures.get(inv.dispatch_id, 0) >= 5
                    ):
                        err_status, err_msg = 429, "Too many attempts. Scan the QR or request a new code."
                    else:
                        if not is_qr:
                            self.numeric_pair_failures[inv.dispatch_id] = 0
                        # Success! Revoke only this driver's prior session (never other drivers!)
                        old_sessions = session.scalars(
                            select(DriverSession).where(
                                DriverSession.dispatch_id == inv.dispatch_id,
                                DriverSession.driver_id == inv.driver_id,
                                DriverSession.revoked_at.is_(None),
                            )
                        ).all()
                        for osess in old_sessions:
                            osess.revoked_at = now
                        inv.consumed_at = now
                        drv = session.get(FleetDriver, inv.driver_id)
                        dispatch = session.get(FleetDispatch, inv.dispatch_id)
                        raw_sess = secrets.token_urlsafe(32)
                        session.add(
                            DriverSession(
                                id=uuid4().hex,
                                token_hash=digest(raw_sess),
                                dispatch_id=inv.dispatch_id,
                                driver_id=inv.driver_id,
                                vehicle_id=drv.vehicle_id if drv else "",
                                expires_at=now + 43200,
                                last_contact_at=now,
                                created_at=now,
                            )
                        )
                        self.volatile_locations.pop((inv.dispatch_id, inv.driver_id), None)
                        self._log_event(
                            session,
                            inv.dispatch_id,
                            f"Driver {inv.driver_id} connected",
                            driver_id=inv.driver_id,
                            vehicle_id=drv.vehicle_id if drv else None,
                        )
                        if dispatch:
                            self._bump_state(session, dispatch)

                        if request.headers.get("x-parkroute-session") == "cookie":
                            response.set_cookie(
                                COOKIE,
                                raw_sess,
                                max_age=43200,
                                httponly=True,
                                secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
                                samesite="strict",
                                path="/api/driver",
                            )
                            return {"connected": True, "driver_id": inv.driver_id}
                        return {"token": raw_sess, "driver_id": inv.driver_id}
        if err_status is not None:
            raise HTTPException(err_status, err_msg)
        return None

    def _driver_view(self, session, dispatch: FleetDispatch, driver_id: str, now: float) -> dict[str, Any]:
        drv = session.get(FleetDriver, driver_id)
        veh = session.get(FleetVehicle, drv.vehicle_id) if drv else None
        sh = session.scalars(
            select(DriverShift).where(
                DriverShift.dispatch_id == dispatch.id,
                DriverShift.driver_id == driver_id,
            )
        ).first()
        visits = session.scalars(
            select(ParkingVisit)
            .where(
                ParkingVisit.dispatch_id == dispatch.id,
                ParkingVisit.driver_id == driver_id,
                ParkingVisit.status != "CANCELLED",
            )
            .order_by(ParkingVisit.visit_order)
        ).all()
        orders = session.scalars(
            select(DeliveryOrder)
            .where(
                DeliveryOrder.dispatch_id == dispatch.id,
                DeliveryOrder.assigned_driver_id == driver_id,
            )
            .order_by(DeliveryOrder.sequence_index)
        ).all()
        order_map = {o.delivery_id: o for o in orders}
        res_map = {
            r.visit_id: r
            for r in session.scalars(
                select(ParkingReservation).where(
                    ParkingReservation.dispatch_id == dispatch.id,
                    ParkingReservation.driver_id == driver_id,
                )
            ).all()
        }
        bays = {b.id: b for b in session.scalars(select(ParkingBay)).all()}
        earnings = session.scalars(
            select(EarningsEntry)
            .where(
                EarningsEntry.dispatch_id == dispatch.id,
                EarningsEntry.driver_id == driver_id,
            )
            .order_by(EarningsEntry.created_at.desc())
        ).all()
        events = session.scalars(
            select(ActivityEvent)
            .where(
                ActivityEvent.dispatch_id == dispatch.id,
                ActivityEvent.driver_id == driver_id,
            )
            .order_by(ActivityEvent.created_at.desc())
            .limit(40)
        ).all()

        cur_visit = next(
            (v for v in visits if sh and v.id == sh.current_visit_id),
            next((v for v in visits if v.status in ("PLANNED", "ACTIVE", "PARKED")), None),
        )
        cur_stops_ids = json.loads(cur_visit.stop_ids_json) if cur_visit else []
        results_map = {
            o.delivery_id: ("Completed" if o.status == "COMPLETED" else "Failed")
            for o in orders
            if o.status in ("COMPLETED", "FAILED")
        }
        current_stop_id = next(
            (sid for sid in cur_stops_ids if sid not in results_map),
            None,
        )
        cur_res = res_map.get(cur_visit.id) if cur_visit else None
        cur_bay_id = cur_visit.bay_id if cur_visit else None

        # Build backward-compatible Live assignment + plan fields for current visit
        assignment = {
            "vehicle": drv.vehicle_id if drv else "",
            "kg": drv.carry_kg if drv else 15.0,
            "packages": drv.max_packages if drv else 6,
            "meters": drv.max_walk_m if drv else 800,
            "payload": veh.payload_kg if veh else 250.0,
            "stops": [
                {
                    "id": order_map[sid].delivery_id,
                    "label": order_map[sid].label,
                    "latitude": order_map[sid].latitude,
                    "longitude": order_map[sid].longitude,
                    "count": order_map[sid].package_count,
                    "weight": order_map[sid].weight_kg,
                    "service": order_map[sid].service_seconds,
                    "instructions": order_map[sid].instructions,
                }
                for sid in cur_stops_ids
                if sid in order_map
            ],
        }
        plan = None
        if cur_visit:
            polys = self.volatile_polylines.get((dispatch.id, driver_id, cur_visit.id), {})
            legs = json.loads(cur_visit.legs_json)
            plan = {
                "bay": cur_visit.bay_id,
                "name": cur_visit.bay_name,
                "reason": cur_visit.reason,
                "road": {
                    "meters": cur_visit.drive_meters,
                    "seconds": cur_visit.drive_seconds,
                    "static": cur_visit.drive_seconds,
                    "polyline": polys.get("road_polyline", ""),
                    "legs": [{"meters": cur_visit.drive_meters, "seconds": cur_visit.drive_seconds}],
                },
                "foot": {
                    "meters": cur_visit.walk_meters,
                    "seconds": cur_visit.walk_seconds,
                    "static": cur_visit.walk_seconds,
                    "polyline": polys.get("foot_polyline", ""),
                    "legs": legs,
                },
                "arrival": cur_visit.arrival_time,
                "start": cur_visit.start_time,
                "end": cur_visit.end_time,
                "drive": cur_visit.drive_seconds,
                "search": cur_visit.search_seconds,
                "wait": cur_visit.wait_seconds,
                "walking": cur_visit.walk_seconds,
                "service": cur_visit.service_seconds,
                "failure": cur_visit.disruption_seconds,
                "total": cur_visit.total_cost_seconds,
                "source": "ParkRoute Fleet Optimizer",
                "evaluated": dispatch.confirmed_at or now,
                "count": len(cur_stops_ids),
                "alternative": None,
            }

        visible_bays = []
        relevant_bay_ids = {v.bay_id for v in visits}
        if sh and sh.previous_bay_id:
            relevant_bay_ids.add(sh.previous_bay_id)
        for bid in relevant_bay_ids:
            b = bays.get(bid)
            if b:
                bd = _bay_dict(b, now)
                bd["reserved"] = bid == cur_bay_id
                visible_bays.append(bd)

        rate = dispatch.earning_rate_paise
        earned_p = sum(e.amount_paise for e in earnings)
        completed_cnt = sum(1 for o in orders if o.status == "COMPLETED")
        failed_cnt = sum(1 for o in orders if o.status == "FAILED")
        pending_cnt = sum(1 for o in orders if o.status in ("ASSIGNED", "IN_PROGRESS", "PENDING"))
        orig_cnt = sh.original_assigned_count if sh and sh.original_assigned_count else len(orders)

        return {
            "fleet_mode": True,
            "driver_id": driver_id,
            "driver_name": drv.name if drv else driver_id,
            "vehicle_id": drv.vehicle_id if drv else "",
            "vehicle_type": veh.vehicle_type if veh else "",
            "color": drv.color if drv else "#2563EB",
            "assignment": assignment,
            "bays": visible_bays,
            "phase": sh.phase if sh else "OFF_SHIFT",
            "state_version": dispatch.state_version,
            "revision": sh.revision if sh else 0,
            "route_version": sh.route_version if sh else 1,
            "previous": sh.previous_bay_id if sh else None,
            "current": current_stop_id,
            "parked": sh.parked_bay_id if sh else None,
            "reservation": cur_bay_id,
            "reservation_status": cur_res.status if cur_res else None,
            "location": self.volatile_locations.get((dispatch.id, driver_id)),
            "error": sh.error_message if sh else "",
            "started": sh.started_at if sh else None,
            "ended": sh.ended_at if sh else None,
            "configured": bool(getattr(self._provider(), "key", "")),
            "updated": sh.updated_at if sh else now,
            "results": results_map,
            "plan": plan,
            "visits": [
                {
                    "id": v.id,
                    "bay_id": v.bay_id,
                    "bay_name": v.bay_name,
                    "visit_order": v.visit_order,
                    "lane_index": v.lane_index,
                    "stop_ids": json.loads(v.stop_ids_json),
                    "arrival_time": v.arrival_time,
                    "start_time": v.start_time,
                    "end_time": v.end_time,
                    "walk_meters": v.walk_meters,
                    "drive_meters": v.drive_meters,
                    "status": v.status,
                }
                for v in visits
            ],
            "all_deliveries": [
                {
                    "delivery_id": o.delivery_id,
                    "label": o.label,
                    "latitude": o.latitude,
                    "longitude": o.longitude,
                    "package_count": o.package_count,
                    "weight_kg": o.weight_kg,
                    "service_seconds": o.service_seconds,
                    "instructions": o.instructions,
                    "priority": o.priority,
                    "status": o.status,
                    "assigned_bay_id": o.assigned_bay_id,
                    "visit_id": o.visit_id,
                    "estimated_arrival": o.estimated_arrival,
                    "completed_at": o.completed_at,
                }
                for o in orders
            ],
            "earnings": {
                "label": "Demonstration Earnings (Non-payroll)",
                "rate_paise": rate,
                "earned_paise": earned_p,
                "remaining_paise": pending_cnt * rate,
                "max_achievable_paise": earned_p + pending_cnt * rate,
                "original_projected_paise": orig_cnt * rate,
                "completed_stops": completed_cnt,
                "failed_stops": failed_cnt,
                "pending_stops": pending_cnt,
                "transactions": [
                    {
                        "id": e.id,
                        "delivery_id": e.delivery_id,
                        "amount_paise": e.amount_paise,
                        "rate_paise": e.rate_paise,
                        "ist_date": e.ist_date,
                        "created_at": e.created_at,
                    }
                    for e in earnings
                ],
            },
            "events": [
                {
                    "id": ev.id,
                    "bay": ev.bay_id,
                    "kind": ev.kind,
                    "time": ev.created_at,
                    "message": ev.message,
                    "note": ev.note,
                    "resolved": ev.resolved,
                }
                for ev in events
            ],
        }

    def try_me(self, request: Request, since: int = -1) -> dict[str, Any] | None:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    sess = self._auth_driver_session(session, request)
                    if sess is None:
                        return None
                    check(
                        sess.revoked_at is None and sess.expires_at > now,
                        "Live session expired. Pair again.",
                        401,
                    )
                    dispatch = session.get(FleetDispatch, sess.dispatch_id)
                    if dispatch is None:
                        raise HTTPException(401, "Dispatch no longer active.")
                    if now - sess.last_contact_at > 10:
                        sess.last_contact_at = now
                    if since == dispatch.state_version:
                        return {"state_version": since}
                    return self._driver_view(session, dispatch, sess.driver_id, now)

    def try_locate(self, request: Request, body) -> dict[str, Any] | None:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    sess = self._auth_driver_session(session, request)
                    if sess is None:
                        return None
                    check(
                        sess.revoked_at is None and sess.expires_at > now,
                        "Live session expired. Pair again.",
                        401,
                    )
                    dispatch = session.get(FleetDispatch, sess.dispatch_id)
                    sh = session.scalars(
                        select(DriverShift).where(
                            DriverShift.dispatch_id == sess.dispatch_id,
                            DriverShift.driver_id == sess.driver_id,
                        )
                    ).first()
                    check(
                        dispatch is not None
                        and sh is not None
                        and sh.started_at
                        and not sh.ended_at
                        and body.route_version == sh.route_version
                    )
                    check(body.source == "MANUAL" or body.accuracy is not None, "Missing accuracy", 422)
                    prev_loc = self.volatile_locations.get((sess.dispatch_id, sess.driver_id))
                    check(
                        -5 <= now - body.timestamp <= 90
                        and (not prev_loc or body.timestamp > prev_loc["timestamp"]),
                        "Old or invalid observation. Check phone clock.",
                    )
                    self.volatile_locations[(sess.dispatch_id, sess.driver_id)] = body.model_dump()
                    sess.last_contact_at = now
                    self._bump_state(session, dispatch, ops=False)
                    return self._driver_view(session, dispatch, sess.driver_id, now)

    def try_stop_locate(self, request: Request) -> dict[str, Any] | None:
        now = time.time()
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    sess = self._auth_driver_session(session, request)
                    if sess is None:
                        return None
                    check(
                        sess.revoked_at is None and sess.expires_at > now,
                        "Live session expired. Pair again.",
                        401,
                    )
                    dispatch = session.get(FleetDispatch, sess.dispatch_id)
                    self.volatile_locations.pop((sess.dispatch_id, sess.driver_id), None)
                    self._bump_state(session, dispatch, ops=False)
                    return self._driver_view(session, dispatch, sess.driver_id, now)

    def try_action(self, request: Request, c, response: Response) -> dict[str, Any] | None:
        now = time.time()
        replan_needed = False
        replan_driver_id = None
        with self.lock:
            with self.SessionFactory() as session:
                with session.begin():
                    sess = self._auth_driver_session(session, request)
                    if sess is None:
                        return None
                    check(
                        sess.revoked_at is None and sess.expires_at > now,
                        "Live session expired. Pair again.",
                        401,
                    )
                    dispatch = session.get(FleetDispatch, sess.dispatch_id)
                    sh = session.scalars(
                        select(DriverShift).where(
                            DriverShift.dispatch_id == sess.dispatch_id,
                            DriverShift.driver_id == sess.driver_id,
                        )
                    ).first()
                    check(dispatch is not None and sh is not None)
                    drv = session.get(FleetDriver, sess.driver_id)

                    # Idempotency check (persisted in SQLite so replays/restarts cannot duplicate!)
                    fingerprint = digest(c.model_dump_json())
                    existing_req = session.scalars(
                        select(DriverRequestLog).where(
                            DriverRequestLog.dispatch_id == dispatch.id,
                            DriverRequestLog.driver_id == sess.driver_id,
                            DriverRequestLog.request_id == c.request_id,
                        )
                    ).first()
                    if existing_req is not None:
                        check(existing_req.fingerprint == fingerprint)
                        return self._driver_view(session, dispatch, sess.driver_id, now)

                    check(c.route_version == sh.route_version and c.revision == sh.revision)

                    act = c.action
                    if act == "logout":
                        sess.revoked_at = now
                        self.volatile_locations.pop((dispatch.id, sess.driver_id), None)
                        response.delete_cookie(COOKIE, path="/api/driver")
                        session.add(
                            DriverRequestLog(
                                uid=uuid4().hex,
                                dispatch_id=dispatch.id,
                                driver_id=sess.driver_id,
                                request_id=c.request_id,
                                fingerprint=fingerprint,
                                created_at=now,
                            )
                        )
                        self._log_event(session, dispatch.id, f"Driver {sess.driver_id} signed out", driver_id=sess.driver_id)
                        self._bump_state(session, dispatch)
                        return {"logged_out": True}

                    check(not sh.ended_at and not sh.dropped_out, "Shift has ended or driver is unavailable.")
                    cur_visit = session.get(ParkingVisit, sh.current_visit_id) if sh.current_visit_id else None
                    cur_res = (
                        session.scalars(
                            select(ParkingReservation).where(
                                ParkingReservation.visit_id == cur_visit.id
                            )
                        ).first()
                        if cur_visit
                        else None
                    )
                    cur_stops = json.loads(cur_visit.stop_ids_json) if cur_visit else []
                    orders = {
                        o.delivery_id: o
                        for o in session.scalars(
                            select(DeliveryOrder).where(
                                DeliveryOrder.dispatch_id == dispatch.id,
                                DeliveryOrder.assigned_driver_id == sess.driver_id,
                            )
                        ).all()
                    }
                    cur_item = next(
                        (
                            sid
                            for sid in cur_stops
                            if sid in orders and orders[sid].status not in ("COMPLETED", "FAILED")
                        ),
                        None,
                    )

                    if act == "help":
                        check(
                            sh.phase != "DRIVING"
                            and c.reason
                            in (
                                "Dispatcher assistance",
                                "Assisted handling",
                                "Closer unloading",
                                "Inaccessible entrance",
                                "Oversized package",
                            )
                        )
                        self._log_event(
                            session,
                            dispatch.id,
                            f"{sess.driver_id} · {c.reason} requested",
                            kind="help",
                            driver_id=sess.driver_id,
                            vehicle_id=sh.vehicle_id,
                            bay_id=cur_visit.bay_id if cur_visit else None,
                            note=c.note,
                        )
                    elif act in ("route", "retry"):
                        check(sh.phase in ("SHIFT_STARTED", "BLOCKED", "ROUTE_ASSIGNED"))
                        if sh.phase == "SHIFT_STARTED" and cur_visit is not None:
                            sh.phase = "ROUTE_ASSIGNED"
                            cur_visit.status = "ACTIVE"
                            self._log_event(
                                session,
                                dispatch.id,
                                f"{sess.driver_id} started route to {cur_visit.bay_name}",
                                driver_id=sess.driver_id,
                                bay_id=cur_visit.bay_id,
                            )
                        else:
                            replan_needed = True
                            replan_driver_id = sess.driver_id
                    elif act == "report":
                        check(cur_visit and cur_visit.bay_id == c.target)
                        check(sh.phase in ("ARRIVED", "ROUTE_ASSIGNED") and c.reason in PARKING)
                        excl = json.loads(sh.excluded_bays_json or "{}")
                        excl[cur_visit.bay_id] = now + 900
                        sh.excluded_bays_json = json.dumps(excl)
                        if c.reason == "Bay occupied":
                            bay_obj = session.get(ParkingBay, cur_visit.bay_id)
                            if bay_obj:
                                bay_obj.status = "OCCUPIED_REPORTED"
                                bay_obj.observed_at = now
                                bay_obj.reporter = sh.vehicle_id
                                bay_obj.ttl_minutes = 15
                        if cur_res:
                            cur_res.status = "Blocked"
                            cur_res.revision += 1
                            cur_res.updated_at = now
                        self._log_event(
                            session,
                            dispatch.id,
                            f"{cur_visit.bay_id} · {c.reason} ({sess.driver_id})",
                            kind="parking",
                            driver_id=sess.driver_id,
                            vehicle_id=sh.vehicle_id,
                            bay_id=cur_visit.bay_id,
                            note=c.note,
                        )
                        replan_needed = True
                        replan_driver_id = sess.driver_id
                    elif act in ("complete", "fail"):
                        check(
                            sh.phase == "AT_CUSTOMER"
                            and cur_item
                            and c.target == cur_item
                            and (act == "complete" or c.reason in FAILURE)
                        )
                        order = orders[cur_item]
                        if act == "complete":
                            order.status = "COMPLETED"
                            order.custody_state = "COMPLETED"
                            order.completed_at = now
                            order.updated_at = now
                            ev = self._log_event(
                                session,
                                dispatch.id,
                                f"{cur_item} delivered by {sess.driver_id}",
                                kind="delivery",
                                driver_id=sess.driver_id,
                                vehicle_id=sh.vehicle_id,
                                delivery_id=cur_item,
                                bay_id=cur_visit.bay_id if cur_visit else None,
                                note=c.note,
                            )
                            # Atomic append-only earnings credit inside the SAME DB transaction!
                            existing_earning = session.scalars(
                                select(EarningsEntry).where(
                                    EarningsEntry.dispatch_id == dispatch.id,
                                    EarningsEntry.delivery_id == cur_item,
                                )
                            ).first()
                            if existing_earning is None:
                                session.add(
                                    EarningsEntry(
                                        id=uuid4().hex,
                                        dispatch_id=dispatch.id,
                                        delivery_id=cur_item,
                                        driver_id=sess.driver_id,
                                        vehicle_id=sh.vehicle_id,
                                        amount_paise=dispatch.earning_rate_paise,
                                        rate_paise=dispatch.earning_rate_paise,
                                        source_event_id=ev.id,
                                        ist_date=ist_date_str(now),
                                        created_at=now,
                                    )
                                )
                        else:
                            order.status = "FAILED"
                            order.custody_state = "FAILED"
                            order.failure_reason = c.reason
                            order.updated_at = now
                            self._log_event(
                                session,
                                dispatch.id,
                                f"{cur_item} failed ({c.reason}) · {sess.driver_id}",
                                kind="failure",
                                driver_id=sess.driver_id,
                                vehicle_id=sh.vehicle_id,
                                delivery_id=cur_item,
                                bay_id=cur_visit.bay_id if cur_visit else None,
                                note=c.note,
                            )
                        remaining_in_visit = [
                            sid
                            for sid in cur_stops
                            if sid != cur_item and orders[sid].status not in ("COMPLETED", "FAILED")
                        ]
                        sh.phase = "NEXT" if remaining_in_visit else "RETURN_REQUIRED"
                    else:
                        steps = {
                            "start": ("OFF_SHIFT", "SHIFT_STARTED", "Shift started"),
                            "navigate": ("ROUTE_ASSIGNED", "DRIVING", "Navigation started"),
                            "arrive": ("DRIVING", "ARRIVED", "Arrival reported"),
                            "park": ("ARRIVED", "PARKED", "Parking confirmed"),
                            "packages": ("PARKED", "PACKAGES_READY", "Packages reviewed"),
                            "walk": ("PACKAGES_READY", "WALKING", "Walking started"),
                            "customer": ("WALKING", "AT_CUSTOMER", "At customer"),
                            "next": ("NEXT", "WALKING", "Next delivery"),
                            "return": ("RETURN_REQUIRED", "RETURNING", "Returning to vehicle"),
                            "back": ("RETURNING", "ALL_RESOLVED", "Back at vehicle"),
                            "end": ("ALL_RESOLVED", "FINISHED", "Shift ended"),
                        }
                        check(act in steps and sh.phase == steps[act][0], "Action unavailable at this stage.")
                        if act in ("navigate", "arrive", "park"):
                            check(cur_visit and cur_visit.bay_id == c.target)
                            bay_check = session.get(ParkingBay, cur_visit.bay_id)
                            check(
                                bay_check is not None
                                and bay_check.permitted
                                and _bay_condition(bay_check, now) == "AVAILABLE_REPORTED"
                                and _bay_is_open_at(bay_check, now),
                                "Parking bay is closed, stale, or unavailable. Request replan.",
                            )
                            check(
                                not bay_check.restricted_vehicle
                                or bay_check.restricted_vehicle == sh.vehicle_id,
                                f"Bay {bay_check.id} is restricted to vehicle {bay_check.restricted_vehicle}.",
                            )
                            if cur_res:
                                check(
                                    cur_res.status in ("Reserved", "Approaching"),
                                    "Parking reservation is no longer active.",
                                )
                                check(
                                    now <= cur_res.reserved_end,
                                    "Parking reservation expired before arrival. Replan to reserve a new slot.",
                                )
                        if act == "start":
                            sh.started_at = now
                            if dispatch.status == "CONFIRMED":
                                dispatch.status = "ACTIVE"
                            if drv:
                                drv.operational_status = "ON_SHIFT"
                            for o_row in orders.values():
                                if o_row.status == "ASSIGNED":
                                    o_row.custody_state = "LOADED_IN_VEHICLE"
                                    o_row.updated_at = now
                        if act == "navigate" and cur_res:
                            cur_res.status = "Approaching"
                            cur_res.revision += 1
                            cur_res.updated_at = now
                        if act == "arrive" and cur_res:
                            cur_res.actual_arrival = now
                            cur_res.updated_at = now
                        if act == "park":
                            bay_obj = session.get(ParkingBay, cur_visit.bay_id)
                            check(
                                bay_obj is not None
                                and bay_obj.permitted
                                and _bay_condition(bay_obj, now) == "AVAILABLE_REPORTED"
                                and _bay_is_open_at(bay_obj, now),
                                "Parking report expired or unavailable. Refresh observation.",
                            )
                            intended_occ_s = max(60.0, float(cur_visit.end_time - cur_visit.start_time))
                            intended_end = now + intended_occ_s
                            active_ext_busy = (
                                bay_obj.busy_lanes
                                if (bay_obj.busy_lanes > 0 and bay_obj.busy_until > now)
                                else 0
                            )
                            active_bay_res = session.scalars(
                                select(ParkingReservation).where(
                                    ParkingReservation.dispatch_id == dispatch.id,
                                    ParkingReservation.bay_id == bay_obj.id,
                                    ParkingReservation.status.in_(["Occupied", "Reserved", "Approaching"]),
                                )
                            ).all()
                            occupied_same = [r for r in active_bay_res if r.status == "Occupied"]
                            check(
                                len(occupied_same) + active_ext_busy < bay_obj.capacity
                                and not any(o.lane_index == cur_visit.lane_index for o in occupied_same),
                                "Bay lane currently occupied. Report unavailable parking or wait.",
                            )
                            # Enforce active external lane index occupancy across intended window
                            check(
                                not (
                                    bay_obj.busy_lanes > 0
                                    and bay_obj.busy_until > now
                                    and cur_visit.lane_index < bay_obj.busy_lanes
                                ),
                                "Assigned bay lane is externally occupied.",
                            )
                            # Enforce full intended interval safety against future reservations on the same lane (even if arriving early!)
                            for other_r in active_bay_res:
                                if cur_res and other_r.id == cur_res.id:
                                    continue
                                if other_r.lane_index != cur_visit.lane_index:
                                    continue
                                if other_r.status != "Occupied" and other_r.reserved_end <= now:
                                    continue
                                other_end = (
                                    max(other_r.reserved_end, now + 900)
                                    if other_r.status == "Occupied"
                                    else other_r.reserved_end
                                )
                                check(
                                    intended_end <= other_r.reserved_start or other_end <= now,
                                    f"Intended parking interval conflicts with another reservation on lane {cur_visit.lane_index + 1}.",
                                )
                            sh.parked_bay_id = bay_obj.id
                            cur_visit.status = "PARKED"
                            if cur_res:
                                cur_res.status = "Occupied"
                                cur_res.actual_arrival = cur_res.actual_arrival or now
                                cur_res.revision += 1
                                cur_res.updated_at = now
                            # Mark stops in this visit IN_PROGRESS (walking circuit custody)
                            for sid in cur_stops:
                                if sid in orders and orders[sid].status == "ASSIGNED":
                                    orders[sid].status = "IN_PROGRESS"
                                    orders[sid].custody_state = "IN_WALKING_CIRCUIT"
                                    orders[sid].updated_at = now
                            # Clear road polyline once parked
                            poly_pair = self.volatile_polylines.get((dispatch.id, sess.driver_id, cur_visit.id))
                            if poly_pair:
                                poly_pair["road_polyline"] = ""
                        if act == "customer":
                            for sid in cur_stops:
                                if sid in orders and orders[sid].delivery_id == cur_item and orders[sid].status == "IN_PROGRESS":
                                    orders[sid].custody_state = "AT_CUSTOMER"
                                    orders[sid].updated_at = now
                        if act == "back":
                            sh.parked_bay_id = None
                            if cur_visit:
                                cur_visit.status = "COMPLETED"
                            if cur_res:
                                cur_res.status = "Completed"
                                cur_res.actual_departure = now
                                cur_res.revision += 1
                                cur_res.updated_at = now
                            # Advance to next PLANNED visit if this driver has multiple parking visits!
                            next_visit = session.scalars(
                                select(ParkingVisit)
                                .where(
                                    ParkingVisit.dispatch_id == dispatch.id,
                                    ParkingVisit.driver_id == sess.driver_id,
                                    ParkingVisit.status == "PLANNED",
                                )
                                .order_by(ParkingVisit.visit_order)
                            ).first()
                            if next_visit is not None:
                                sh.current_visit_id = next_visit.id
                                next_visit.status = "ACTIVE"
                                sh.phase = "ROUTE_ASSIGNED"
                            else:
                                sh.current_visit_id = None
                                sh.phase = "ALL_RESOLVED"
                        else:
                            sh.phase = steps[act][1]
                        if act == "end":
                            sh.ended_at = now
                            sess.revoked_at = now
                            if drv:
                                drv.operational_status = "READY"
                            self.volatile_locations.pop((dispatch.id, sess.driver_id), None)
                            response.delete_cookie(COOKIE, path="/api/driver")
                        self._log_event(
                            session,
                            dispatch.id,
                            f"{sess.driver_id} · {steps[act][2]}",
                            driver_id=sess.driver_id,
                            vehicle_id=sh.vehicle_id,
                            bay_id=cur_visit.bay_id if cur_visit else None,
                        )

                    session.add(
                        DriverRequestLog(
                            uid=uuid4().hex,
                            dispatch_id=dispatch.id,
                            driver_id=sess.driver_id,
                            request_id=c.request_id,
                            fingerprint=fingerprint,
                            created_at=now,
                        )
                    )
                    sh.revision += 1
                    sh.updated_at = now
                    sess.last_contact_at = now
                    self._bump_state(session, dispatch)

        if replan_needed and replan_driver_id:
            self.replan(ReplanRequest(driver_ids=[replan_driver_id], reason="Driver-triggered route update"))

        with self.lock:
            with self.SessionFactory() as session:
                sess = session.scalars(
                    select(DriverSession).where(DriverSession.token_hash == digest(_extract_driver_token(request)))
                ).first()
                if sess is None:
                    return None
                dispatch = session.get(FleetDispatch, sess.dispatch_id)
                return self._driver_view(session, dispatch, sess.driver_id, now)


def install_fleet(app, engine=None) -> FleetService:
    """Install ParkRoute 2.0 multi-driver fleet endpoints and driver session bridge."""
    svc = FleetService(engine=engine)
    app.state.fleet_service = svc
    app.state.fleet_driver_bridge = svc

    @app.get("/api/admin/fleet")
    def get_fleet(since: int = -1):
        return svc.get_admin_snapshot(since)

    @app.put("/api/admin/fleet/settings")
    def put_settings(body: FleetSettingsUpdate):
        return svc.update_settings(body)

    @app.post("/api/admin/fleet/drivers")
    def add_driver(body: DriverCreate):
        return svc.create_driver(body)

    @app.patch("/api/admin/fleet/drivers/{driver_id}")
    def edit_driver(driver_id: str, body: DriverPatch):
        return svc.patch_driver(driver_id, body)

    @app.delete("/api/admin/fleet/drivers/{driver_id}")
    def remove_driver(driver_id: str):
        return svc.delete_driver(driver_id)

    @app.post("/api/admin/fleet/drivers/{driver_id}/handoff/propose")
    def driver_handoff_propose(driver_id: str, body: HandoffRequest = HandoffRequest()):
        return svc.propose_handoff(driver_id, body)

    @app.post("/api/admin/fleet/drivers/{driver_id}/handoff")
    def driver_handoff(driver_id: str, body: HandoffRequest = HandoffRequest()):
        return svc.confirm_handoff(driver_id, body)

    @app.post("/api/admin/fleet/drivers/{driver_id}/pair")
    def pair_driver(driver_id: str):
        return svc.create_pairing_invitation(driver_id)

    @app.post("/api/admin/fleet/drivers/{driver_id}/revoke")
    def revoke_driver(driver_id: str):
        return svc.revoke_driver_session(driver_id)

    @app.post("/api/admin/fleet/deliveries")
    def add_delivery(body: DeliveryCreate):
        return svc.create_delivery(body)

    @app.patch("/api/admin/fleet/deliveries/{delivery_id}")
    def edit_delivery(delivery_id: str, body: DeliveryPatch):
        return svc.patch_delivery(delivery_id, body)

    @app.delete("/api/admin/fleet/deliveries/{delivery_id}")
    def remove_delivery(delivery_id: str):
        return svc.delete_delivery(delivery_id)

    @app.post("/api/admin/fleet/deliveries/import")
    def import_deliveries(body: CsvImportRequest):
        return svc.import_csv(body)

    @app.get("/api/admin/fleet/deliveries/template")
    def csv_template():
        return PlainTextResponse(
            DEMO_CSV_TEMPLATE,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="parkroute_deliveries_template.csv"'},
        )

    @app.post("/api/admin/fleet/bays/import")
    def import_parking(body: ParkingCsvRequest):
        return svc.import_parking(body)

    @app.post("/api/admin/fleet/bays")
    def add_bay(body: BayUpsert):
        return svc.upsert_bay(body)

    @app.post("/api/admin/fleet/bays/{bay_id}/observe")
    def observe_bay(bay_id: str, body: BayUpsert):
        if body.id != bay_id:
            raise HTTPException(422, "Bay ID in path does not match payload.")
        return svc.upsert_bay(body)

    @app.delete("/api/admin/fleet/bays/{bay_id}")
    def remove_bay(bay_id: str):
        return svc.delete_bay(bay_id)

    @app.post("/api/admin/fleet/optimize/preview")
    def preview_opt(body: OptimizePreviewRequest):
        return svc.preview_optimization(body)

    @app.post("/api/admin/fleet/optimize/confirm")
    def confirm_opt(body: OptimizeConfirmRequest):
        return svc.confirm_optimization(body)

    @app.post("/api/admin/fleet/replan")
    def trigger_replan(body: ReplanRequest = ReplanRequest()):
        return svc.replan(body)

    @app.post("/api/admin/fleet/reservations/check-overruns")
    def check_overruns():
        return svc.check_reservation_overruns()

    @app.post("/api/admin/fleet/issues/{event_id}/resolve")
    def resolve_fleet_issue(event_id: str, body: IssueResolveRequest = IssueResolveRequest()):
        return svc.resolve_issue(event_id, body)

    @app.post("/api/admin/fleet/demo/load")
    def load_demo(body: DemoLoadRequest = DemoLoadRequest()):
        return svc.load_demo_fleet(body)

    @app.post("/api/admin/fleet/dispatch/complete")
    def finish_dispatch():
        return svc.complete_dispatch()

    return svc
