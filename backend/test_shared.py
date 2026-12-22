from . import main as m
from fastapi.testclient import TestClient


def test_load():
    v = m.Van(id="V", carrier="A", node=151)
    ds = [m.Delivery(id=f"d{i}", node=151, vehicle="V", weight=10) for i in range(7)]
    s = m.init(m.Config(), ([v], [m.Bay(id="X", node=151, search=0)], ds))
    s["now"] = 1
    m.update(s, "refresh")
    assert s["runs"][3]["missing"] == ["d6"]


def test_hold():
    s = m.init(m.preset(7))
    m.event(s, m.Event(kind="delay", vehicle="V02"))
    s["now"] = 1
    m.event(s, m.Event(kind="risk"))
    assert (
        next(x for x in s["runs"][3]["rows"] if x["vehicle"] == "V02")["arrival"] >= 900
    )


def test_ghost():
    s = m.init(m.preset(7))
    m.event(s, m.Event(kind="breakdown"))
    assert s["runs"][2]["metrics"]["wait"] == 0


def test_clock():
    c = TestClient(
        m.app, headers={"Authorization": "Bearer " + getattr(m, "ADMIN", "test")}
    )
    c.post("/api/scenarios/load", json={"scenario": 7})
    c.post("/api/simulation/start")
    for _ in range(2):
        assert c.post("/api/simulation/step", json={"tick": True}).json()["now"] == 0
    c.post("/api/simulation/pause")


def test_snapshot():
    assert m.restore()["state_version"] == m.state["state_version"]
