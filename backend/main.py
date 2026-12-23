from .research import install_research
from .live_dispatch import install_live
import secrets
from .fleet_schemas import DemoResetRequest
from .fleet_service import install_fleet
from .fleet_sim import install_fleet_sim
from .engine import *
from fastapi import FastAPI, HTTPException, Body, Request
from fastapi.middleware.cors import CORSMiddleware
from threading import RLock, Thread
from copy import deepcopy
from uuid import uuid4
from sqlalchemy import text
import csv, io, json

from contextlib import asynccontextmanager
import asyncio
from .operations import (
    ADMIN,
    db,
    restore,
    save,
    save_in_transaction,
    bearer,
    initialize,
    authorize,
    install,
    summary,
    manual_change,
    manual_positions,
)


@asynccontextmanager
async def lifespan(application):
    task = asyncio.create_task(clock())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="ParkRoute", lifespan=lifespan)
app.middleware("http")(authorize)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

with db.begin() as con:
    con.execute(
        text("create table if not exists history(id text primary key, result text)")
    )
lock = RLock()
methods = range(1, 5)


def compare(c, data, old=None, t=0, delays=None):
    return [
        solve(c, data, m, old[m - 1] if old else None, t, delays, bool(old))
        for m in methods
    ]


def init(c, data=None):
    data = data or generate(c)
    runs = compare(c, data)
    s = dict(
        config=c,
        data=data,
        runs=runs,
        now=0,
        playing=False,
        manifest_locked=False,
        speed=30,
        log=[],
        before=[],
        id=uuid4().hex,
    )
    r = Random(c.seed)
    delays = {v.id: r.randint(0, c.uncertainty) for v in data[0]}
    if c.scenario == 3:
        delays["V01"] = 720
    if c.scenario == 4 or r.random() < c.closure:
        data[1][0].closed = True
    if c.variation:
        for d in data[2]:
            d.service = min(
                7200,
                max(1, round(d.service * r.uniform(1 - c.variation, 1 + c.variation))),
            )
    s["manifest_locked"] = any(delays.values())
    if c.variation or any(delays.values()) or any(b.closed for b in data[1]):
        update(s, "Dispatch update • " + str(delays), delays)
    return s


def update(s, msg, delays=None, extend=None):
    old = s["runs"]
    s["before"] = old
    protected = deepcopy(old)
    if extend:
        target, seconds = extend
        for run in protected:
            for x in run["rows"]:
                if x["start"] < s["now"] and x["done"].get(target, 0) > s["now"]:
                    shift = 0
                    for part in x["parts"]:
                        part["at"] += shift
                        if part.get("id") == target:
                            part["seconds"] += seconds
                            shift = seconds
                        if "id" in part:
                            x["done"][part["id"]] += shift
                    x["service"] += shift
                    x["end"] += shift
                    late = [
                        max(0, t - find(s["data"][2], i).deadline)
                        for i, t in x["done"].items()
                    ]
                    x.update(late=sum(a > 0 for a in late), lateness=sum(late))
    s["runs"] = compare(s["config"], s["data"], protected, s["now"], delays)
    a, b = [r[3]["metrics"] for r in (old, s["runs"])]
    s["log"].insert(
        0,
        dict(
            time=s["now"],
            message=msg,
            finish=[a["finish"], b["finish"]],
            wait=[a["wait"], b["wait"]],
        ),
    )
    s["id"] = uuid4().hex


state = restore() or initialize(init(Config()))


def publish(s):
    global state
    if "dispatch" not in s:
        initialize(s)
        s["history"] = state["history"]
    s["state_version"] = state["state_version"] + 1
    save(s)
    state = s


async def clock():
    while True:
        await asyncio.sleep(1)
        with lock:
            if state["playing"] and not state["manual"]:
                s = deepcopy(state)
                step(s)
                publish(s)


def step(s):
    s["now"] += s["speed"]
    if s["now"] >= max(x["metrics"]["finish"] for x in s["runs"]):
        s["playing"] = False


def track(v, rows, t):
    position = v.node
    status = "At depot"
    for x in rows:
        if x["vehicle"] != v.id:
            continue
        if t >= x["end"]:
            status = "Completed"
            position = x["route"][-1]
            continue
        status = (
            "At depot"
            if t < x["depart"]
            else "Delayed"
            if t < x["resume"] + x["hold"]
            else "Driving"
            if t < x["arrival"]
            else "Waiting for bay"
            if t < x["start"]
            else "Searching"
        )
        driver = None
        if status in ["Driving", "Delayed"]:
            position = progress(x, t)["route"][-1]
        if t >= x["arrival"]:
            position = x["route"][-1]
        for p in x["parts"]:
            dt = t - x["start"] - p["at"]
            if 0 <= dt < p["seconds"]:
                status = p["kind"]
                driver = p["path"][int(dt * (len(p["path"]) - 1) / p["seconds"])]
        return dict(status=status, node=position, driver=driver)
    return dict(
        status="Unavailable" if v.disabled else status, node=position, driver=None
    )


