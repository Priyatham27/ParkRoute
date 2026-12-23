"""Single-worker synthetic dispatch. Every mutation publishes a durable copy under the app lock."""

from copy import deepcopy
import json
import os
import secrets
import time
import hashlib
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from pydantic import Field

from .domain import Config, Bay, Delivery, Van, Model, coords
from .engine import solve

db = create_engine(os.getenv("PARKROUTE_DATABASE", "sqlite:///parkroute.db"))
with db.begin() as conn:
    conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS dispatch_snapshots (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
    )


def admin_key():
    if os.getenv("PARKROUTE_ADMIN_KEY"):
        return os.environ["PARKROUTE_ADMIN_KEY"]
    path = Path(".env.admin")
    if not path.exists():
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(secrets.token_urlsafe(24))
    value = path.read_text().strip()
    if not value:
        raise RuntimeError("Missing local dispatcher key")
    return value


ADMIN = admin_key()


def bearer(request):
    auth = request.headers.get("authorization", "")
    return auth[7:] if auth.startswith("Bearer ") else ""


def field_preview(request: Request) -> bool:
    """Allow only the local field launcher's same-origin browser requests."""
    headers = request.headers
    return (
        os.getenv("PARKROUTE_FIELD_PREVIEW") == "1"
        and request.client is not None
        and request.client.host == "127.0.0.1"
        and headers.get("host") == "127.0.0.1:8378"
        and headers.get("x-forwarded-host") == "127.0.0.1:3378"
        and headers.get("sec-fetch-site") == "same-origin"
        and headers.get("origin", "http://127.0.0.1:3378") == "http://127.0.0.1:3378"
        and headers.get("x-parkroute-preview") == "dispatch"
    )


async def authorize(request: Request, call_next):
    path = request.url.path
    if (
        request.method != "OPTIONS"
        and path.startswith("/api/")
        and not path.startswith("/api/driver/")
        and os.getenv("PARKROUTE_PUBLIC_DEMO", "").strip().lower() != "true"
        and not field_preview(request)
    ):
        if not secrets.compare_digest(bearer(request).encode(), ADMIN.encode()):
            return JSONResponse(
                {"detail": "Dispatcher sign-in required"}, status_code=401
            )
    response = await call_next(request)
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


def save_in_transaction(conn, s):
    payload = json.dumps(s, default=lambda item: item.model_dump())
    conn.execute(
        text("INSERT INTO dispatch_snapshots VALUES(1,:p) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload"),
        {"p": payload},
    )


def save(s):
    with db.begin() as conn:
        save_in_transaction(conn, s)


def restore():
    with db.connect() as conn:
        raw = conn.scalar(text("SELECT payload FROM dispatch_snapshots WHERE id=1"))
    if raw:
        s = json.loads(raw)
        s["config"] = Config(**s["config"])
        s["data"] = tuple(
            [model(**x) for x in items]
            for model, items in zip((Van, Bay, Delivery), s["data"])
        )
        s["playing"] = False
        return s


def initialize(s):
    s.update(
        dispatch=uuid4().hex,
        state_version=0,
        manual=False,
        drivers={},
        tokens={},
        sessions={},
        history={},
        events=[],
        requests={},
    )
    return s


def check(ok, message="Assignment changed. Refresh your route.", status=409):
    if not ok:
        raise HTTPException(status, message)


def driver(s, v):
    if v not in s["drivers"]:
        s["drivers"][v] = dict(
            phase="OFF_SHIFT",
            route_version=1,
            revision=0,
            excluded=[],
            results={},
            returned=[],
            previous=None,
            started=None,
            ended=None,
            parked=None,
            seen=[],
            position=next(x.node for x in s["data"][0] if x.id == v),
        )
        log(s, v, "New route assigned")
        for x in s["data"][2]:
            if x.vehicle == v and (
                x.weight > s["config"].kg or x.count > s["config"].packages
            ):
                log(s, v, x.id + " exceeds walking-trip policy", "help", delivery=x.id)
    return s["drivers"][v]


