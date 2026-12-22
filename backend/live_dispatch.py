"""Single active live dispatch. Deliberately independent of simulation nodes and clock."""

import json
import math
import os
import re
import secrets
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from fastapi import Request, Response
from pydantic import Field, model_validator
from sqlalchemy import text

from .domain import Model
from .engine import slot
from .operations import FAILURE, PARKING, Command, bearer, check, db, digest
from .routing_provider import GoogleRoutingProvider, Point, RoutingError

provider = GoogleRoutingProvider()
IST = timezone(timedelta(hours=5, minutes=30))


class Destination(Point):
    id: str = Field(pattern="^[a-zA-Z0-9_-]{1,32}$")
    count: int = Field(ge=1, le=100)
    weight: float = Field(gt=0, le=500)
    service: int = Field(gt=0, le=7200)
    instructions: str = Field("", max_length=160)


class Assignment(Model):
    vehicle: str = Field(pattern="^[a-zA-Z0-9_-]{1,32}$")
    stops: list[Destination] = Field(min_length=1, max_length=4)
    kg: float = Field(gt=0, le=60)
    packages: int = Field(ge=1, le=40)
    meters: int = Field(ge=1, le=5000)
    payload: float = Field(gt=0, le=5000)

    @model_validator(mode="after")
    def manifest(self):
        seen = {}
        for index, stop in enumerate(self.stops, 1):
            if stop.id in seen:
                raise ValueError(
                    f"Stops {seen[stop.id]} and {index} share reference {stop.id}. "
                    "Use a different reference for each stop."
                )
            seen[stop.id] = index
        total = sum(stop.weight for stop in self.stops)
        if total > self.payload and not math.isclose(total, self.payload, rel_tol=1e-14):
            raise ValueError(
                f"Total weight {total:g} kg exceeds vehicle payload {self.payload:g} kg."
            )
        return self


class Bay(Point):
    id: str = Field(pattern="^[a-zA-Z0-9_-]{1,32}$")
    name: str = Field(min_length=1, max_length=60)
    capacity: int = Field(ge=1, le=10)
    access: str = Field(max_length=200)
    permitted: bool
    vehicle: str = Field("", max_length=32)
    opens: int = Field(0, ge=0, le=23)
    closes: int = Field(24, ge=1, le=24)
    max_minutes: int = Field(ge=1, le=1440)
    search: int = Field(ge=0, le=3600)
    failure: int = Field(0, ge=0, le=3600)
    status: Literal["AVAILABLE_REPORTED", "OCCUPIED_REPORTED", "CLOSED", "UNKNOWN"]
    ttl: int = Field(ge=1, le=120)
    busy_until: float = Field(0, ge=0)
    busy_lanes: int = Field(0, ge=0, le=10)

    @model_validator(mode="after")
    def hours(self):
        if self.opens >= self.closes or self.busy_lanes > self.capacity:
            raise ValueError("Check opening hours or reserved capacity.")
        return self


class Location(Point):
    accuracy: float | None = Field(None, gt=0, le=150)
    timestamp: float = Field(gt=0)
    heading: float | None = Field(None, ge=0, le=360)
    speed: float | None = Field(None, ge=0, le=100)
    route_version: int
    source: Literal["GPS", "MANUAL"] = "GPS"


def status(b, now):
    if (
        b["status"] in ("AVAILABLE_REPORTED", "OCCUPIED_REPORTED")
        and now >= b["observed"] + 60 * b["ttl"]
    ):
        return "STALE"
    return b["status"]


def eligible(s, b, now):
    return (
        b["permitted"]
        and (not b["vehicle"] or b["vehicle"] == s["assignment"]["vehicle"])
        and status(b, now) == "AVAILABLE_REPORTED"
        and s["excluded"].get(b["id"], 0) <= now
    )


