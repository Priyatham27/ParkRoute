import json
from fastapi.testclient import TestClient
from .main import app, init, event, Event, view, Config
from .amazon import extract


def test_fixture():
    from pathlib import Path

    tmp_path = Path("backend/fixtures")
    tmp_path.mkdir(exist_ok=True)
    for k, v in {
        "route_data": dict(stops={"X": dict(lat=1, lng=2), "Y": {}}),
        "package_data": dict(Y={"p": dict(planned_service_time_seconds=46)}),
        "travel_times": {"X": {"Y": 52}},
        "actual_sequences": dict(actual={"X": 0, "Y": 1}),
    }.items():
        (tmp_path / (k + ".json")).write_text(json.dumps({"synthetic": v}))
    r = next(extract(tmp_path))
    assert r["sequence_drive_seconds"] == 52
    assert r["stops"]["Y"]["planned_service_seconds"] == 46
    assert r["stops"]["Y"]["weight_kg"] is None


def test_api():
    client = TestClient(app)
    assert client.get("/health").json()["ok"]
    assert client.post("/api/scenarios/load", json={"scenario": 7}).is_success
    assert client.post("/api/deliveries/import", json={"csv": "bad"}).status_code == 422
    assert client.post(
        "/api/reservations", json=dict(delivery_id="D01", bay="P02", start=120)
    ).is_success
    assert (
        next(x for x in client.get("/api/reservations").json() if "D01" in x["ids"])[
            "bay"
        ]
        == "P02"
    )
    assert client.patch("/api/reservations/D01", json={"cancel": True}).is_success
    assert client.post("/api/simulation/speed", json={"speed": 60}).is_success
    assert client.post("/api/simulation/step").json()["now"] == 60
    client.post("/api/scenarios/load", json={"scenario": 0})


def test_position():
    s = init(Config())
    s["now"] = 23

    def node():
        return view(s)["runs"][3]["positions"]["V01"]["node"]

    orig = node()
    event(s, Event(kind="delay"))
    assert node() == orig
    event(s, Event(kind="breakdown"))
    assert node() == orig
