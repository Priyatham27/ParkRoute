import pytest
from .main import *


@pytest.mark.parametrize("scenario", range(8))
def test_routes(scenario):
    c = preset(scenario)
    assert generate(c) == generate(c)
    s = init(c)
    vs, bs, ds = s["data"]
    assert len(s["runs"]) == 4
    for run in s["runs"]:
        rows = run["rows"]
        assert sorted([i for x in rows for i in x["ids"]] + run["missing"]) == sorted(
            d.id for d in ds
        )
        for x in rows:
            assert x["weight"] <= c.kg and x["walk_m"] <= c.meters
            assert x["foot"][0] == x["foot"][-1] == x["route"][-1]
            assert x["service"] == sum(find(ds, i).service for i in x["ids"])
            assert x["end"] - x["depart"] == sum(
                x[k]
                for k in ["drive", "delay", "wait", "service", "walking", "parking"]
            )
            assert not find(bs, x["bay"]).closed
            assert x["lane"] < find(bs, x["bay"]).capacity
            for y in rows:
                if x != y and (x["bay"], x["lane"]) == (y["bay"], y["lane"]):
                    assert x["end"] <= y["start"] or y["end"] <= x["start"]


def test_slots():
    b = Bay(id="P", node=0)
    rows = [dict(bay="P", start=10, end=20, lane=0)]
    assert slot(rows, b, 0, 10) == (0, 0)
    assert slot(rows, b, 11, 1) == (20, 0)
    b.capacity = 2
    assert slot(rows, b, 11, 1) == (11, 1)


def test_hero():
    s = init(preset(7))
    assert [(x["start"], x["end"]) for x in s["runs"][3]["rows"]] == [
        (0, 600),
        (600, 1020),
    ]
    event(s, Event(kind="delay"))
    assert [[x["start"] for x in r["rows"]] for r in s["runs"][2:]] == [
        [600, 1020],
        [180, 720],
    ]
    assert s["runs"][3]["metrics"]["wait"] == 0
    event(s, Event(kind="block"))
    assert all(x["bay"] == "P02" for x in s["runs"][3]["rows"])


def test_active():
    s = init(preset(7))
    s["now"] = 100
    event(s, Event(kind="extend", minutes=2))
    assert s["runs"][3]["rows"][0]["end"] == 720
    event(s, Event(kind="block"))
    assert s["runs"][3]["rows"][0]["bay"] == "P01"
    assert s["runs"][3]["rows"][1]["bay"] == "P02"
    s["now"] = 750
    event(s, Event(kind="restore"))
    assert s["runs"][3]["rows"][0]["end"] == 720


@pytest.mark.parametrize(
    "reason", ["heavy", "closed", "breakdown", "inaccessible", "expired", "distance"]
)
def test_infeasible(reason):
    c = Config(customers=1, strict=True)
    d = generate(c)
    vs, bs, ds = d
    if reason == "heavy":
        ds[0].weight = 11
    if reason == "closed":
        for b in bs:
            b.closed = True
    if reason == "breakdown":
        vs[0].disabled = True
    if reason == "inaccessible":
        ds[0].accessible = False
    if reason == "expired":
        ds[0].deadline = 0
    if reason == "distance":
        c.meters = 0
    assert solve(c, d, 4)["missing"] == ["D01"]


def test_identical():
    c = Config(customers=2, vehicles=1, parking=0)
    d = generate(c)
    d[2][1].node = d[2][0].node
    r = solve(c, d, 4)
    assert r["metrics"]["parking"] == 0 and not r["missing"]


def test_empty():
    assert init(Config(customers=0))["runs"][3]["metrics"]["total"] == 0


def test_csv():
    with pytest.raises((KeyError, ValueError)):
        imported("bogus", [])


def test_statistics():
    s = init(preset(7))
    assert s["runs"][3]["metrics"]["gap"] == 420
    assert s["runs"][3]["metrics"]["p90"] == 378


def test_offline():
    assert "synthetic" in view(init(Config()))["source"]
    assert dist(1, 0, True) > dist(1, 0)