def log(s, v, message, kind="update", note="", delivery=None, bay=None):
    s["events"].insert(
        0,
        dict(
            id=uuid4().hex,
            vehicle=v,
            message=message,
            kind=kind,
            note=note,
            delivery=delivery,
            bay=bay,
            time=time.time(),
            resolved=False,
        ),
    )


def route(s, v):
    return [x for x in s["runs"][3]["rows"] if x["vehicle"] == v]


def active(s, v):
    d = s["drivers"][v]
    row = next((x for x in route(s, v) if x["ids"][0] not in d["returned"]), None)
    item = next((i for i in row["ids"] if i not in d["results"]), None) if row else None
    return row, item


def summary(s):
    out = {}
    for v, d in s["drivers"].items():
        row, item = active(s, v)
        events = [e for e in s["events"] if e["vehicle"] == v]
        out[v] = dict(
            vehicle=v,
            phase=d["phase"],
            current=item,
            bay=row and row["bay"],
            parked=d["parked"],
            route_version=d["route_version"],
            results=d["results"],
            updated=events[0]["time"],
            last_contact=max(
                (x.get("contact", 0) for x in s["sessions"].values() if x["v"] == v),
                default=0,
            ),
            connected=any(
                x["v"] == v and x["expires"] > time.time()
                for x in s["sessions"].values()
            ),
        )
    return dict(drivers=out, events=s["events"])


def manual_positions(s):
    run = s["runs"][3]
    for van in s["data"][0]:
        v = van.id
        d = s["drivers"].get(v)
        run["positions"][v] = dict(
            node=d["position"] if d else van.node,
            status=d["phase"].replace("_", " ") if d else "Assigned",
            driver=walking_node(s, v) if d else None,
        )


def walking_node(s, v):
    d = s["drivers"][v]
    row, item = active(s, v)
    if not row or not d["parked"] or d["phase"] in ("PARKED", "PACKAGES_READY"):
        return None
    ids = row["ids"]
    index = ids.index(item) if item else len(ids)
    if d["phase"] != "AT_CUSTOMER":
        index -= 1
    if index < 0:
        return d["position"]
    return next(x.node for x in s["data"][2] if x.id == ids[index])


def snapshot(s, v):
    d = s["drivers"][v]
    row, item = active(s, v)
    assigned = [x for x in s["data"][2] if x.vehicle == v]
    rows = route(s, v)
    cfg = s["config"]
    deliveries = []
    for x in assigned:
        status = d["results"].get(x.id)
        if not status:
            status = "Pending" if any(x.id in r["ids"] for r in rows) else "Blocked"
        deliveries.append(
            dict(
                id=x.id,
                node=x.node,
                count=x.count,
                weight=x.weight,
                deadline=x.deadline,
                priority=x.priority,
                status=status,
                assisted=x.weight > cfg.kg or x.count > cfg.packages,
            )
        )
    public = [
        {
            k: r[k]
            for k in (
                "bay",
                "ids",
                "route",
                "foot",
                "start",
                "end",
                "arrival",
                "drive",
                "drive_m",
                "walk_m",
                "walking",
                "weight",
                "parts",
            )
        }
        for r in rows
    ]
    return dict(
        vehicle=v,
        driver="Demo driver " + v,
        carrier=next(x.carrier for x in s["data"][0] if x.id == v),
        phase=d["phase"],
        route_version=d["route_version"],
        revision=d["revision"],
        state_version=s["state_version"],
        previous=d["previous"],
        parked=d["parked"],
        current=item,
        stop=rows.index(row) if row else None,
        deliveries=deliveries,
        rows=public,
        position=d["position"],
        walking=walking_node(s, v),
        coords=coords,
        excluded=[
            dict(id=b.id, node=b.node) for b in s["data"][1] if b.id in d["excluded"]
        ],
        kg=cfg.kg,
        packages=cfg.packages,
        hour=cfg.hour,
        started=d["started"],
        ended=d["ended"],
        events=[
            dict(e, read=e["id"] in d["seen"]) for e in s["events"] if e["vehicle"] == v
        ],
        history=s["history"].get(v, []),
    )


