from .main import *
from pathlib import Path
import pandas as pd


def measure():
    records = []
    for i in range(6):
        c = preset(i)
        c.variation = 0.15
        c.uncertainty = 180
        for seed in range(42, 45):
            c.seed = seed
            for r in init(c)["runs"]:
                records.append(
                    dict(
                        scenario=names[i], seed=seed, method=r["method"], **r["metrics"]
                    )
                )
    df = pd.DataFrame(records)
    df.to_csv("docs/results.csv", index=False)
    print(
        df.groupby(["scenario", "method"])[["total", "wait", "unserved"]]
        .mean()
        .round(1)
        .to_string()
    )


if __name__ == "__main__":
    measure()
