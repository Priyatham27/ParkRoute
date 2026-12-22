"use client";
import Workspace from "../Workspace";
import { DriverPanel, AdminGate } from "../DriverPanel";
import { DisplayTools, useAppearance } from "../DisplayTools";
import dynamic from "next/dynamic";
import { useState, useEffect, useRef } from "react";
import { create } from "zustand";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import { motion } from "motion/react";
import {
  LayoutDashboard,
  Route,
  Radio,
  CalendarClock,
  ChartNoAxesCombined,
  FlaskConical,
  Settings,
  PanelLeft,
  TriangleAlert,
  Ellipsis,
  RotateCcw,
  Zap,
  MapPin,
  Truck,
  Package,
  Clock3,
  Timer,
  CircleParking,
  Target,
  ChevronRight,
  Play,
  Pause,
  StepForward,
  Activity,
  X,
} from "lucide-react";
import { State, Row, Config, call, minutes, colors, methods } from "../types";
import { Charts, Lab, download } from "../Research";
import { SimulationAllocation } from "../SimulationAllocation";
const MapView = dynamic(() => import("../Map"), { ssr: false });
const pages = [
  "Overview",
  "Route Optimizer",
  "Live Simulation",
  "Bay Reservations",
  "Analytics",
  "Research Lab",
  "Settings",
];
const icons = [
  LayoutDashboard,
  Route,
  Radio,
  CalendarClock,
  ChartNoAxesCombined,
  FlaskConical,
  Settings,
];
const useNav = create<{ page: number; go: (page: number) => void }>((set) => ({
  page: 0,
  go: (page) => set({ page }),
}));
const query = new QueryClient();
export default function Page() {
  return (
    <QueryClientProvider client={query}>
      <AdminGate>
        <Workspace>
          <Console />
        </Workspace>
      </AdminGate>
    </QueryClientProvider>
  );
}
function Console() {
  const appearance = useAppearance();
  const { page, go } = useNav();
  const [mini, toggle] = useState(false),
    [method, choose] = useState(3),
    [vehicle, select] = useState(""),
    [bay, pick] = useState(""),
    [delay, setDelay] = useState(12),
    [detail, inspect] = useState<Row>(),
    [error, warn] = useState(""),
    [busy, setBusy] = useState(false),
    [osm, tiles] = useState(true);
  const more = useRef<HTMLDialogElement>(null);
  function navigate(i: number) {
    more.current?.close();
    go(i);
    window.scrollTo(0, 0);
  }
  function setMap(enabled: boolean) {
    tiles(enabled);
    localStorage.setItem("parkroute.map", enabled ? "osm" : "grid");
  }
  const guard = useRef(false);
  const {
    data: s,
    isError,
    refetch,
  } = useQuery<State>({
    queryKey: ["state"],
    queryFn: () => call("simulation/state"),
    retry: 1,
    refetchOnWindowFocus: false,
  });
  async function send(action: string, p: unknown = {}, verb = "POST") {
    if (guard.current) return;
    guard.current = true;
    setBusy(true);
    try {
      const result = await call(action, p, verb);
      publish(result);

      if (action !== "simulation/step") {
        warn("");
        inspect(undefined);
      }
      if (action.startsWith("scenarios")) {
        select("");
        pick("");
        choose(3);
      }
      return result as State;
    } catch (e) {
      warn(String(e));
    } finally {
      setBusy(false);
      guard.current = false;
    }
  }
  function publish(next: State) {
    query.setQueryData<State>(["state"], (prev) =>
      prev && prev.state_version > next.state_version ? prev : next,
    );
  }
  useEffect(() => {
    let polling = false;
    const timer = setInterval(async () => {
      if (polling || guard.current) return;
      polling = true;
      try {
        const prev = query.getQueryData<State>(["state"]);
        if (prev && (await call("admin/version")) > prev.state_version)
          publish(await call("simulation/state"));
        warn((prev) =>
          prev.startsWith("Dispatch connection lost") ? "" : prev,
        );
      } catch {
        warn("Dispatch connection lost. Reconnecting...");
      } finally {
        polling = false;
      }
    }, 1200);
    queueMicrotask(() =>
      tiles(localStorage.getItem("parkroute.map") !== "grid"),
    );
    return () => clearInterval(timer);
  }, []);
  if (!s)
    return (
      <main>
        {isError ? (
          <button onClick={() => refetch()}>
            Backend offline · Retry connection
          </button>
        ) : (
          "Loading dispatch plans…"
        )}
      </main>
    );
  const r = s.runs[method],
    m = r.metrics,
    base = s.runs[0].metrics,
    c = s.config;
  const time = (n: number) =>
    new Date((Number(c.hour) * 3600 + n) * 1000).toISOString().slice(11, 19);
  const van = vehicle || s.vehicles[0].id,
    bid = bay || s.bays[0].id;
  const event = (kind: string) =>
    send("simulation/event", { kind, vehicle: van, bay: bid, minutes: delay });
  const speed = (
    <select
      aria-label="Simulation speed"
      value={s.speed}
      onChange={(e) => send("simulation/speed", { speed: +e.target.value })}
    >
      {[1, 5, 10, 30, 60].map((i) => (
        <option key={i} value={i}>
          {i}×
        </option>
      ))}
    </select>
  );
  const controls = (
    <div className="playback flex items-center gap-2">
      <strong>{time(s.now)}</strong>
      <button
        className="primary"
        aria-label="Play or pause"
        onClick={() => send("simulation/" + (s.playing ? "pause" : "start"))}
      >
        {s.playing ? <Pause /> : <Play />}
      </button>
      <button title="Step" onClick={() => send("simulation/step")}>
        <StepForward />
      </button>
      {speed}
    </div>
  );
  const vans = (
    <select
      aria-label="Vehicle"
      value={vehicle}
      onChange={(e) => select(e.target.value)}
    >
      <option value="">All vehicles</option>
      {s.vehicles.map((v) => (
        <option key={v.id}>{v.id}</option>
      ))}
    </select>
  );
  const bays = (
    <select aria-label="Bay" value={bid} onChange={(e) => pick(e.target.value)}>
      {s.bays.map((b) => (
        <option key={b.id}>{b.id}</option>
      ))}
    </select>
  );
  const strategies = (
    <select
      aria-label="Strategy"
      value={method}
      onChange={(e) => choose(+e.target.value)}
    >
      {methods.map((k, i) => (
        <option value={i} key={k}>
          M{i + 1} · {k}
        </option>
      ))}
    </select>
  );
  const metrics: ReadonlyArray<
    readonly [string, string | number, typeof Truck]
  > = [
    ["Deliveries", s.deliveries.length, Package],
    [
      "Active vehicles",
      s.manual
        ? Object.values(s.operations.drivers).filter(
            (d) => !["OFF_SHIFT", "FINISHED"].includes(d.phase),
          ).length
        : Object.values(r.positions).filter(
            (x) => !["Completed", "Unavailable"].includes(x.status),
          ).length,
      Truck,
    ],
    ["Planned bay utilization", m.utilization + "%", CircleParking],
    [s.manual ? "Planned finish" : "Fleet finish", minutes(m.finish), Clock3],
    s.manual
      ? [
          "Failed",
          Object.values(s.operations.drivers)
            .flatMap((d) => Object.values(d.results))
            .filter((x) => x === "Failed").length,
          TriangleAlert,
        ]
      : [
          "Vehicle work saved vs M1",
          !m.unserved && !base.unserved ? minutes(base.total - m.total) : "—",
          Timer,
        ],
    s.manual
      ? [
          "Confirmed",
          Object.values(s.operations.drivers)
            .flatMap((d) => Object.values(d.results))
            .filter((x) => x === "Completed").length,
          Target,
        ]
      : ["On time", m.served - m.late + " / " + s.deliveries.length, Target],
  ] as const;
  const occupied = s.manual
    ? new Set(
        Object.values(s.operations.drivers)
          .map((d) => d.parked)
          .filter(Boolean),
      ).size
    : s.bays.filter((b) =>
        r.rows.some((x) => x.bay === b.id && x.start <= s.now && s.now < x.end),
      ).length;
  const kpis = (
    <div className="kpis">
      {metrics.map(([label, val, Icon], i) => (
        <article key={label}>
          <small>
            <Icon />
            {label}
          </small>
          <strong className={i === 4 ? "accent" : ""}>{val}</strong>
        </article>
      ))}
    </div>
  );
  const map = (
    <article className="map">
      <div className="bar">
        <h2>
          <MapPin /> Dwaraka Nagar{" "}
          <small>Visakhapatnam · Simulated routes</small>
        </h2>
        {vans}
      </div>
      <MapView
        s={s}
        r={r}
        vehicle={vehicle}
        inspect={inspect}
        osm={osm}
        setMap={setMap}
        light={appearance.light}
      />
    </article>
  );
  const fleet = (
    <article>
      <div className="bar">
        <h2>Fleet status</h2>
        <small>{s.vehicles.length} vehicles</small>
      </div>
      {s.vehicles.map((v) => {
        const live = s.manual ? s.operations.drivers[v.id] : undefined;
        const rows = (s.manual ? s.runs[3] : r).rows.filter(
            (x) =>
              x.vehicle === v.id &&
              x.end > s.now &&
              (!live || x.ids.some((id) => !live.results[id])),
          ),
          next = rows[0];
        return (
          <button
            key={v.id}
            className={"fleet " + (vehicle === v.id ? "selected" : "")}
            onClick={() => select(vehicle === v.id ? "" : v.id)}
          >
            <span>
              <Truck style={{ color: colors[v.carrier] }} />
              <b>{v.id}</b>
              {s.carriers[v.carrier].split(" ")[0]}
              <small>
                {live
                  ? live.phase.replaceAll("_", " ")
                  : r.positions[v.id].status}
              </small>
            </span>
            <span>
              Next {next?.bay || "—"} ·{" "}
              {live
                ? s.deliveries.filter(
                    (d) => d.vehicle === v.id && !live.results[d.id],
                  ).length
                : rows.reduce(
                    (n, x) =>
                      n + Object.values(x.done).filter((t) => t > s.now).length,
                    0,
                  )}{" "}
              left{" "}
              <small>
                {next ? time(rows[rows.length - 1].end) : "—"} <ChevronRight />
              </small>
            </span>
          </button>
        );
      })}
    </article>
  );
  const changes = (s.before[3]?.rows || []).flatMap((old) => {
    const next = s.runs[3].rows.find((x) => x.ids.includes(old.ids[0]));
    if (next && next.start === old.start && next.bay === old.bay) return [];
    return [
      old.vehicle +
        " released " +
        old.bay +
        " " +
        time(old.start) +
        (next ? " → " + next.bay + " " + time(next.start) : " · cancelled"),
    ];
  });
  const log = (
    <article>
      <h2>
        <Activity /> Recent activity
      </h2>
      {changes.length > 0 && (
        <details open={page === 2 || page === 3}>
          <summary>{changes.length} M4 slot changes</summary>
          {changes.map((v, i) => (
            <p className="accent" key={i}>
              {v}
            </p>
          ))}
        </details>
      )}
      {s.log.slice(0, 6).map((x, i) => (
        <p key={i}>
          {time(x.time)} · <b>{x.message}</b>
          <br />
          M4 finish {x.finish.map(time).join(" → ")}
          <br />
          Wait {x.wait.map(minutes).join(" → ")}
        </p>
      ))}
      <p>
        {time(0)} · {s.names[+c.scenario]}
        <br />
        {m.events} parking visits planned · {r.ms} ms
      </p>
    </article>
  );
  const groups = (
    <article>
      <h2>Parking visits {strategies}</h2>
      {r.rows
        .filter((x) => x.end > s.now && (!vehicle || x.vehicle === vehicle))
        .map((x) => (
          <button className="row" key={x.ids[0]} onClick={() => inspect(x)}>
            {x.bay} · {x.vehicle} <small>{x.ids.join(" + ")}</small>
            {time(x.start)}
          </button>
        ))}
    </article>
  );
  const compare = (
    <article>
      <h2>
        Total vehicle work <small>minutes</small>
      </h2>
      {s.runs.map((a, i) => (
        <button key={i} className="row" onClick={() => choose(i)}>
          {methods[i]}
          <i
            style={{
              width:
                (a.metrics.unserved ? 0 : 45 * a.metrics.total) /
                  Math.max(1, ...s.runs.map((x) => x.metrics.total)) +
                "%",
              background: i === method ? "#14b8a6" : "#47628a",
            }}
          />
          {a.metrics.unserved
            ? a.metrics.unserved + " unserved"
            : minutes(a.metrics.total)}
        </button>
      ))}
    </article>
  );
  function timeline(run: typeof r, title: string) {
    const max = Math.max(
      60,
      ...[...s!.runs, ...s!.before].map((a) => a.metrics.finish),
    );
    return (
      <article>
        <h2>
          {title}
          <small>Wait {minutes(run.metrics.wait)}</small>
        </h2>
        <div className="scale">
          {[0, 0.25, 0.5, 0.75, 1].map((i) => (
            <small key={i}>{time(i * max)}</small>
          ))}
        </div>
        {s!.bays.map((b) =>
          Array.from({ length: b.capacity }, (_, lane) => (
            <div className="track" key={b.id + lane}>
              {b.id}.{lane + 1}
              <div>
                <i style={{ left: (100 * s!.now) / max + "%" }} />
                {run.rows
                  .filter((x) => x.bay === b.id && x.lane === lane)
                  .map((x) => (
                    <button
                      key={x.ids[0]}
                      onClick={() => inspect(x)}
                      title={
                        x.vehicle + " " + time(x.start) + " – " + time(x.end)
                      }
                      style={{
                        left: (100 * x.start) / max + "%",
                        width: (100 * (x.end - x.start)) / max + "%",
                        background: colors[x.carrier],
                        opacity: x.end <= s!.now ? 0.4 : 1,
                      }}
                    >
                      {x.vehicle}
                    </button>
                  ))}
              </div>
            </div>
          )),
        )}
      </article>
    );
  }
  const disrupt = (
    <article>
      <h2>Disruption controls</h2>
      {s.log[0] && (
        <p className="accent">
          {s.log[0].message} · M4 wait {s.log[0].wait.map(minutes).join(" → ")}
        </p>
      )}
      <button
        className="wide primary"
        onClick={() => send("scenarios/load", { scenario: 7 })}
      >
        Load reservation conflict
      </button>
      <div className="bar">
        {vans}
        {bays}
        <input
          aria-label="Delay minutes"
          type="number"
          min="1"
          max="120"
          value={delay}
          onChange={(e) => setDelay(+e.target.value)}
        />
      </div>
      <small>
        Target {van} · {bid} · {delay} minutes
      </small>
      <div className="grid grid-cols-2 gap-2 mt-3">
        {Object.entries({
          delay: "Delay vehicle",
          block: "Block bay",
          restore: "Restore bay",
          extend: "Extend service",
          traffic: "Peak traffic",
          urgent: "Urgent delivery",
          breakdown: "Breakdown",
          search: "Search +30s",
          risk: "Availability −15%",
        }).map(([k, l]) => (
          <button key={k} onClick={() => event(k)}>
            {l}
          </button>
        ))}
      </div>
    </article>
  );
  const config = (
    <form
      key={s.id}
      onSubmit={(e) => {
        e.preventDefault();
        const fields = new FormData(e.currentTarget);
        const cfg: Config = { ...c };
        for (const [k, v] of fields.entries()) cfg[k] = Number(v);
        cfg.strict = fields.has("strict");

        send("optimize", { config: cfg, generate: page === 6 }).then(
          (result) => {
            if (page === 6 && result) {
              localStorage.setItem(
                "settings",
                JSON.stringify({ config: result.config, osm, speed: s.speed }),
              );
              pick("");
              select("");
              send("simulation/speed", { speed: s.speed });
            }
          },
        );
      }}
    >
      {Object.entries(c)
        .filter(
          ([k]) =>
            !["scenario", "strict"].includes(k) &&
            (page === 6 ||
              !["customers", "vehicles", "bays", "carriers"].includes(k)),
        )
        .map(([k, v]) => (
          <label key={k}>
            {labels[k] || k}
            <input
              name={k}
              required
              type="number"
              step="any"
              defaultValue={+v}
            />
          </label>
        ))}
      <label>
        Hard deadlines
        <input type="checkbox" name="strict" defaultChecked={!!c.strict} />
      </label>
      <button className="primary wide">Apply & restart dispatch</button>
    </form>
  );
  const edit = (
    <article>
      <h2>Network editor</h2>
      <p>Nodes 0–314 · rows of 21 from southwest</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const p = Object.fromEntries(new FormData(e.currentTarget));
          send("deliveries", { ...p, vehicle: van });
        }}
      >
        <label>
          New ID
          <input required name="id" />
        </label>
        {Object.entries({
          node: 153,
          service: 90,
          weight: 2,
          count: 1,
          deadline: 2400,
        }).map(([k, v]) => (
          <label key={k}>
            {k}
            <input name={k} type="number" step="any" defaultValue={v} />
          </label>
        ))}
        <button>Add to {van}</button>
      </form>
      <select
        value=""
        onChange={(e) => send("deliveries/" + e.target.value, {}, "DELETE")}
      >
        <option value="">Remove delivery…</option>
        {s.deliveries.map((d) => (
          <option key={d.id}>{d.id}</option>
        ))}
      </select>
      <label>
        Replace via CSV
        <input
          type="file"
          accept=".csv"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            if (f) send("deliveries/import", { csv: await f.text() });
          }}
        />
      </label>
      <a href="/example.csv" download>
        Download example CSV
      </a>
      <button
        className="wide"
        onClick={() => download("plan.json", JSON.stringify(s))}
      >
        Export route plan
      </button>
    </article>
  );
  const parking = (
    <article>
      <h2>Bay controls {bays}</h2>
      <form
        key={bid + s.id}
        onSubmit={(e) => {
          e.preventDefault();
          const p = Object.fromEntries(new FormData(e.currentTarget));
          send(
            p.id === bid ? "parking/" + bid : "parking",
            p,
            p.id === bid ? "PATCH" : "POST",
          );
        }}
      >
        {Object.entries(s.bays.find((b) => b.id === bid)!)
          .filter(([k]) => k !== "closed")
          .map(([k, v]) => (
            <label key={k}>
              {k}
              <input name={k} defaultValue={String(v)} />
            </label>
          ))}
        <button>Save · new ID adds bay</button>
      </form>
      <button
        onClick={() =>
          event(s.bays.find((b) => b.id === bid)?.closed ? "restore" : "block")
        }
      >
        {s.bays.find((b) => b.id === bid)?.closed ? "Reopen" : "Close"} {bid}
      </button>
    </article>
  );
  return (
    <div className={"shell " + (mini ? "mini" : "")}>
      <aside>
        <div className="logo">
          <MapPin />
          <b>
            Park<span>Route</span>
          </b>
        </div>
        <small>WORKSPACE</small>
        {pages.map((name, i) => {
          const Icon = icons[i];
          return (
            <button
              title={name}
              className={page === i ? "active" : ""}
              key={i}
              aria-label={name}
              onClick={() => navigate(i)}
            >
              <Icon />
              <span>{name}</span>
            </button>
          );
        })}
        <footer>
          <b>{error ? "● Check connection / input" : "● Backend connected"}</b>
          <p>
            Infinity Hackathon 2026
            <br />
            PS-TRANS-04
          </p>
        </footer>
      </aside>
      <nav className="mobile-nav" aria-label="Workspace">
        {["Overview", "Routes", "Simulation", "Bays", "More"].map((name, i) => {
          const Icon = i === 4 ? Ellipsis : icons[i];
          return (
            <button
              key={name}
              aria-label={i === 4 ? name : pages[i]}
              aria-current={Math.min(page, 4) === i ? "page" : undefined}
              onClick={() =>
                i === 4 ? more.current?.showModal() : navigate(i)
              }
            >
              <Icon />
              {name}
            </button>
          );
        })}
      </nav>
      <dialog
        ref={more}
        aria-label="More pages"
        onClick={(e) => {
          if (e.target === e.currentTarget) more.current?.close();
        }}
      >
        <div className="bar">
          <h2>ParkRoute</h2>
          <button aria-label="Close menu" onClick={() => more.current?.close()}>
            <X />
          </button>
        </div>
        {pages.slice(4).map((name, i) => {
          const Icon = icons[i + 4];
          return (
            <button key={name} className="wide" onClick={() => navigate(i + 4)}>
              <Icon />
              {name}
              <ChevronRight />
            </button>
          );
        })}
      </dialog>
      <main>
        <header>
          <button aria-label="Collapse sidebar" onClick={() => toggle(!mini)}>
            <PanelLeft />
          </button>
          <h1>
            <MapPin />
            {pages[page]}
          </h1>
          <div className="header-tools">
            <em>SIMULATED DATA</em>
            <DisplayTools {...appearance} />
          </div>
          <select
            aria-label="Scenario"
            value={+c.scenario}
            onChange={(e) =>
              send("scenarios/load", { scenario: +e.target.value })
            }
          >
            {s.names.map((n, i) => (
              <option key={i} value={i}>
                {n}
              </option>
            ))}
          </select>
          <button
            title="Reset scenario"
            onClick={() => send("scenarios/load", { scenario: c.scenario })}
          >
            <RotateCcw />
          </button>
          <button
            className="primary"
            disabled={busy}
            onClick={() => send("optimize")}
          >
            <Zap /> Optimize<span>routes</span>
          </button>
        </header>
        {error && (
          <button className="warning" onClick={() => warn("")}>
            {error} ×
          </button>
        )}
        <motion.section
          key={page}
          initial={{ opacity: 0.4 }}
          animate={{ opacity: 1 }}
        >
          <div className="bar">
            <h2>
              <span className="accent">●</span>{" "}
              {s.manual ? "Manual driver" : s.playing ? "Running" : "Paused"}{" "}
              {page !== 2 && time(s.now)}{" "}
              <small>
                {methods[method]} · {s.id.slice(0, 6)}
              </small>
            </h2>
            {page === 2 || page === 3 ? controls : strategies}
          </div>
          <DriverPanel
            key={s.dispatch}
            state={s}
            vehicle={van}
            publish={publish}
          />
          {!!r.missing.length && (
            <p className="warning">
              Unserved · Check access, capacity, walking limits and deadlines —{" "}
              {r.missing.join(", ")}
            </p>
          )}
          {[0, 2, 3, 4].includes(page) && kpis}
          {page === 0 && (
            <>
              <div className="split">
                {map}
                {fleet}
              </div>
              <div className="three">
                {compare}
                {log}
                {groups}
              </div>
            </>
          )}
          {page === 1 && (
            <div className="split left optimizer">
              <div>
                <article>
                  <h2>Route parameters</h2>
                  {config}
                </article>
                {edit}
                {parking}
              </div>
              <div>
                {map}
                {compare}
                {groups}
              </div>
            </div>
          )}
          {page === 2 && (
            <>
              <div className="split">
                {map}
                <div>
                  {disrupt}
                  {log}
                </div>
              </div>
              {s.before.length > 0 && timeline(s.runs[2], "Fixed after update")}
              {s.before.length > 0 && timeline(s.before[3], "Previous · M4")}
              {timeline(r, methods[method])}
              {fleet}
            </>
          )}
          {page === 3 && (
            <div className="split">
              <div>
                <article>
                  <h2>
                    {s.bays.length} bays · {occupied} occupied ·{" "}
                    {r.rows.filter((x) => x.start > s.now).length} upcoming ·{" "}
                    {m.conflicts} waits ·{" "}
                    {
                      s.bays.filter(
                        (b) =>
                          !b.closed &&
                          !(s.manual
                            ? Object.values(s.operations.drivers).some(
                                (d) => d.parked === b.id,
                              )
                            : r.rows.some(
                                (x) =>
                                  x.bay === b.id &&
                                  x.start <= s.now &&
                                  s.now < x.end,
                              )),
                      ).length
                    }{" "}
                    free · {changes.length} changes
                  </h2>
                  <small>
                    SwiftDrop in blue · UrbanParcel in orange · Faded blocks
                    completed
                  </small>
                </article>
                {!!s.before.length &&
                  timeline(s.before[3], "Previous assignments")}
                {timeline(s.runs[2], "M3 · Fixed")}
                {timeline(s.runs[3], "M4 · Adaptive")}
                {groups}
              </div>
              <div>
                {parking}
                {log}
              </div>
            </div>
          )}
          {page === 4 && <Charts s={s} />}
          {page === 5 && (
            <>
              <Lab key={+c.scenario} s={s} />
              <SimulationAllocation />
            </>
          )}
          {page === 6 && (
            <article>
              <h2>Dispatch defaults {speed}</h2>
              <p>
                Saving sets this scenario as the default and regenerates demand.
              </p>
              <label>
                Online OpenStreetMap background
                <input
                  type="checkbox"
                  checked={osm}
                  onChange={(e) => setMap(e.target.checked)}
                />
              </label>
              {config}
              <button
                onClick={() => {
                  localStorage.removeItem("settings");
                  setMap(true);
                  appearance.chooseTheme("dark");
                  send("scenarios/load", { scenario: 0 });
                }}
              >
                Restore defaults
              </button>
            </article>
          )}
        </motion.section>
      </main>
      {detail && (
        <div className="shade" onClick={() => inspect(undefined)}>
          <article onClick={(e) => e.stopPropagation()}>
            <div className="bar">
              <h2>
                {detail.bay} · {detail.vehicle}
              </h2>
              <button onClick={() => inspect(undefined)}>
                <X />
              </button>
            </div>
            <p>
              {s.carriers[detail.carrier]} · {detail.ids.join(", ")}
            </p>
            <b>
              {time(detail.start)} – {time(detail.end)}
            </b>
            <p>
              Arrival {time(detail.arrival)} · {detail.weight} kg
            </p>
            <p>
              Drive {detail.drive}s · Search {detail.parking}s · Wait{" "}
              {detail.wait}s<br />
              Walk {detail.walk_m} m / {detail.walking}s · Service{" "}
              {detail.service}s<br />
              Failure assumption {(detail.risk * 100).toFixed(1)}%
            </p>
            <p>{detail.reason}</p>
            <p>
              {s.now >= detail.end
                ? "Completed"
                : s.now >= detail.start
                  ? "Active"
                  : detail.wait
                    ? "Scheduled with wait"
                    : "Scheduled"}{" "}
              · Lane {detail.lane + 1}
              <br />
              Limits {String(c.meters)} m · {String(c.kg)} kg ·{" "}
              {String(c.packages)} packages
            </p>
            <p>
              {detail.alternative
                ? "Alternative " +
                  detail.alternative +
                  " · score difference " +
                  detail.difference
                : "No other feasible bay for this group"}
            </p>
          </article>
        </div>
      )}
    </div>
  );
}
const labels: Record<string, string> = {
  speed: "Walking km/h",
  meters: "Tour limit m",
  kg: "Carry kg",
  parking: "Search multiplier",
  availability: "Availability factor",
  traffic: "Traffic factor",
  uncertainty: "ETA uncertainty s",
  variation: "Service variation",
  closure: "Closure chance",
  budget: "Search trials",
  hour: "Start hour",
  recovery: "Recovery s",
};