def score(b, drive, walk, service, now):
    occupancy = b["search"] + walk["seconds"] + service
    if occupancy > b["max_minutes"] * 60:
        return
    day = (
        datetime.fromtimestamp(now, IST)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    arrival = now + drive["seconds"]
    busy = [
        {"start": now, "end": b["busy_until"], "lane": i, "bay": b["id"]}
        for i in range(b["busy_lanes"])
        if b["busy_until"] > now
    ]
    start, lane = slot(
        busy, SimpleNamespace(**b), max(arrival, day + b["opens"] * 3600), occupancy
    )
    if (b["opens"], b["closes"]) != (0, 24) and start + occupancy > day + b[
        "closes"
    ] * 3600:
        return
    wait = round(start - arrival)
    return {
        "bay": b["id"],
        "name": b["name"],
        "arrival": arrival,
        "start": start,
        "end": start + occupancy,
        "lane": lane,
        "drive": drive["seconds"],
        "search": b["search"],
        "wait": wait,
        "walking": walk["seconds"],
        "service": service,
        "failure": b["failure"],
        "total": drive["seconds"] + occupancy + wait + b["failure"],
    }


def recommend(s, now):
    a = s["assignment"]
    stops = [x for x in a["stops"] if x["id"] not in s["results"]]
    if (
        sum(d["weight"] for d in stops) > a["kg"]
        or sum(d["count"] for d in stops) > a["packages"]
    ):
        raise RoutingError(
            "Trip exceeds handling policy. Request assistance or closer unloading."
        )
    loc = s["location"]
    if not loc or now - loc["timestamp"] > 90:
        raise RoutingError("Share a fresh GPS or manual position.")
    options = [b for b in s["bays"].values() if eligible(s, b, now)]
    if not options:
        raise RoutingError(
            "No suitable parking available. Request dispatcher assistance."
        )
    service = sum(x["service"] for x in stops)
    ranked = []
    for b, drive, walk in provider.evaluate(loc, options, stops):
        if not walk or walk["meters"] > a["meters"]:
            continue
        value = score(b, drive, walk, service, now)
        if value and value["start"] < b["observed"] + b["ttl"] * 60:
            ranked.append((value, b, walk))
    # Refine the matrix leader using actual road directions. Re-rank if it changes.
    detailed = {}
    while ranked:
        ranked.sort(key=lambda item: (item[0]["total"], item[0]["bay"]))
        value, b, walk = ranked[0]
        if b["id"] in detailed:
            alt = ranked[1][0] if len(ranked) > 1 else None
            reason = (
                f"{len(ranked)} eligible options. Lowest combined drive, search, wait, walk, service and risk cost."
                if alt
                else "Only eligible route within the access, hours and carrying limits."
            )
            if alt:
                reason += f" Estimated {alt['total'] - value['total']} s less than {alt['name']}."
            return dict(
                **value,
                alternative=alt,
                reason=reason,
                road=detailed[b["id"]],
                foot=walk,
                count=len(stops),
                evaluated=now,
                source="Google Maps • traffic-aware estimate",
            )
        road = provider.directions([loc, b], "DRIVE")
        ranked.pop(0)
        if road:
            exact = score(b, road, walk, service, now)
            if exact and exact["start"] < b["observed"] + b["ttl"] * 60:
                detailed[b["id"]] = road
                ranked.append((exact, b, walk))
    raise RoutingError(
        "No feasible parking route within walking or operating limits. Request assistance."
    )


def empty():
    return {
        "state_version": 0,
        "route_version": 0,
        "revision": 0,
        "assignment": None,
        "phase": "OFF_SHIFT",
        "location": None,
        "bays": {},
        "events": [],
        "results": {},
        "session": None,
        "ticket": None,
        "plan": None,
        "reservation": None,
        "parked": None,
        "excluded": {},
        "previous": None,
        "error": "",
        "requests": {},
        "last_plan": 0,
        "started": None,
        "ended": None,
        "updated": time.time(),
    }


def event(s, message, kind="activity", note="", bay=None):
    s["events"].insert(
        0,
        {
            "id": uuid4().hex,
            "time": time.time(),
            "kind": kind,
            "message": message,
            "note": note,
            "bay": bay,
            "resolved": False,
        },
    )


def read():
    with db.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS live_dispatch (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
            )
        )
        raw = conn.scalar(text("SELECT payload FROM live_dispatch WHERE id=1"))
    if not raw:
        return empty()
    s = json.loads(raw)
    if s["reservation"] and not s["parked"]:
        s.update(
            phase="BLOCKED",
            reservation=None,
            error="Server restarted. Refresh location and replan.",
            route_version=s["route_version"] + 1,
            state_version=s["state_version"] + 1,
        )
    return s


def save(s):
    # Only operational decisions persist. Never serialize Google responses or GPS.
    data = json.dumps(dict(s, plan=None, location=None), allow_nan=False)
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO live_dispatch VALUES(1,:p) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload"
            ),
            {"p": data},
        )


