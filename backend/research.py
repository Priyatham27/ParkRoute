"""Historical-only service imputation. No dispatcher or provider inputs."""

import gzip
import json
import math
import os
from pathlib import Path
from functools import lru_cache
from statistics import median
from threading import Lock

import numpy as np
from fastapi import HTTPException
from pydantic import Field

from .amazon import extract
from .domain import Model
from .sample import FOLDER

FEATURES = [
    "Package count",
    "Total volume",
    "Max volume",
    "Longest side",
    "Mean volume",
    "Volume SD",
]
NAMES = ["Global median", "Count median", "Random forest"]


class Estimate(Model):
    count: int = Field(ge=1, le=500)
    depth_cm: float = Field(gt=0, le=2000)
    height_cm: float = Field(gt=0, le=2000)
    width_cm: float = Field(gt=0, le=2000)


def features(dimensions):
    volumes = []
    longest = 0
    for d in dimensions:
        sizes = [d.get(k) for k in ("depth_cm", "height_cm", "width_cm")]
        if not all(
            isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in sizes
        ):
            return [len(dimensions)] + [np.nan] * 5
        volumes.append(math.prod(sizes))
        longest = max(longest, *sizes)
    return [
        len(dimensions),
        sum(volumes),
        max(volumes),
        longest,
        np.mean(volumes),
        np.std(volumes),
    ]


def fit(x, y):
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline

    forest = make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True),
        RandomForestRegressor(n_estimators=60, random_state=42, n_jobs=1),
    ).fit(x, y)
    by_count = {n: float(median(y[x[:, 0] == n])) for n in np.unique(x[:, 0])}
    base = float(median(y))

    def predict(z):
        return np.array(
            [
                np.full(len(z), base),
                [by_count.get(n, base) for n in z[:, 0]],
                forest.predict(z),
            ]
        )

    return predict, forest[-1].feature_importances_


def evaluate(x, y, groups):
    from sklearn.model_selection import LeaveOneGroupOut

    predictions = np.empty((3, len(y)))
    for train, test in LeaveOneGroupOut().split(x, y, groups):
        assert not set(groups[train]).intersection(groups[test])
        predict, _ = fit(x[train], y[train])
        predictions[:, test] = predict(x[test])
    scores = []
    for name, values in zip(NAMES, predictions):
        err = np.abs(y - values)
        scores.append(
            {
                "name": name,
                "mae": float(err.mean()),
                "rmse": float(np.sqrt(np.mean(err**2))),
                "med": float(np.median(err)),
            }
        )
    return scores


def train(folder):
    return _train(extract(folder, 20), check_matrix=True)


def _train(dataset, *, check_matrix):
    routes = {}
    x = []
    y = []
    groups = []
    missing = packages = windows = records = 0
    for route in dataset:
        rid = route["id"]
        matrix = route.get("travel_times")
        if check_matrix and not matrix:
            raise ValueError("Missing matrix")
        rows = []
        for code, s in route["stops"].items():
            if not s["package_count"]:
                continue
            if check_matrix and code not in matrix:
                raise ValueError("Missing travel times")
            records += 1
            rows.append(dict(id=code, **s))
            packages += s["package_count"]
            windows += sum(
                not (w.get("start_time_utc") and w.get("end_time_utc"))
                for w in s["windows"]
            )
            target = s["planned_service_seconds"]
            if target is None or target < 0:
                missing += 1
                continue
            x.append(features(s["dimensions"]))
            y.append(target)
            groups.append(rid)
        routes[rid] = rows
    x = np.array(x, dtype=float)
    y = np.array(y, dtype=float)
    scores = evaluate(x, y, np.array(groups))
    best = min(range(len(scores)), key=lambda i: scores[i]["mae"])
    predict, importance = fit(x, y)
    low, high = np.nanmin(x, axis=0), np.nanmax(x, axis=0)

    def estimate(body):
        z = np.array([features([body.model_dump()] * body.count)])
        outside = bool(np.any((z < low) | (z > high))) or body.count not in x[:, 0]
        return {
            "seconds": float(predict(z)[best, 0]),
            "outside": outside,
            "method": NAMES[best],
        }

    report = {
        "routes": {k: len(v) for k, v in routes.items()},
        "records": records,
        "packages": packages,
        "used": len(y),
        "missing": missing,
        "missing_dimensions": int(np.isnan(x).any(axis=1).sum()),
        "missing_windows": windows,
        "scores": scores,
        "selected": NAMES[best],
        "importance": dict(zip(FEATURES, importance.tolist())),
    }
    return report, routes, estimate


lock = Lock()


@lru_cache(maxsize=1)
def trained():
    # Railway deployments omit the ignored raw downloads. Keep explicitly
    # configured datasets authoritative, including errors in custom input.
    if os.getenv("PARKROUTE_AMAZON_DIR") or (FOLDER / "new_route_data.json").is_file() or (FOLDER / "route_data.json").is_file():
        return train(FOLDER)
    with gzip.open(Path(__file__).with_name("fixtures") / "service_stops.json.gz", "rt", encoding="utf8") as f:
        return _train(json.load(f)["routes"], check_matrix=False)


def get_data():
    with lock:
        try:
            return trained()
        except (ValueError, KeyError, OSError, TypeError) as e:
            raise HTTPException(
                503,
                "Historical sample unavailable or incomplete. Run python -m backend.sample and restart.",
            ) from e


def install_research(app):
    @app.get("/api/research/service")
    def report():
        return get_data()[0]

    @app.get("/api/research/routes/{route}")
    def inspect(route: str):
        rows = get_data()[1].get(route)
        if rows is None:
            raise HTTPException(404, "Unknown historical route")
        return rows

    @app.post("/api/research/estimate")
    def estimate(body: Estimate):
        return get_data()[2](body)


if __name__ == "__main__":
    import json

    print(json.dumps(trained()[0], indent=2))
