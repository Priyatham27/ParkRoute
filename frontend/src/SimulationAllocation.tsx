"use client";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { call } from "./types";
import { formatDuration, formatINR } from "./fleet/types";

type SimScenario = {
  id: string;
  name: string;
  description: string;
};

type SimStrategyResult = {
  strategy: "EFFICIENCY" | "BALANCED" | "FAIRNESS";
  solver_status: string;
  warnings?: string[];
  solver_ms: number;
  served_count: number;
  unassigned_count: number;
  late_deliveries: number;
  total_lateness_seconds: number;
  parking_utilization_pct: number | null;
  metrics: {
    total_operational_time_seconds: number;
    fleet_completion_time_seconds: number;
    total_driving_seconds: number;
    total_parking_search_seconds: number;
    total_parking_wait_seconds: number;
    total_walking_seconds: number;
    total_service_seconds: number;
    total_driving_meters: number;
    total_walking_meters: number;
    cost_vs_efficiency_pct: number;
  };
  fairness: {
    earnings_gap_paise: number;
    jains_fairness_index: number | null;
    jains_status: string;
    delivery_distribution: Record<string, number>;
    workload_distribution_seconds: Record<string, number>;
    earnings_per_hour_paise: Record<string, number>;
  };
  driver_plans: {
    driver_id: string;
    driver_name: string;
    color: string;
    assigned_deliveries: number;
    estimated_working_seconds: number;
    expected_earnings_paise: number;
  }[];
  visits: {
    driver_id: string;
    bay_id: string;
    lane_index: number;
    stop_ids: string[];
    start_offset_s: number;
    end_offset_s: number;
    wait_seconds: number;
  }[];
};

type SimComparisonResponse = {
  label: string;
  scenario_id: string;
  seed: number;
  earning_rate_paise: number;
  deliveries_count: number;
  strategies: Record<"EFFICIENCY" | "BALANCED" | "FAIRNESS", SimStrategyResult>;
  dynamic_followup: {
    served_count: number;
    fairness: { earnings_gap_paise: number; jains_fairness_index: number | null };
    metrics: { total_operational_time_seconds: number };
  } | null;
};

const SCENARIOS: SimScenario[] = [
  {
    id: "efficiency_vs_fairness",
    name: "Efficiency versus earnings fairness",
    description: "Measures exact cost vs equality tradeoff across 0%, +10%, and +25% budgets.",
  },
  {
    id: "unequal_workload",
    name: "Unequal workload distribution",
    description: "Clustered demand near two bays skews pure efficiency unless balanced.",
  },
  {
    id: "three_drivers_limited_parking",
    name: "Three drivers competing for limited parking",
    description: "Shared M4 parking coordination with scarce bay capacity.",
  },
  {
    id: "driver_breakdown",
    name: "Driver breakdown & recovery",
    description: "One driver unavailable; tests redistribution across remaining vehicles.",
  },
  {
    id: "dynamic_reassignment",
    name: "Dynamic parcel reassignment",
    description: "Compares baseline plan and dynamic urgent stop injection.",
  },
  {
    id: "high_density_clusters",
    name: "High-density delivery clusters",
    description: "20 clustered deliveries across 4 bays testing multi-visit circuits.",
  },
];