def view(s):
    s = deepcopy(s)
    vs, bs, ds = s["data"]
    for run in s["runs"]:
        run["positions"] = {v.id: track(v, run["rows"], s["now"]) for v in vs}
        for vid, info in run["stranded"].items():
            run["positions"][vid].update(
                node=info["route"][-1],
                status="Unavailable" if find(vs, vid).disabled else "No feasible route",
            )
    ops = summary(s) if "dispatch" in s else {}
    if s.get("manual"):
        manual_positions(s)
    return dict(
        **{
            k: s[k]
            for k in (
                "id",
                "config",
                "runs",
                "now",
                "playing",
                "speed",
                "log",
                "before",
                "manual",
                "state_version",
                "dispatch",
            )
            if k in s
        },
        operations=ops,
        vehicles=vs,
        bays=bs,
        deliveries=ds,
        names=names,
        coords=coords,
        source="Simulated • synthetic street graph",
        carriers=dict(
            A="SwiftDrop Logistics",
            B="UrbanParcel Express",
            C="Coast Dispatch",
            D="Harbour Express",
        ),
    )


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/simulation/state")
@app.get("/api/analytics")
def getstate():
    with lock:
        return view(state)


@app.get("/api/scenarios")
def scenarios():
    return names


@app.get("/api/explanations/{id}")
def explain(id: str):
    return [
        x for x in state["runs"][3]["rows"] if id in [x["vehicle"], x["bay"], *x["ids"]]
    ]


class Event(Model):
    kind: Literal[
        "delay",
        "block",
        "restore",
        "extend",
        "traffic",
        "urgent",
        "breakdown",
        "search",
        "risk",
    ]
    vehicle: str = "V01"
    bay: str = "P01"
    minutes: int = Field(12, ge=1, le=120)


def find(items, id):
    for x in items:
        if x.id == id:
            return x
    raise ValueError("Unknown ID " + id)


def event(s, e):
    vs, bs, ds = s["data"]
    b = find(bs, e.bay)
    v = find(vs, e.vehicle)
    t = s["now"]
    delays = {}
    k = e.kind
    if k in ("delay", "breakdown", "urgent"):
        s["manifest_locked"] = True
    if k == "delay":
        if any(
            x["vehicle"] == v.id and x["start"] < t < x["end"]
            for x in s["runs"][3]["rows"]
        ):
            raise ValueError("Already parked. Extend service instead.")
        delays[v.id] = 60 * e.minutes
    if k == "block":
        b.closed = True
    if k == "restore":
        b.closed = False
    if k == "search":
        b.search += 30
    if k == "risk":
        b.probability = max(0, b.probability - 0.15)
    if k == "traffic":
        s["config"].traffic *= 1.5
    if k == "breakdown":
        v.disabled = True
    if k == "urgent":
        if len(ds) >= 80 or any(d.id == "Urgent_" + str(len(s["log"])) for d in ds):
            raise ValueError("Size limit or duplicate emergency ID")
        ds.append(
            Delivery(
                id="Urgent_" + str(len(s["log"])),
                node=b.node,
                vehicle=v.id,
                priority=5,
                deadline=t + 600,
            )
        )
    if k == "extend":
        target = next(
            (
                i
                for x in s["runs"][3]["rows"]
                if x["vehicle"] == v.id
                for i in x["ids"]
                if x["done"][i] > t
            ),
            None,
        )
        if not target:
            raise ValueError("No future group for this vehicle")
        find(ds, target).service += 60 * e.minutes
    update(
        s,
        f"{k} • {b.id if k in ['block', 'restore', 'search', 'risk'] else v.id}"
        + (f" +{e.minutes} min" if k in ["extend", "delay"] else ""),
        delays,
        (target, 60 * e.minutes) if k == "extend" else None,
    )


