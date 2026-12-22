"""Extract historical routes independently of the synthetic curb graph."""

import argparse
import json
from itertools import islice, pairwise
from pathlib import Path
import ijson


def records(folder, stem):
    file = folder / (stem + ".json")
    if not file.exists():
        file = folder / ("new_" + stem + ".json")
    if file.exists():
        with file.open("rb") as f:
            if file.name.startswith("new_"):
                yield from json.load(f, parse_constant=lambda _: None).items()
                return
            yield from ijson.kvitems(f, "", use_float=True)


def extract(folder, limit=1):
    routes = dict(islice(records(folder, "route_data"), limit))
    if not routes:
        raise ValueError("No routes in route_data.json")

    def subset(stem):
        result = {}
        for k, v in records(folder, stem):
            if k in routes:
                result[k] = v
            if len(result) == len(routes):
                break
        return result

    packages = subset("package_data")
    times = subset("travel_times")
    actual = subset("actual_sequences")
    for key, r in routes.items():
        stops = {}
        for code, point in (r.get("stops") or {}).items():
            parcels = (packages.get(key) or {}).get(code) or {}
            durations = [
                p.get("planned_service_time_seconds") for p in parcels.values()
            ]
            stops[code] = dict(
                latitude=point.get("lat"),
                longitude=point.get("lng", point.get("lon")),
                type=point.get("type"),
                package_count=len(parcels) or None,
                dimensions=[p.get("dimensions") or {} for p in parcels.values()],
                windows=[p.get("time_window") or {} for p in parcels.values()],
                weight_kg=None,
                planned_service_seconds=sum(durations)
                if durations and all(isinstance(t, (int, float)) for t in durations)
                else None,
            )
        order = actual.get(key) or {}
        seq = order.get("actual", order)
        sequence = (
            sorted(seq, key=seq.get)
            if isinstance(seq, dict) and all(isinstance(i, int) for i in seq.values())
            else []
        )
        matrix = times.get(key) or {}
        legs = [matrix.get(a, {}).get(b) for a, b in pairwise(sequence)]
        yield dict(
            id=key,
            source="User-provided Amazon schema • locations obfuscated • no curb match",
            stops=stops,
            sequence=sequence,
            travel_times=matrix,
            sequence_drive_seconds=sum(legs)
            if legs and all(isinstance(t, (float, int)) for t in legs)
            else None,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--limit", type=int, choices=range(1, 21), default=1)
    args = p.parse_args()
    print(json.dumps(list(extract(args.folder, args.limit)), indent=2))