def replan(s, affected):
    # Retain the complete calendar of other vans and all trips already physically begun.
    old = s["runs"][3]
    vs, bs, ds = s["data"]
    locked = []
    for x in old["rows"]:
        v = x["vehicle"]
        if (
            v not in affected
            or x["ids"][0] in s["drivers"][v]["returned"]
            or (s["drivers"][v]["parked"] and x is active(s, v)[0])
        ):
            locked.append(x)
    vehicles = [
        v.model_copy(update={"disabled": v.disabled or v.id not in affected})
        for v in vs
    ]
    # A reported arrival fixes the next drive origin, even on the first trip.
    for van in vehicles:
        if van.id in affected:
            van.node = s["drivers"][van.id]["position"]
    plan = solve(
        s["config"],
        (vehicles, bs, ds),
        4,
        old,
        adaptive=True,
        locked=locked,
        exclusions={v: d["excluded"] for v, d in s["drivers"].items()},
        origins={v: s["drivers"][v]["position"] for v in affected},
    )
    s["before"] = deepcopy(s["runs"])
    s["runs"][3] = plan
    s["id"] = uuid4().hex
    for v in affected:
        d = s["drivers"][v]
        before = next(
            (
                x["bay"]
                for x in old["rows"]
                if x["vehicle"] == v and x["ids"][0] not in d["returned"]
            ),
            None,
        )
        row, _ = active(s, v)
        d["route_version"] += 1
        if not d["parked"] and d["phase"] not in (
            "OFF_SHIFT",
            "SHIFT_STARTED",
            "FINISHED",
            "ALL_RESOLVED",
        ):
            d["phase"] = "ROUTE_ASSIGNED" if row else "BLOCKED"
        if row:
            if before != row["bay"]:
                d["previous"] = before
            msg = (
                f"Parking updated from {before} to {row['bay']}"
                if before and before != row["bay"]
                else f"Route updated for {row['bay']}"
            )
        else:
            msg = "No suitable parking location is currently available. Please wait for dispatcher assistance."
        log(s, v, msg)


def manual_change(s, action, p):
    if action == "optimize" and "config" not in p:
        replan(
            s,
            {
                v
                for v, d in s["drivers"].items()
                if d["phase"] not in ("ALL_RESOLVED", "FINISHED")
            },
        )
        return
    check(
        False,
        "Manual shift active. Use driver operations or explicitly reset the scenario.",
    )


PARKING = (
    "Bay occupied",
    "Road blocked",
    "Unsafe parking location",
    "Vehicle cannot access the location",
    "Unloading difficulty",
    "Other issue",
)
FAILURE = (
    "Customer unavailable",
    "Incorrect address",
    "Delivery refused",
    "Package damaged",
    "Unable to access location",
    "Other issue",
)


class Command(Model):
    action: Literal[
        "start",
        "route",
        "navigate",
        "arrive",
        "report",
        "retry",
        "park",
        "packages",
        "walk",
        "customer",
        "complete",
        "fail",
        "next",
        "return",
        "back",
        "end",
        "help",
        "read",
        "logout",
    ]
    route_version: int
    revision: int
    request_id: str = Field(min_length=8, max_length=80)
    target: str = ""
    reason: str = Field("", max_length=80)
    note: str = Field("", max_length=240)


def after_trip(s, v):
    d = s["drivers"][v]
    if active(s, v)[0]:
        return "ROUTE_ASSIGNED"
    if any(x.vehicle == v and x.id not in d["results"] for x in s["data"][2]):
        return "BLOCKED"
    return "ALL_RESOLVED"


