import networkx as nx
from functools import lru_cache
from random import Random
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal

names = [
    "Normal Operations",
    "Peak-Hour Congestion",
    "Limited Parking",
    "Unexpected Vehicle Delay",
    "Loading Bay Closure",
    "High-Density Deliveries",
    "Mini â€¢ 8 deliveries",
    "Reservation conflict",
    "Driver field demo",
]


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, validate_assignment=True
    )


class Config(Model):
    scenario: int = Field(0, ge=0, le=8)
    seed: int = Field(42, ge=0, le=99999999)
    customers: int = Field(24, ge=0, le=80)
    vehicles: int = Field(4, ge=1, le=12)
    carriers: int = Field(2, ge=1, le=4)
    bays: int = Field(5, ge=1, le=8)
    speed: float = Field(4.5, gt=0, le=12)
    meters: int = Field(500, ge=0, le=1500)
    kg: float = Field(10, gt=0, le=50)
    packages: int = Field(4, ge=1, le=10)
    nearby: int = Field(8, ge=1, le=10)
    parking: float = Field(1, ge=0, le=10)
    availability: float = Field(1, ge=0, le=1)
    recovery: int = Field(120, ge=0, le=1800)
    traffic: float = Field(1, ge=0.2, le=10)
    uncertainty: int = Field(0, ge=0, le=1800)
    variation: float = Field(0, ge=0, le=1)
    closure: float = Field(0, ge=0, le=1)
    fairness: float = Field(0.5, ge=0, le=10)
    lateness: float = Field(1, ge=0, le=10)
    budget: int = Field(1500, ge=10, le=10000)
    hour: int = Field(10, ge=0, le=23)
    strict: bool = False


class Point(Model):
    id: str = Field(pattern="^[A-Za-z0-9_-]{1,50}$")
    node: int = Field(ge=0, lt=315)


class Delivery(Point):
    vehicle: str
    weight: float = Field(2, gt=0, le=500)
    count: int = Field(1, gt=0, le=100)
    service: int = Field(80, ge=1, le=7200)
    deadline: int = Field(2400, ge=0, le=86400)
    earliest: int = Field(0, ge=0, le=86400)
    priority: int = Field(1, ge=1, le=5)
    accessible: bool = True
    requested_bay: str | None = None
    requested_start: int = Field(0, ge=0, le=86400)


class Bay(Point):
    capacity: int = Field(1, ge=1, le=5)
    search: int = Field(90, ge=0, le=1200)
    probability: float = Field(0.8, ge=0, le=1)
    closed: bool = False


class Van(Point):
    carrier: str
    ready: int = Field(0, ge=0)
    capacity: float = 60
    disabled: bool = False


def n(x, y):
    return x + 21 * y


coords = [
    [
        17.724 + (i // 21 - 7 + (i % 21 - 10) * 0.18) * 0.000355,
        83.305 + (i % 21 - 10 - (i // 21 - 7) * 0.18) * 0.000373,
    ]
    for i in range(315)
]
walk = nx.Graph()
road = nx.DiGraph()
for i in range(315):
    for j in ([i + 1] if i % 21 < 20 else []) + ([i + 21] if i < 294 else []):
        walk.add_edge(i, j)
        road.add_edge(i, j)
        if i // 21 % 4 or j - i == 21:
            road.add_edge(j, i)


@lru_cache(None)
def matrix(drive, a):
    return nx.single_source_shortest_path(road if drive else walk, a)


def path(a, b, drive=False):
    return matrix(drive, a)[b]


def dist(a, b, drive=False):
    return 40 * (len(path(a, b, drive)) - 1)


def preset(i):
    return Config(
        scenario=i,
        **[
            {},
            dict(traffic=3, parking=1.6),
            dict(bays=3),
            {},
            {},
            dict(customers=40),
            dict(customers=8, bays=2, vehicles=2),
            dict(customers=2, bays=2, vehicles=2),
            dict(customers=4, bays=3, vehicles=2, meters=320),
        ][i],
    )


def generate(c):
    r = Random(c.seed)
    hero = c.scenario in (7, 8)
    spots = [(6, 7), (10, 7), (15, 10), (14, 4), (5, 11), (9, 3), (17, 7), (3, 4)]
    bays = [
        Bay(
            id=f"P{i + 1:02}",
            node=n(*p),
            search=0 if hero else 75 + i * 12,
            probability=0.95 - i * 0.06,
        )
        for i, p in enumerate(spots[: c.bays])
    ]
    vans = [
        Van(
            id=f"V{i + 1:02}",
            carrier="ABCD"[i % c.carriers],
            node=(bays[0].node if i == 0 else n(2, 7))
            if hero
            else n(1, 4)
            if i % 2 == 0
            else n(19, 11),
            ready=180 * i - 32 if hero and i else 0,
        )
        for i in range(c.vehicles)
    ]
    ds = []
    used = set()
    for i in range(c.customers):
        v = vans[i % len(vans)]
        x, y = spots[((i // len(vans) // 3) + (i % len(vans) // 2) * 2) % len(bays)]
        for _ in range(40):
            a = n(
                x + (r.randint(-1, 1) if _ < 8 else r.randint(-2, 2)),
                y + (r.randint(-1, 1) if _ < 8 else r.randint(-2, 2)),
            )
            if a not in used and a not in [b.node for b in bays]:
                break
        used.add(a)
        ds.append(
            Delivery(
                id=f"D{i + 1:02}",
                vehicle=v.id,
                node=n(7, 7) if hero else a,
                service=(536 if i == 0 else 356) if hero else r.randrange(45, 125),
                deadline=3000 if hero else r.randrange(850, 2700),
                weight=round(r.uniform(0.6, 3.6), 1),
            )
        )
    if c.scenario == 8:
        for d, node in zip(ds, [n(7, 7), n(7, 7), n(16, 10), n(16, 10)]):
            d.node = node
            if d.id in ("D03", "D04"):
                d.service = 720
    return vans, bays, ds
