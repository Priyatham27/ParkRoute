import { useState } from "react";
import { call } from "./types";
type Report = {
  routes: Record<string, number>;
  records: number;
  packages: number;
  used: number;
  missing: number;
  missing_dimensions: number;
  missing_windows: number;
  selected: string;
  importance: Record<string, number>;
  scores: { name: string; mae: number; rmse: number; med: number }[];
};
type Row = {
  id: string;
  package_count: number;
  planned_service_seconds: number | null;
  dimensions: { depth_cm: number; height_cm: number; width_cm: number }[];
  windows: { start_time_utc: string | null; end_time_utc: string | null }[];
};
export default function Historical() {
  const [r, set] = useState<Report>(),
    [rows, show] = useState<Row[]>([]),
    [error, warn] = useState(""),
    [busy, wait] = useState(false),
    [result, out] = useState("");
  async function run(task: () => Promise<void>) {
    wait(true);
    warn("");
    try {
      await task();
    } catch (e) {
      warn((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <h1>Service Time Estimation</h1>
      <p>
        Historical ·{" "}
        <a href="https://registry.opendata.aws/amazon-last-mile-challenges/">
          Amazon Last Mile Routing Research Challenge 2021
        </a>{" "}
        · model apply sample ·{" "}
        <a href="https://creativecommons.org/licenses/by-nc/4.0/">
          CC BY-NC 4.0
        </a>{" "}
        · Aggregated by stop. No live dispatch inputs.
      </p>
      <p>
        Impute missing planned service seconds. Actual service, parking
        occupancy and package weight are unknown. For grid benchmarks choose
        Simulation → Research Lab.
      </p>
      {!r && (
        <button
          disabled={busy}
          onClick={() => run(async () => set(await call("research/service")))}
        >
          {busy ? "Evaluating routes…" : "Load historical evaluation"}
        </button>
      )}
      <p role="alert">{error}</p>
      {r && (
        <>
          <div className="opGrid">
            <div className="opPanel">
              <h2>Held-out route errors · seconds</h2>
              <p>
                {Object.keys(r.routes).length} routes · {r.records} package
                stops · {r.packages} packages · {r.used} evaluated. Missing{" "}
                {r.missing} targets, {r.missing_dimensions} stop dimension sets,{" "}
                {r.missing_windows} package windows.
              </p>
              <table>
                <thead>
                  <tr>
                    <th>Estimator</th>
                    <th>MAE</th>
                    <th>RMSE</th>
                    <th>Median AE</th>
                  </tr>
                </thead>
                <tbody>
                  {r.scores.map((v) => (
                    <tr key={v.name}>
                      <td>{v.name}</td>
                      <td>{v.mae.toFixed(2)}</td>
                      <td>{v.rmse.toFixed(2)}</td>
                      <td>{v.med.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p>
                Selected by lowest MAE · <b>{r.selected}</b>. Leave one route
                out per fold. Small sample, no independent deployment test.
              </p>
              <details>
                <summary>Forest importance · full fit</summary>
                {Object.entries(r.importance).map(([k, v]) => (
                  <p key={k}>
                    {k} · {(v * 100).toFixed(1)}%
                  </p>
                ))}
              </details>
            </div>
            <form
              className="opPanel"
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                out("");
                void run(async () => {
                  const v = await call(
                    "research/estimate",
                    Object.fromEntries([...f].map(([k, v]) => [k, Number(v)])),
                  );
                  out(
                    v.method +
                      " · " +
                      v.seconds.toFixed(1) +
                      " planned seconds" +
                      (v.outside
                        ? " · Outside training range, unreliable"
                        : ""),
                  );
                });
              }}
            >
              <h2>Historical estimate</h2>
              <p>Assumes identical dimensions per parcel.</p>
              {["count", "depth_cm", "height_cm", "width_cm"].map((k) => (
                <label key={k}>
                  {k.replace("_", " ")}
                  <input
                    required
                    name={k}
                    type="number"
                    step={k === "count" ? 1 : "any"}
                    min={k === "count" ? 1 : 0.01}
                  />
                </label>
              ))}
              <button disabled={busy}>Estimate</button>
              <p>{result}</p>
            </form>
          </div>
          <div className="opPanel">
            <h2>Inspect a historical route</h2>
            <select
              aria-label="Historical route"
              disabled={busy}
              defaultValue=""
              onChange={(e) => {
                const id = e.target.value;
                show([]);
                void run(async () => show(await call("research/routes/" + id)));
              }}
            >
              <option disabled value="">
                Choose route
              </option>
              {Object.entries(r.routes).map(([id, n]) => (
                <option key={id} value={id}>
                  {id} · {n} stops
                </option>
              ))}
            </select>
            {rows.map((x) => (
              <details key={x.id}>
                <summary>
                  {x.id} · {x.package_count} packages ·{" "}
                  {x.planned_service_seconds ?? "Unknown"} s planned
                </summary>
                {x.dimensions.map((d, i) => (
                  <p key={i}>
                    {[d.depth_cm, d.height_cm, d.width_cm]
                      .map((v) => v ?? "?")
                      .join(" × ")}{" "}
                    cm · UTC {x.windows[i].start_time_utc ?? "Unknown"} –{" "}
                    {x.windows[i].end_time_utc ?? "Unknown"}
                  </p>
                ))}
              </details>
            ))}
          </div>
        </>
      )}
    </>
  );
}