def view(s, admin=False):
    now = time.time()
    result = {
        k: v
        for k, v in s.items()
        if k not in ("requests", "session", "ticket", "last_plan", "bays", "attempts")
    }
    result["configured"] = bool(provider.key)
    if admin:
        result["invitation"] = (s["ticket"] or {}).get("id")
    result["bays"] = [
        dict(b, condition=status(b, now), reserved=b["id"] == s["reservation"])
        for b in s["bays"].values()
        if admin or b["id"] in (s["reservation"], s["previous"], s["parked"])
    ]
    result["current"] = (
        next(
            (x["id"] for x in s["assignment"]["stops"] if x["id"] not in s["results"]),
            None,
        )
        if s["assignment"]
        else None
    )
    if not admin:
        result.pop("excluded", None)
    return result


class LivePair(Model):
    token: str = Field(min_length=1, max_length=120)


def mobile_origin():
    if os.getenv("PARKROUTE_MOBILE") != "1":
        return None
    try:
        origin = Path("mobile-origin.txt").read_text(encoding="ascii").strip()
    except OSError:
        return None
    return (
        origin
        if re.fullmatch(r"https://[a-z0-9-]+[.]trycloudflare[.]com", origin)
        else None
    )


COOKIE = "parkroute_phone"


def check_session(s, request):
    credential = bearer(request)
    if not credential and request.headers.get("x-parkroute-session") == "cookie":
        credential = request.cookies.get(COOKIE, "")
    auth = s["session"]
    check(
        auth
        and auth["expires"] > time.time()
        and secrets.compare_digest(auth["hash"], digest(credential)),
        "Live session expired. Pair again.",
        401,
    )


def replan(s, force=False):
    check(
        s["assignment"]
        and s["started"]
        and not s["parked"]
        and not s["ended"]
        and s["phase"] != "ALL_RESOLVED"
    )
    now = time.time()
    if not force:
        check(
            now - s["last_plan"] >= 10,
            "Please wait ten seconds between route requests.",
            429,
        )
    old = s["reservation"]
    s.update(
        last_plan=now,
        plan=None,
        reservation=None,
        route_version=s["route_version"] + 1,
        error="",
        phase="BLOCKED",
    )
    if old:
        s["previous"] = old
    try:
        recent = [t for t in s.get("attempts", []) if now - t < 60]
        if len(recent) >= 10:
            raise RoutingError("Route request limit reached. Wait one minute.")
        s["attempts"] = recent + [now]
        plan = recommend(s, now)
        if not eligible(s, s["bays"][plan["bay"]], time.time()):
            raise RoutingError("Report expired. Ask dispatch for a fresh observation.")
        s.update(plan=plan, reservation=plan["bay"], phase="ROUTE_ASSIGNED")
        event(s, "Parking assigned · " + plan["name"])
    except RoutingError as exc:
        s["error"] = str(exc)
        event(s, s["error"], "issue")


def forget_location(s):
    s["location"] = None
    if s["plan"]:
        s["plan"]["road"]["polyline"] = ""


def action(s, c):
    check(c.route_version == s["route_version"] and c.revision == s["revision"])
    a = c.action
    phase = s["phase"]
    item = view(s)["current"]
    bay = s["reservation"]
    now = time.time()
    if a == "logout":
        forget_location(s)
        s.update(session=None)
        return
    check(not s["ended"], "Shift has ended.")
    if a == "help":
        check(
            phase != "DRIVING"
            and c.reason
            in (
                "Dispatcher assistance",
                "Assisted handling",
                "Closer unloading",
                "Inaccessible entrance",
                "Oversized package",
            )
        )
        event(s, c.reason + " requested", "issue", c.note)
        return
    if a in ("route", "retry"):
        check(phase in ("SHIFT_STARTED", "BLOCKED", "ROUTE_ASSIGNED"))
        replan(s)
        return
    if a in ("report", "navigate", "arrive", "park"):
        check(bay and bay == c.target)
    if a == "report":
        check(phase in ("ARRIVED", "ROUTE_ASSIGNED") and c.reason in PARKING)
        s["excluded"][bay] = now + 900
        if c.reason == "Bay occupied":
            s["bays"][bay].update(
                status="OCCUPIED_REPORTED",
                observed=now,
                reporter=s["assignment"]["vehicle"],
                ttl=15,
            )
        event(s, f"{bay} · {c.reason}", "parking", c.note, bay)
        replan(s, True)
        return
    if a in ("complete", "fail"):
        check(
            phase == "AT_CUSTOMER"
            and c.target == item
            and item
            and (a == "complete" or c.reason in FAILURE)
        )
        success = a == "complete"
        s["results"][item] = "Completed" if success else "Failed"
        event(
            s,
            item + " · " + ("Delivered" if success else c.reason),
            "delivery" if success else "issue",
            c.note,
        )
        s["phase"] = "NEXT" if view(s)["current"] else "RETURN_REQUIRED"
        return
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
    check(a in steps and phase == steps[a][0])
    if a == "start":
        s["started"] = now
    if a in ("park", "navigate"):
        b = s["bays"][bay]
        check(
            eligible(s, b, now) and s["plan"] and now < s["plan"]["end"],
            "Parking report or reservation expired. Ask dispatch to refresh.",
        )
    if a == "park":
        local = datetime.fromtimestamp(now, IST)
        h = local.hour
        remaining = (b["closes"] - h) * 3600 - local.minute * 60 - local.second
        check(
            (b["opens"], b["closes"]) == (0, 24)
            or remaining >= s["plan"]["walking"] + s["plan"]["service"],
            "Insufficient time before closing. Request another bay.",
        )
        check(
            b["opens"] <= h < b["closes"]
            and (b["busy_until"] <= now or b["busy_lanes"] < b["capacity"]),
            "Wait until the lane opens.",
        )
        s["parked"] = bay
        s["plan"]["road"]["polyline"] = ""
    if a == "back":
        s.update(parked=None, reservation=None, plan=None)
    if a == "end":
        s.update(ended=now, location=None, ticket=None, session=None)
    s["phase"] = steps[a][1]
    event(s, steps[a][2], bay=bay)


