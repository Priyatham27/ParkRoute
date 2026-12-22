import {
  BarChart,
  Bar,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  LineChart,
  Line,
} from "recharts";
import { State, call, methods } from "./types";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
export function download(name: string, data: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data]));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}
type Data = Record<string, string | number | null>;
function Table({ rows }: { rows: Data[] }) {
  if (!rows.length) return <p>No observations yet</p>;
  return (
    <div className="overflow-auto">
      <table>
        <thead>
          <tr>
            {Object.keys(rows[0]).map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {Object.values(r).map((v, j) => (
                <td key={j}>
                  {typeof v === "number" ? +v.toFixed(2) : (v ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Plot({
  title,
  data,
  keys,
  stack,
  line,
}: {
  title: string;
  data: Data[];
  keys: string[];
  stack?: boolean;
  line?: boolean;
}) {
  const Chart = line ? LineChart : BarChart;
  return (
    <article>
      <h2>{title}</h2>
      <small>
        {keys.map((k, i) => (
          <span key={k} style={{ color: palette[i] }}>
            {k}　
          </span>
        ))}
      </small>
      <ResponsiveContainer width="100%" height={205}>
        <Chart data={data}>
          <XAxis dataKey="name" stroke="var(--muted)" />
          <YAxis width={48} stroke="var(--muted)" />
          <Tooltip
            contentStyle={{
              background: "var(--panel)",
              borderColor: "var(--line)",
              borderRadius: 8,
            }}
          />
          {keys.map((k, i) =>
            line ? (
              <Line key={k} dataKey={k} stroke={palette[i]} />
            ) : (
              <Bar
                key={k}
                dataKey={k}
                stackId={stack ? "1" : undefined}
                fill={palette[i]}
                radius={3}
              />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    </article>
  );
}
const palette = [
  "var(--series0, #459afa)",
  "var(--series1, #27cbb0)",
  "var(--series2, #ffc271)",
  "var(--series3, #ae93ff)",
  "var(--series4, #8a9cb5)",
  "var(--series5, #f57583)",
];
export function Charts({ s }: { s: State }) {
  const [filter, set] = useState("");
  const a = s.runs.map((r) => ({
    name: "M" + r.method,
    ...r.metrics,
    ms: r.ms,
  }));
  const rows = s.runs.map((r) =>
    r.rows.filter((x) => !filter || [x.vehicle, x.carrier].includes(filter)),
  );
  const keys = a.map((x) => x.name);
  function cross(
    labels: string[],
    fn: (x: (typeof rows)[0], k: string) => number,
  ) {
    return labels.map((name) => ({
      name,
      ...Object.fromEntries(rows.map((v, i) => [keys[i], fn(v, name)])),
    }));
  }
  return (
    <>
      <article>
        <h2>Fleet totals · seconds and meters</h2>
        <Table rows={a} />
      </article>
      <div className="plots">
        <Plot
          title="Vehicle work vs fleet finish · s"
          keys={["total", "finish"]}
          data={a}
        />
        <Plot
          title="Duration breakdown · s"
          stack
          keys={["drive", "parking", "wait", "walking", "service", "delay"]}
          data={a}
        />
      </div>
      <h2>
        Visit analysis
        <select value={filter} onChange={(e) => set(e.target.value)}>
          <option value="">All carriers</option>
          {[...new Set(s.vehicles.flatMap((v) => [v.carrier, v.id]))].map(
            (v) => (
              <option key={v}>{v}</option>
            ),
          )}
        </select>
      </h2>
      <div className="plots">
        <Plot
          title="Wait distribution · seconds"
          keys={keys}
          data={cross(
            ["0", "1–60", "61–180", "181+"],
            (v, k) =>
              v.filter(
                (x) =>
                  (!x.wait
                    ? "0"
                    : x.wait <= 60
                      ? "1–60"
                      : x.wait <= 180
                        ? "61–180"
                        : "181+") === k,
              ).length,
          )}
        />
        <Plot
          title="Mean wait by carrier · s"
          keys={keys}
          data={cross(
            [...new Set(s.vehicles.map((v) => v.carrier))],
            (v, k) => {
              const g = v.filter((x) => x.carrier === k);
              return g.reduce((t, x) => t + x.wait, 0) / Math.max(1, g.length);
            },
          )}
        />
        <Plot
          title="Bay occupancy · lane seconds"
          keys={keys}
          data={cross(
            s.bays.map((b) => b.id),
            (v, k) =>
              v
                .filter((x) => x.bay === k)
                .reduce((t, x) => t + x.end - x.start, 0),
          )}
        />
        <Plot
          title="Deliveries completed · elapsed min"
          line
          keys={keys}
          data={cross(
            Array.from({ length: 11 }, (_, i) =>
              String(
                Math.ceil(
                  (i * Math.max(...s.runs.map((r) => r.metrics.finish))) / 600,
                ),
              ),
            ),
            (v, k) =>
              v
                .flatMap((x) => Object.values(x.done))
                .filter((t) => t <= 60 * +k).length,
          )}
        />
      </div>
    </>
  );
}
type Job = {
  done: number;
  total: number;
  rows: Data[];
  summary: Data[];
  error: string;
  finished: boolean;
  cancel: boolean;
};
export function Lab({ s }: { s: State }) {
  const key = "jobs-" + s.config.scenario;
  const [history, save] = useState<string[]>(() =>
    JSON.parse(localStorage.getItem(key) || "[]"),
  );
  const [id, set] = useState(history[0] || ""),
    [error, warn] = useState("");
  const { data: j, isError } = useQuery<Job>({
    queryKey: ["job", id],
    enabled: !!id,
    queryFn: () => call("benchmarks/" + id),
    refetchInterval: (q) => (q.state.data?.finished ? false : 750),
  });
  return (
    <div className="split left">
      <article>
        <h2>Experiment design</h2>
        {!!history.length && (
          <select value={id} onChange={(e) => set(e.target.value)}>
            {history.map((h) => (
              <option key={h} value={h}>
                Run {h.slice(0, 8)}
              </option>
            ))}
          </select>
        )}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            const config = { ...s.config };
            for (const [k, v] of f.entries())
              if (k !== "repetitions") config[k] = Number(v);
            try {
              const newID = (
                await call("benchmarks/run", {
                  config,
                  repetitions: +String(f.get("repetitions")),
                })
              ).id;
              const ids = [newID, ...history];
              set(newID);
              save(ids);
              localStorage.setItem(key, JSON.stringify(ids));
              warn("");
            } catch (e) {
              warn(String(e));
            }
          }}
        >
          {[
            "customers",
            "carriers",
            "vehicles",
            "bays",
            "parking",
            "uncertainty",
            "variation",
            "closure",
            "seed",
            "repetitions",
          ].map((k) => (
            <label key={k}>
              {k}
              <input
                name={k}
                type="number"
                step="any"
                defaultValue={Number(s.config[k] ?? 3)}
              />
            </label>
          ))}
          <button className="primary" disabled={!!j && !j.finished}>
            Run M1 – M4
          </button>
        </form>
        {error}
      </article>
      <div>
        <article>
          <h2>Paired scenarios</h2>
          <p>
            Each seed shares demand and dispatch shocks. M1 routes single stops
            by driving time. M2 groups customers independently. M3 protects
            advance slots. M4 releases future slots when conditions change.
          </p>
          <p>
            Use 3 repetitions for a quick check or 30 for a longer run. Duration
            statistics use feasible runs in seconds. P90 is averaged across
            runs. Improvement compares total vehicle work against M1 only on
            paired, fully served seeds (%). Synthetic results only.
          </p>
        </article>
        {isError && "Job unavailable"}
        {j && (
          <article>
            <h2>
              {j.cancel
                ? "Cancelled"
                : j.finished
                  ? "Finished"
                  : "Running M1–M4"}{" "}
              · {j.done} / {j.total}
            </h2>
            <progress value={j.done} max={j.total} />
            {!j.finished && (
              <button onClick={() => call("benchmarks/" + id + "/cancel", {})}>
                Cancel
              </button>
            )}
            {j.error}
            <Table rows={j.summary} />
            {j.rows.length > 0 && (
              <>
                <button
                  onClick={() => download("results.json", JSON.stringify(j))}
                >
                  JSON
                </button>
                <button
                  onClick={() =>
                    download(
                      "results.csv",
                      [Object.keys(j.rows[0]), ...j.rows.map(Object.values)]
                        .map((v) => v.join(","))
                        .join("\n"),
                    )
                  }
                >
                  CSV
                </button>
                <Table rows={j.rows} />
              </>
            )}
          </article>
        )}
      </div>
    </div>
  );
}