def execute(s, v, c):
    d = s["drivers"][v]
    check((d["route_version"], d["revision"]) == (c.route_version, c.revision))
    row, item = active(s, v)
    phase = d["phase"]
    a = c.action
    if a == "read":
        check(any(e["vehicle"] == v and e["id"] == c.target for e in s["events"]))
        d["seen"] = list(set(d["seen"] + [c.target]))
        return
    if a == "help":
        check(
            phase != "DRIVING"
            and c.reason
            in ("Dispatcher assistance", "Assisted handling", "Closer unloading")
        )
        check(
            not c.target
            or any(x.vehicle == v and x.id == c.target for x in s["data"][2])
        )
        log(
            s,
            v,
            c.reason + " requested",
            "help",
            c.note,
            c.target or item,
            row and row["bay"],
        )
        return
    if a in ("report", "park", "arrive", "navigate"):
        check(row and c.target == row["bay"])
    if a == "report":
        check(phase in ("ARRIVED", "ROUTE_ASSIGNED") and c.reason in PARKING)
        d["excluded"].append(c.target)
        log(s, v, c.target + " · " + c.reason, "parking", c.note, item, c.target)
        replan(s, {v})
        return
    if a == "retry":
        check(phase == "BLOCKED")
        replan(s, {v})
        return
    if a in ("fail", "complete"):
        check(phase == "AT_CUSTOMER" and item and item == c.target)
        success = a == "complete"
        check(success or c.reason in FAILURE)
        d["results"][item] = "Completed" if success else "Failed"
        log(
            s,
            v,
            item + (" delivered" if success else " · " + c.reason),
            "delivery" if success else "failure",
            c.note,
            item,
            row["bay"],
        )
        d["phase"] = "NEXT" if active(s, v)[1] else "RETURN_REQUIRED"
        return
    steps = {
        "start": ("OFF_SHIFT", "SHIFT_STARTED", "Shift started"),
        "route": ("SHIFT_STARTED", "ROUTE_ASSIGNED", "Route started"),
        "navigate": ("ROUTE_ASSIGNED", "DRIVING", "Navigation started"),
        "arrive": ("DRIVING", "ARRIVED", "Arrived at parking"),
        "park": ("ARRIVED", "PARKED", "Parking confirmed"),
        "packages": ("PARKED", "PACKAGES_READY", "Packages reviewed"),
        "walk": ("PACKAGES_READY", "WALKING", "Walking started"),
        "customer": ("WALKING", "AT_CUSTOMER", "At delivery location"),
        "next": ("NEXT", "WALKING", "Next delivery"),
        "return": ("RETURN_REQUIRED", "RETURNING", "Returning to vehicle"),
        "back": ("RETURNING", "ROUTE_ASSIGNED", "Back at vehicle"),
        "end": ("ALL_RESOLVED", "FINISHED", "Shift ended"),
    }
    expected, new, message = steps[a]
    check(phase == expected, "Action unavailable at this stage.")
    if a == "start":
        check(any(x.vehicle == v for x in s["data"][2]), "No deliveries assigned.")
        d["started"] = time.time()
    if a == "route":
        new = after_trip(s, v)
    if a == "arrive":
        d["position"] = row["route"][-1]
    if a == "park":
        b = next(b for b in s["data"][1] if b.id == row["bay"])
        check(not b.closed and b.id not in d["excluded"])
        check(
            not any(
                other["parked"] == b.id and active(s, w)[0]["lane"] == row["lane"]
                for w, other in s["drivers"].items()
            ),
            "Lane in use. Wait or report unavailable parking.",
        )
        d["parked"] = b.id
        d["previous"] = None
    if a == "back":
        d["returned"].extend(row["ids"])
        d["parked"] = None
        new = after_trip(s, v)
    if a == "end":
        d["ended"] = time.time()
        s["history"].setdefault(v, []).insert(
            0,
            dict(
                start=d["started"],
                end=d["ended"],
                results=d["results"],
                bays=[x["bay"] for x in route(s, v)],
                issues=[
                    e
                    for e in s["events"]
                    if e["vehicle"] == v and e["kind"] in ("help", "failure", "parking")
                ],
            ),
        )
    d["phase"] = new
    log(s, v, message, delivery=item, bay=row and row["bay"])


class Pair(Model):
    token: str = Field(max_length=120)


