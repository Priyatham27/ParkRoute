import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .research import Estimate, features, train


def test_sample():
    with TemporaryDirectory() as folder:
        check_sample(Path(folder))


def check_sample(tmp_path):
    dim = {"height_cm": 2, "depth_cm": 3, "width_cm": 4}
    route = {k: {"stops": {"A": {"type": "Dropoff"}}} for k in ("r1", "r2", "r3")}
    packages = {
        k: {
            "A": {
                "p": {
                    "dimensions": dim,
                    "time_window": {"start_time_utc": float("nan")},
                    "planned_service_time_seconds": t,
                }
            }
        }
        for k, t in zip(route, (10, 20, 30))
    }
    times = {k: {"A": {"A": 0}} for k in route}
    for name, data in zip(
        ("route_data", "package_data", "travel_times"), (route, packages, times)
    ):
        (tmp_path / ("new_" + name + ".json")).write_text(json.dumps(data))
    report, routes, predict = train(tmp_path)
    assert report["records"] == report["missing_windows"] == 3
    assert routes["r1"][0]["weight_kg"] is None
    assert report["scores"][0]["mae"] == 10
    assert predict(Estimate(count=5, **dim))["outside"]
    assert features([dict(dim, planned_service_time_seconds=400)]) == features([dim])
    assert np.isnan(features([{}])[1])


def test_bundled_evaluation_without_raw_downloads(tmp_path, monkeypatch):
    from . import research

    monkeypatch.delenv("PARKROUTE_AMAZON_DIR", raising=False)
    monkeypatch.setattr(research, "FOLDER", tmp_path)
    report, routes, predict = research.trained.__wrapped__()
    assert len(routes) == 13 and report["used"] > 0 and len(report["scores"]) == 3
    assert predict(Estimate(count=1, depth_cm=15, height_cm=8, width_cm=12))["seconds"] >= 0