def imported(raw, vs):
    result = []
    for row in csv.DictReader(io.StringIO(raw.strip().lstrip("\ufeff"))):
        a, z = float(row["latitude"]), float(row["longitude"])
        if not (-90 <= a <= 90 and -180 <= z <= 180):
            raise ValueError("Invalid coordinates")

        def delta(i):
            return (a - coords[i][0]) ** 2 + (z - coords[i][1]) ** 2

        i = min(range(len(coords)), key=delta)
        pool = [v for v in vs if v.carrier == row["carrier_id"]]
        if not pool:
            raise ValueError("Unknown carrier")
        result.append(
            Delivery(
                id=row["delivery_id"],
                node=i,
                accessible=delta(i) < 0.0005**2,
                vehicle=pool[len(result) % len(pool)].id,
                count=row["package_count"],
                weight=row["weight_kg"],
                service=row["service_time_seconds"],
                deadline=row["deadline"],
            )
        )
    if not 0 < len(result) <= 80 or len({d.id for d in result}) != len(result):
        raise ValueError("Expected 1–80 unique IDs")
    return result


jobs = {}


def benchmark(id, c, n):
    j = jobs[id]
    try:
        for i in range(n):
            if j.get("cancel"):
                break
            cfg = c.model_copy(update=dict(seed=c.seed + i))
            s = init(cfg)
            for run in s["runs"]:
                j["rows"].append(
                    dict(seed=cfg.seed, method=run["method"], **run["metrics"])
                )
            j["done"] = i + 1
            summary = []
            for m in methods:
                group = [x for x in j["rows"] if x["method"] == m]
                values = [x["total"] for x in group if not x["unserved"]]
                summary.append(
                    dict(
                        method=m,
                        success=len(values),
                        infeasible=len(group) - len(values),
                        mean=float(np.mean(values)) if values else None,
                        median=float(np.median(values)) if values else None,
                        std=float(np.std(values)) if values else None,
                        p90=mean(x["p90"] for x in group),
                    )
                )
            complete = {
                (r["method"], r["seed"]): r["total"]
                for r in j["rows"]
                if not r["unserved"]
            }
            for a in summary:
                pairs = [
                    (complete[m, seed], complete[methods[0], seed])
                    for m, seed in complete
                    if m == a["method"] and (methods[0], seed) in complete
                ]
                baseline = sum(b for _, b in pairs)
                a["paired"] = len(pairs)
                a["improvement"] = (
                    100 * (1 - sum(x for x, _ in pairs) / baseline)
                    if baseline
                    else None
                )
            j["summary"] = summary
    except Exception as e:
        j["error"] = str(e)
    finally:
        j["finished"] = True
        with db.begin() as con:
            con.execute(
                text("insert into history values(:id,:r)"), dict(id=id, r=json.dumps(j))
            )


@app.post("/api/benchmarks/run")
def run(config: Config, repetitions: int = Body(3, ge=1, le=100)):
    id = uuid4().hex
    jobs[id] = dict(
        id=id,
        total=repetitions,
        done=0,
        rows=[],
        summary=[],
        finished=False,
        config=config.model_dump(),
    )
    Thread(target=benchmark, args=(id, config, repetitions), daemon=True).start()
    return {"id": id}


@app.get("/api/benchmarks/{id}")
def job(id: str):
    if id in jobs:
        return deepcopy(jobs[id])
    with db.connect() as con:
        r = con.scalar(text("select result from history where id=:id"), dict(id=id))
    if not r:
        raise HTTPException(404)
    return json.loads(r)


@app.post("/api/benchmarks/{id}/cancel")
def cancel(id: str):
    if id in jobs:
        jobs[id]["cancel"] = True
    return job(id)


def read(resource: str):
    s = getstate()
    if resource == "reservations":
        return s["runs"][3]["rows"]
    if resource in ["vehicles", "carriers", "deliveries", "parking", "bays"]:
        return s["bays" if resource == "parking" else resource]
    raise HTTPException(404)


