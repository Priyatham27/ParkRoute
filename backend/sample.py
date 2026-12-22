"""Fetch only the three public Amazon challenge example inputs."""

import json
import os
from pathlib import Path
from urllib.request import urlopen

BASE = "https://amazon-last-mile-challenges.s3.amazonaws.com/almrrc2021/almrrc2021-data-training/model_apply_inputs/"
FOLDER = Path(
    os.getenv("PARKROUTE_AMAZON_DIR", Path(__file__).resolve().parent / "sample_data")
)
FILES = ("new_route_data.json", "new_package_data.json", "new_travel_times.json")


def download(folder=FOLDER):
    folder.mkdir(parents=True, exist_ok=True)
    ids = None
    for name in FILES:
        path = folder / name
        if not path.exists():
            with urlopen(BASE + name, timeout=45) as f:
                raw = f.read(40000001)
            if len(raw) > 40000000:
                raise ValueError("Sample exceeds download bound")
            data = json.loads(raw)
        else:
            data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or not data or (ids and ids != set(data)):
            raise ValueError("Mismatched sample route IDs")
        ids = set(data)
        if not path.exists():
            path.write_bytes(raw)
        print(name, len(ids), path.stat().st_size)


if __name__ == "__main__":
    download()