def install_live(app):
    current = read()
    # GPS observations are deliberately volatile. Fence pre-restart polling versions.
    current["state_version"] = max(current["state_version"] + 1, time.time_ns() // 1000)
    lock = RLock()

    def publish(s, persist=True):
        nonlocal current
        s.update(updated=time.time(), state_version=current["state_version"] + 1)
        if persist:
            save(s)
        current = s
        return view(s, True)

    def snapshot(s, since, admin):
        if since == s["state_version"]:
            return {"state_version": since}
        return view(s, admin)

    @app.get("/api/admin/live")
    def get_live(since: int = -1):
        return snapshot(current, since, True)

    @app.post("/api/admin/live/assign")
    def assign(body: Assignment):
        with lock:
            check(
                not current["assignment"] or current["ended"],
                "Finish or cancel the current dispatch first.",
            )
            s = empty()
            s.update(
                assignment=body.model_dump(),
                bays=current["bays"],
                route_version=current["route_version"] + 1,
            )
            event(s, "Assigned " + body.vehicle)
            return publish(s)

    @app.post("/api/admin/live/cancel")
    def cancel(version: int):
        with lock:
            check(
                current["route_version"] == version
                and not current["parked"]
                and current["phase"] != "DRIVING"
            )
            s = deepcopy(current)
            s.update(
                ended=time.time(),
                phase="CANCELLED",
                plan=None,
                reservation=None,
                session=None,
                ticket=None,
                location=None,
            )
            event(s, "Dispatch cancelled")
            return publish(s)

    @app.post("/api/admin/live/bay")
    def bay(body: Bay):
        with lock:
            s = deepcopy(current)
            check(
                not body.busy_lanes or body.busy_until > time.time(),
                "Choose a future reservation end.",
            )
            check(
                body.id in s["bays"] or len(s["bays"]) < 5,
                "Edit an existing bay. Five candidates maximum.",
            )
            check(
                body.id != s["parked"],
                "Driver is parked here. Contact the driver first.",
            )
            s["bays"][body.id] = dict(
                **body.model_dump(), observed=time.time(), reporter="Dispatcher"
            )
            s["excluded"].pop(body.id, None)
            event(s, body.name + " · " + body.status, bay=body.id)
            if s["reservation"] == body.id:
                replan(s, True)
            return publish(s)

    @app.post("/api/admin/live/replan")
    def recalculate():
        with lock:
            s = deepcopy(current)
            replan(s)
            return publish(s)

    @app.post("/api/admin/live/resolve/{issue}")
    def resolve(issue: str):
        with lock:
            s = deepcopy(current)
            entry = next((e for e in s["events"] if e["id"] == issue), None)
            check(entry and not entry["resolved"])
            entry["resolved"] = True
            event(s, "Dispatcher acknowledged · " + entry["message"])
            return publish(s)

    @app.get("/api/admin/live/mobile")
    def mobile_link():
        return {
            "enabled": os.getenv("PARKROUTE_MOBILE") == "1",
            "origin": mobile_origin(),
        }

    @app.post("/api/admin/live/pair")
    def ticket():
        with lock:
            s = deepcopy(current)
            check(s["assignment"] and not s["ended"])
            token = secrets.token_urlsafe(32)
            code = f"{secrets.randbelow(1000000):06d}"
            expires = time.time() + 300
            invitation = uuid4().hex
            s["ticket"] = {
                "hash": digest(token),
                "code": digest(code),
                "expires": expires,
                "attempts": 0,
                "id": invitation,
            }
            publish(s)
            return {
                "token": token,
                "code": code,
                "expires": expires,
                "invitation": invitation,
                "origin": mobile_origin(),
            }

    @app.post("/api/driver/live/pair")
    def exchange(body: LivePair, request: Request, response: Response):
        bridge = getattr(app.state, "fleet_driver_bridge", None)
        if bridge is not None:
            handled = bridge.try_pair(body, request, response)
            if handled is not None:
                return handled
        with lock:
            s = deepcopy(current)
            t = s["ticket"]
            check(
                t and not s["ended"] and t["expires"] > time.time(),
                "Invalid or expired code. Ask dispatch for a new one.",
                401,
            )
            is_qr = secrets.compare_digest(t["hash"], digest(body.token))
            if not is_qr:
                check(
                    t.get("attempts", 0) < 5,
                    "Too many attempts. Scan the QR or request a new code.",
                    429,
                )
                if not secrets.compare_digest(t.get("code", ""), digest(body.token)):
                    t["attempts"] = t.get("attempts", 0) + 1
                    publish(s)
                    check(
                        False,
                        "Invalid code. Check the six digits or request a new code.",
                        401,
                    )
            token = secrets.token_urlsafe(32)
            s.update(
                ticket=None,
                session={"hash": digest(token), "expires": time.time() + 43200},
                location=None,
            )
            forget_location(s)
            event(s, "Driver connected")
            publish(s)
            if request.headers.get("x-parkroute-session") == "cookie":
                response.set_cookie(
                    COOKIE,
                    token,
                    max_age=43200,
                    httponly=True,
                    secure=request.headers.get("x-forwarded-proto", request.url.scheme)
                    == "https",
                    samesite="strict",
                    path="/api/driver",
                )
                return {"connected": True}
            return {"token": token}

    @app.get("/api/driver/live/me")
    def me(request: Request, since: int = -1):
        bridge = getattr(app.state, "fleet_driver_bridge", None)
        if bridge is not None:
            handled = bridge.try_me(request, since)
            if handled is not None:
                return handled
        s = current
        check_session(s, request)
        return snapshot(s, since, False)

    @app.post("/api/driver/location")
    def locate(request: Request, body: Location):
        bridge = getattr(app.state, "fleet_driver_bridge", None)
        if bridge is not None:
            handled = bridge.try_locate(request, body)
            if handled is not None:
                return handled
        with lock:
            s = current
            check_session(s, request)
            check(
                s["started"]
                and not s["ended"]
                and body.route_version == s["route_version"]
            )
            check(
                body.source == "MANUAL" or body.accuracy is not None,
                "Missing accuracy",
                422,
            )
            check(
                -5 <= time.time() - body.timestamp <= 90
                and (not s["location"] or body.timestamp > s["location"]["timestamp"]),
                "Old or invalid observation. Check phone clock.",
            )
            publish(dict(s, location=body.model_dump()), False)
            return view(current)

    @app.delete("/api/driver/location")
    def stop(request: Request):
        bridge = getattr(app.state, "fleet_driver_bridge", None)
        if bridge is not None:
            handled = bridge.try_stop_locate(request)
            if handled is not None:
                return handled
        with lock:
            check_session(current, request)
            s = deepcopy(current)
            forget_location(s)
            publish(s, False)
            return view(current)

    @app.post("/api/driver/live/action")
    def command(request: Request, c: Command, response: Response):
        bridge = getattr(app.state, "fleet_driver_bridge", None)
        if bridge is not None:
            handled = bridge.try_action(request, c, response)
            if handled is not None:
                return handled
        with lock:
            check_session(current, request)
            s = deepcopy(current)
            fingerprint = digest(c.model_dump_json())
            if c.request_id in s["requests"]:
                check(s["requests"][c.request_id] == fingerprint)
                return view(s)
            action(s, c)
            if c.action in ("end", "logout"):
                response.delete_cookie(COOKIE, path="/api/driver")
            s["requests"][c.request_id] = fingerprint
            s["revision"] += 1
            publish(s)
            return view(s)