export function SimulationAllocation() {
  const [scenarioId, setScenarioId] = useState("efficiency_vs_fairness");
  const [seed, setSeed] = useState(42);
  const [traffic, setTraffic] = useState(1.0);
  const [rateRupees, setRateRupees] = useState(40);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [data, setData] = useState<SimComparisonResponse | null>(null);

  async function runCompare() {
    setBusy(true);
    setError("");
    try {
      const res = await call("simulation/allocation/compare", {
        scenario_id: scenarioId,
        seed,
        traffic,
        earning_rate_paise: Math.round(rateRupees * 100),
      });
      setData(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const stratList = data
    ? ([
        data.strategies.EFFICIENCY,
        data.strategies.BALANCED,
        data.strategies.FAIRNESS,
      ] as const)
    : [];

  const timeChart = stratList.map((r) => ({
    name: r.strategy,
    Drive: r.metrics.total_driving_seconds,
    Search: r.metrics.total_parking_search_seconds,
    Wait: r.metrics.total_parking_wait_seconds,
    Walk: r.metrics.total_walking_seconds,
    Service: r.metrics.total_service_seconds,
  }));

  const tradeoffChart = stratList.map((r) => ({
    name: r.strategy,
    CostPctAboveEff: r.metrics.cost_vs_efficiency_pct,
    JainPct: r.fairness.jains_fairness_index !== null ? +(r.fairness.jains_fairness_index * 100).toFixed(1) : null,
    UtilPct: r.parking_utilization_pct,
  }));

  const driverNames = data
    ? data.strategies.EFFICIENCY.driver_plans.map((p) => p.driver_id)
    : [];
  const driverEarningsChart = driverNames.map((did) => ({
    name: did,
    EFFICIENCY:
      (data!.strategies.EFFICIENCY.driver_plans.find((p) => p.driver_id === did)
        ?.expected_earnings_paise || 0) / 100,
    BALANCED:
      (data!.strategies.BALANCED.driver_plans.find((p) => p.driver_id === did)
        ?.expected_earnings_paise || 0) / 100,
    FAIRNESS:
      (data!.strategies.FAIRNESS.driver_plans.find((p) => p.driver_id === did)
        ?.expected_earnings_paise || 0) / 100,
  }));

  const driverWorkChart = driverNames.map((did) => ({
    name: did,
    EFFICIENCY:
      data!.strategies.EFFICIENCY.driver_plans.find((p) => p.driver_id === did)
        ?.estimated_working_seconds || 0,
    BALANCED:
      data!.strategies.BALANCED.driver_plans.find((p) => p.driver_id === did)
        ?.estimated_working_seconds || 0,
    FAIRNESS:
      data!.strategies.FAIRNESS.driver_plans.find((p) => p.driver_id === did)
        ?.estimated_working_seconds || 0,
  }));

  return (
    <article style={{ marginTop: 18 }}>
      <div className="bar">
        <div>
          <h2>Fleet Allocation Strategy Comparison (CP-SAT Shared Parking · Synthetic Graph)</h2>
          <small>
            Isolates Efficiency vs Balanced (≤10%) vs Fairness (≤25%) on identical simulated inputs
            using CP-SAT lane scheduling (separate from the M1–M4 benchmark above).
            All earnings below are projected/simulated and never touch live records.
          </small>
        </div>
        <button className="primary" disabled={busy} onClick={runCompare}>
          {busy ? "Comparing strategies…" : "Compare Allocation Strategies"}
        </button>
      </div>

      <div className="bar" style={{ gap: 10 }}>
        <label>
          Scenario
          <select value={scenarioId} onChange={(e) => setScenarioId(e.target.value)}>
            {SCENARIOS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Seed
          <input
            type="number"
            value={seed}
            min={0}
            onChange={(e) => setSeed(Number(e.target.value))}
          />
        </label>
        <label>
          Traffic
          <input
            type="number"
            step="0.1"
            min="0.2"
            max="5"
            value={traffic}
            onChange={(e) => setTraffic(Number(e.target.value))}
          />
        </label>
        <label>
          Rate (₹/stop)
          <input
            type="number"
            min={0}
            value={rateRupees}
            onChange={(e) => setRateRupees(Number(e.target.value))}
          />
        </label>
      </div>
      <p>{SCENARIOS.find((s) => s.id === scenarioId)?.description}</p>
      {error && <p className="warning">{error}</p>}

      {data && (
        <>
          <p>
            <strong>{data.label}</strong> · {data.deliveries_count} simulated stops · Seed {data.seed}
          </p>
          {stratList.map(r => r.warnings?.map(w => (
            <p className="warning" key={r.strategy + w}>{r.strategy} {w}</p>
          )))}
          <div className="overflow-auto">
            <table>
              <thead>
                <tr>
                  <th>Strategy</th>
                  <th>Status</th>
                  <th>Served</th>
                  <th>Op Time</th>
                  <th>+Cost vs Eff</th>
                  <th>Finish</th>
                  <th>Drive / Walk</th>
                  <th>Wait</th>
                  <th>Late</th>
                  <th>Util %</th>
                  <th>Earnings Gap</th>
                  <th>Jain&apos;s Index</th>
                </tr>
              </thead>
              <tbody>
                {stratList.map((r) => (
                  <tr key={r.strategy}>
                    <td>
                      <strong>{r.strategy}</strong>
                    </td>
                    <td>{r.solver_status}</td>
                    <td>
                      {r.served_count} / {data.deliveries_count}
                    </td>
                    <td>{formatDuration(r.metrics.total_operational_time_seconds)}</td>
                    <td>+{r.metrics.cost_vs_efficiency_pct}%</td>
                    <td>{formatDuration(r.metrics.fleet_completion_time_seconds)}</td>
                    <td>
                      {(r.metrics.total_driving_meters / 1000).toFixed(2)} km /{" "}
                      {r.metrics.total_walking_meters} m
                    </td>
                    <td>{formatDuration(r.metrics.total_parking_wait_seconds)}</td>
                    <td>{r.late_deliveries}</td>
                    <td>{r.parking_utilization_pct !== null ? `${r.parking_utilization_pct}%` : "Unavailable"}</td>
                    <td>{formatINR(r.fairness.earnings_gap_paise)}</td>
                    <td>{r.fairness.jains_fairness_index ?? "Unavailable"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="plots" style={{ marginTop: 14 }}>
            <article>
              <h2>Operational Time Breakdown by Strategy (s)</h2>
              <ResponsiveContainer width="100%" height={210}>
                <BarChart data={timeChart}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="name" stroke="var(--muted)" />
                  <YAxis stroke="var(--muted)" />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="Drive" stackId="a" fill="#3b82f6" />
                  <Bar dataKey="Search" stackId="a" fill="#f59e0b" />
                  <Bar dataKey="Wait" stackId="a" fill="#ef4444" />
                  <Bar dataKey="Walk" stackId="a" fill="#a855f7" />
                  <Bar dataKey="Service" stackId="a" fill="#14b8a6" />
                </BarChart>
              </ResponsiveContainer>
            </article>

            <article>
              <h2>Simulated Projected Earnings by Driver (₹)</h2>
              <ResponsiveContainer width="100%" height={210}>
                <BarChart data={driverEarningsChart}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="name" stroke="var(--muted)" />
                  <YAxis stroke="var(--muted)" />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="EFFICIENCY" fill="#3b82f6" />
                  <Bar dataKey="BALANCED" fill="#14b8a6" />
                  <Bar dataKey="FAIRNESS" fill="#f59e0b" />
                </BarChart>
              </ResponsiveContainer>
            </article>

            <article>
              <h2>Workload Distribution by Driver (s)</h2>
              <ResponsiveContainer width="100%" height={210}>
                <BarChart data={driverWorkChart}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="name" stroke="var(--muted)" />
                  <YAxis stroke="var(--muted)" />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="EFFICIENCY" fill="#3b82f6" />
                  <Bar dataKey="BALANCED" fill="#14b8a6" />
                  <Bar dataKey="FAIRNESS" fill="#f59e0b" />
                </BarChart>
              </ResponsiveContainer>
            </article>

            <article>
              <h2>Efficiency vs Fairness & Bay Utilization (%)</h2>
              <ResponsiveContainer width="100%" height={210}>
                <BarChart data={tradeoffChart}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="name" stroke="var(--muted)" />
                  <YAxis stroke="var(--muted)" />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="JainPct" name="Jain Fairness %" fill="#14b8a6" />
                  <Bar dataKey="CostPctAboveEff" name="+Cost vs Eff %" fill="#f59e0b" />
                  <Bar dataKey="UtilPct" name="Bay Util %" fill="#3b82f6" />
                </BarChart>
              </ResponsiveContainer>
            </article>
          </div>

          {data.dynamic_followup && (
            <p className="accent">
              Dynamic urgent stop injection (Balanced): Served {data.dynamic_followup.served_count} stops ·
              Op time {formatDuration(data.dynamic_followup.metrics.total_operational_time_seconds)} ·
              Jain&apos;s index {data.dynamic_followup.fairness.jains_fairness_index ?? "N/A"}
            </p>
          )}
        </>
      )}
    </article>
  );
}