def change(request: Request, action: str, p: dict = Body(default={})):
    with lock:
        try:
            s = deepcopy(state)
            vs, bs, ds = s["data"]
            if s["manual"] and action not in (
                "scenarios/load",
                "simulation/reset",
                "scenarios/reset",
            ):
                manual_change(s, action, p)
                publish(s)
                return view(s)
            if action == "scenarios/load":
                s = init(preset(Config(scenario=p["scenario"]).scenario))
            elif action in ["scenarios/reset", "simulation/reset"]:
                s = init(s["config"])
            elif action in ["optimize", "compare", "reoptimize"]:
                if "config" in p:
                    s = init(
                        Config(**p["config"]), None if p.get("generate") else s["data"]
                    )
                else:
                    if not s["now"] and not s["log"] and not s["playing"]:
                        s["runs"] = compare(s["config"], s["data"])
                        s["id"] = uuid4().hex
                    else:
                        update(s, "Routes optimized")
            elif action.split("/")[0] == "reservations":
                identifier = action.split("/")[1] if "/" in action else p["delivery_id"]
                d = find(ds, identifier)
                if any(
                    identifier in x["ids"] and x["start"] < s["now"]
                    for x in s["runs"][3]["rows"]
                ):
                    raise ValueError("Visit already started")
                if p.get("cancel"):
                    d.requested_bay = None
                    d.requested_start = 0
                else:
                    d.requested_bay = find(bs, p.get("bay", d.requested_bay)).id
                    d.requested_start = p.get("start", d.requested_start)
                update(s, action)
                if identifier in s["runs"][3]["missing"] and not p.get("cancel"):
                    raise ValueError("Requested visit infeasible")
            elif action == "simulation/event":
                event(s, Event(**p))
            elif action in ["simulation/start", "simulation/pause"]:
                s["playing"] = action.endswith("start")
                if s["playing"]:
                    s["manifest_locked"] = True
            elif action == "simulation/speed":
                if p["speed"] not in [1, 5, 10, 30, 60]:
                    raise ValueError("Invalid speed")
                s["speed"] = p["speed"]
            elif action == "simulation/step":
                if p.get("tick"):
                    return view(s)
                step(s)
            elif action.split("/")[0] in ["parking", "deliveries"]:
                parking = action.startswith("parking")
                items = bs if parking else ds
                cls = Bay if parking else Delivery
                if not parking and (
                    s["now"] or s["playing"] or s.get("manifest_locked")
                ):
                    raise ValueError("Reset before editing demand")
                if action == "deliveries/import":
                    ds[:] = imported(p["csv"], vs)
                elif "/" in action:
                    item = find(items, action.split("/")[1])
                    if request.method == "DELETE" and not parking:
                        items.remove(item)
                    else:
                        updated = cls(**(item.model_dump() | p | dict(id=item.id)))
                        if (
                            parking
                            and s["now"]
                            and (
                                updated.node != item.node
                                or any(
                                    x["bay"] == item.id
                                    and x["start"] < s["now"] < x["end"]
                                    and x["lane"] >= updated.capacity
                                    for r in s["runs"]
                                    for x in r["rows"]
                                )
                            )
                        ):
                            raise ValueError("Protect active lanes and bay locations")
                        items[items.index(item)] = updated
                else:
                    item = cls(**p)
                    if any(x.id == item.id for x in items) or len(items) >= 80:
                        raise ValueError("Duplicate ID or size limit")
                    items.append(item)
                for d in ds:
                    find(vs, d.vehicle)
                if not parking:
                    s["runs"] = compare(s["config"], s["data"])
                    s["id"] = uuid4().hex
                else:
                    update(s, action)
            else:
                raise HTTPException(404)
            publish(s)
            return view(s)
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise HTTPException(422, str(e))


def register(resource, verb):
    def get_resource():
        return read(resource)

    def create(request: Request, body: dict = Body(default={})):
        return change(request, resource, body)

    def modify(request: Request, id: str, body: dict = Body(default={})):
        return change(request, resource + "/" + id, body)

    endpoint = get_resource if verb == "GET" else create if verb == "POST" else modify
    app.add_api_route(
        "/api/" + resource + ("/{id}" if endpoint is modify else ""),
        endpoint,
        methods=[verb],
        name=verb + " " + resource,
    )


for name in ["carriers", "vehicles", "deliveries", "parking", "reservations"]:
    register(name, "GET")
for name in [
    "scenarios/load",
    "scenarios/reset",
    "deliveries/import",
    "optimize",
    "compare",
    "reoptimize",
    "simulation/start",
    "simulation/pause",
    "simulation/reset",
    "simulation/speed",
    "simulation/step",
]:
    register(name, "POST")
for name in ["deliveries", "parking", "reservations"]:
    register(name, "POST")
    register(name, "PATCH")
register("deliveries", "DELETE")


@app.post("/api/simulation/event")
def inject(request: Request, body: Event):
    return change(request, "simulation/event", body.model_dump())


install(app, lock, lambda: state, publish)

install_live(app)

fleet = install_fleet(app)


@app.post("/api/admin/fleet/demo/reset")
def reset_demo_workspace(body: DemoResetRequest, request: Request):
    global state
    # The ordinary admin middleware intentionally allows public demo requests.
    if not secrets.compare_digest(bearer(request).encode(), ADMIN.encode()):
        raise HTTPException(403, "A valid presenter key is required.")
    with lock, fleet.lock:
        fresh = initialize(init(Config()))
        fresh["state_version"] = state["state_version"] + 1
        fresh["history"] = state["history"]
        result = fleet.complete_dispatch(
            reset_id=body.dispatch_id,
            save_simulation=lambda conn: save_in_transaction(conn, fresh),
        )
        state = fresh
        return result


install_fleet_sim(app)

install_research(app)