class Assignment(Model):
    vehicle: str
    dispatch: str


class Resolution(Model):
    note: str = Field(min_length=1, max_length=240)
    clear: bool = False


def digest(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def install(app, lock, current, publish):
    def session(s, request):
        key = digest(bearer(request))
        entry = s["sessions"].get(key)
        check(
            entry and entry["expires"] > time.time(),
            "Session expired. Ask for a new QR code.",
            401,
        )
        return key, entry["v"]

    @app.post("/api/admin/driver-pairing")
    def issue(body: Assignment):
        with lock:
            s = deepcopy(current())
            check(
                s["dispatch"] == body.dispatch and not s["now"] and not s["playing"],
                "Reset and pause the scenario before pairing.",
            )
            check(any(x.id == body.vehicle for x in s["data"][0]))
            raw = secrets.token_urlsafe(32)
            s["tokens"] = {
                k: t
                for k, t in s["tokens"].items()
                if t["expires"] > time.time() and t["v"] != body.vehicle
            }
            s["tokens"][digest(raw)] = dict(v=body.vehicle, expires=time.time() + 300)
            publish(s)
            return dict(token=raw)

    @app.post("/api/driver/pair")
    def pair(body: Pair):
        with lock:
            s = deepcopy(current())
            entry = s["tokens"].pop(digest(body.token), None)
            check(
                entry
                and entry["expires"] > time.time()
                and not s["playing"]
                and not s["now"],
                "Pairing link expired or already used.",
                401,
            )
            v = entry["v"]
            raw = secrets.token_urlsafe(32)
            s["manual"] = True
            driver(s, v)
            s["sessions"][digest(raw)] = dict(
                v=v, expires=time.time() + 43200, contact=time.time()
            )
            publish(s)
            return dict(session=raw)

    @app.post("/api/driver/presence")
    def presence(request: Request):
        with lock:
            key, _ = session(current(), request)
            if time.time() - current()["sessions"][key].get("contact", 0) > 12:
                s = deepcopy(current())
                s["sessions"][key]["contact"] = time.time()
                publish(s)
            return {"ok": True}

    @app.get("/api/driver/me")
    def me(request: Request, since: int = -1):
        with lock:
            s = current()
            _, v = session(s, request)
            return None if since == s["state_version"] else snapshot(s, v)

    @app.get("/api/admin/version")
    def version():
        with lock:
            return current()["state_version"]

    @app.post("/api/driver/action")
    def command(request: Request, c: Command):
        with lock:
            s = deepcopy(current())
            key, v = session(s, request)
            if c.action == "logout":
                del s["sessions"][key]
                publish(s)
                return None
            req = v + ":" + c.request_id
            fingerprint = digest(c.model_dump_json())
            if req in s["requests"]:
                check(s["requests"][req] == fingerprint)
                return snapshot(s, v)
            execute(s, v, c)
            s["requests"][req] = fingerprint
            s["drivers"][v]["revision"] += 1
            publish(s)
            return snapshot(s, v)

    @app.post("/api/admin/driver-issues/{identifier}/resolve")
    def resolve(identifier: str, body: Resolution):
        with lock:
            s = deepcopy(current())
            issue = next(
                (
                    e
                    for e in s["events"]
                    if e["id"] == identifier
                    and e["kind"] in ("help", "parking", "failure")
                ),
                None,
            )
            check(issue and not issue["resolved"])
            v = issue["vehicle"]
            issue["resolved"] = True
            for record in s["history"].get(v, []):
                for archived in record["issues"]:
                    if archived["id"] == identifier:
                        archived["resolved"] = True
            if body.clear:
                d = s["drivers"][v]
                check(
                    issue["kind"] == "parking"
                    and issue["bay"] in d["excluded"]
                    and not d["parked"]
                    and d["phase"] != "FINISHED"
                )
                d["excluded"].remove(issue["bay"])
                replan(s, {v})
            log(s, v, "Dispatcher · " + body.note)
            publish(s)
            return dict(ok=True)
