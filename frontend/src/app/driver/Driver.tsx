"use client";
import { useState, useEffect, useRef } from "react";
import dynamic from "next/dynamic";
import LiveDriver from "./LiveDriver";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Bell,
  Home,
  Package,
  History,
  User,
  MapPin,
  ArrowRight,
  Truck,
  Footprints,
  ChevronUp,
  ChevronDown,
  TriangleAlert,
  X,
  CheckCircle,
  LifeBuoy,
  LogOut,
  Search,
  Navigation,
  Clock3,
} from "lucide-react";
import {
  Snapshot,
  Delivery,
  Trip,
  request,
  Expired,
  time,
  at,
  duration,
  actions,
  parking,
  failure,
  support,
} from "./model";
const MapView = dynamic(() => import("./DriverMap"), {
  ssr: false,
  loading: () => <div className="dr-load">Loading route…</div>,
});
const nav = [
  ["", "Home", Home],
  ["deliveries", "Deliveries", Package],
  ["history", "History", History],
  ["profile", "Profile", User],
] as const;
const rid = () =>
  Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
type Modal = { kind: string; target: string; revision: number; route: number };
function details(s: Snapshot, d: Delivery, r?: Trip) {
  const walk = r?.parts.filter((p) => p.kind === "Walking")[
    r.ids.indexOf(d.id)
  ];
  return (
    <div className="dr-meta">
      {d.count} pkg · {d.weight} kg · Due {time(s, d.deadline)}
      {walk && <> · {(walk.path.length - 1) * 40} m</>}
      {d.assisted && (
        <div className="dr-alert">
          Outside trip policy. Request assisted handling.
        </div>
      )}
    </div>
  );
}
function useDispatch() {
  const [s, set] = useState<Snapshot>(),
    [offline, lost] = useState(false),
    [busy, wait] = useState(""),
    [error, warn] = useState(""),
    [access, lock] = useState(false);
  const version = useRef(-1),
    sending = useRef(false),
    generation = useRef(0);
  function accept(data: Snapshot | null) {
    if (data && data.state_version > version.current) {
      version.current = data.state_version;
      set(data);
    }
    lost(false);
  }
  function expire() {
    generation.current++;
    sessionStorage.removeItem("driver");
    set(undefined);
    lock(true);
  }
  useEffect(() => {
    let stopped = false;
    let timer: number;
    let contact = 0;
    async function poll() {
      const run = generation.current;
      if (!sessionStorage.getItem("driver")) {
        lock(true);
        return;
      }
      try {
        if (Date.now() - contact > 15000) {
          await request("presence", {});
          contact = Date.now();
        }
        const result = await request<Snapshot | null>(
          "me?since=" + version.current,
        );
        if (!stopped && run === generation.current) accept(result);
      } catch (e) {
        if (!stopped) {
          if (e instanceof Expired) {
            expire();
            return;
          }
          lost(true);
        }
      }
      if (!stopped) timer = window.setTimeout(poll, 1800);
    }
    async function init() {
      const token = new URLSearchParams(location.hash.slice(1)).get("pair");
      if (token) {
        history.replaceState(history.state, "", location.pathname);
        sessionStorage.removeItem("driver");
        try {
          const result = await request<{ session: string }>("pair", { token });
          sessionStorage.setItem("driver", result.session);
        } catch {
          warn("Link expired or unavailable. Ask dispatch for a fresh code.");
        }
      }
      if (!stopped) void poll();
    }
    queueMicrotask(() => {
      if (!stopped) void init();
    });
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);
  async function send(action: string, target = "", reason = "", note = "") {
    if (!s || sending.current || offline) return false;
    const run = generation.current;
    sending.current = true;
    wait(action);
    warn("");
    try {
      const result = await request<Snapshot | null>("action", {
        action,
        target,
        reason,
        note,
        route_version: s.route_version,
        revision: s.revision,
        request_id: rid(),
      });
      if (run !== generation.current) return false;
      if (!result) expire();
      else accept(result);
      return true;
    } catch (e) {
      if (e instanceof Expired) expire();
      else
        warn(
          e instanceof TypeError ||
            !(e instanceof Error) ||
            e.name === "TimeoutError"
            ? "Connection interrupted. Check status before retrying."
            : e.message,
        );
      return false;
    } finally {
      sending.current = false;
      wait("");
    }
  }
  return { s, busy, offline, error, access, send, warn };
}
export default function Driver() {
  const path = usePathname();
  return path === "/driver" || path === "/driver/live" ? (
    <LiveDriver />
  ) : (
    <SimulationDriver />
  );
}
function SimulationDriver() {
  const { s, busy, offline, error, access, send, warn } = useDispatch();
  const tab = usePathname().split("/")[2] || "";
  const router = useRouter();
  const [level, expand] = useState(1),
    [modal, open] = useState<Modal>(),
    [filter, choose] = useState("Pending"),
    [search, find] = useState(""),
    [focus, locate] = useState<number>(),
    [viewed, view] = useState(1),
    [quiet, mute] = useState(false);
  const touch = useRef(0),
    sheet = useRef<HTMLDivElement>(null),
    dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (modal) dialog.current?.showModal();
  }, [modal]);
  useEffect(() => {
    queueMicrotask(() => mute(localStorage.getItem("driverQuiet") === "yes"));
  }, []);
  if (!s)
    return (
      <div id="driver" className="dr-entry">
        <div className="dr-card">
          <MapPin size={36} />
          <h1>ParkRoute Driver</h1>
          {access ? (
            <>
              <b>Demo access</b>
              <p>
                {error ||
                  "Ask your dispatcher to open Driver App and scan your personal QR code. A vehicle number alone cannot sign you in."}
              </p>
            </>
          ) : (
            <div className="dr-load">
              {offline ? "Waiting for the server…" : "Connecting to dispatch…"}
            </div>
          )}
        </div>
      </div>
    );
  const r = s.stop === null ? undefined : s.rows[s.stop];
  const moving = s.phase === "DRIVING";
  const blocked = s.phase === "BLOCKED";
  const current = s.current;
  const done = s.deliveries.filter((d) => d.status === "Completed").length;
  const failed = s.deliveries.filter((d) => d.status === "Failed").length;
  const total = s.deliveries.length;
  const last = s.rows.at(-1);
  const [action, label] = actions[s.phase] || ["", "Shift complete"];
  const walking = s.walking !== null;
  const returning = ["RETURN_REQUIRED", "RETURNING"].includes(s.phase);
  const updated =
    s.route_version > viewed &&
    !!r &&
    s.phase === "ROUTE_ASSIGNED" &&
    !!s.previous &&
    r.bay !== s.previous &&
    !s.parked &&
    !moving;
  const leg = r?.parts.filter((x) => x.kind === "Walking")[
    r.ids.indexOf(current || "")
  ];
  const segment = returning ? r?.parts.at(-1) : leg;
  const group =
    r?.ids.map((id) => s.deliveries.find((x) => x.id === id)!) || [];
  const home = tab === "" || tab === "access";
  const disabled = !!busy || offline;
  const canReport = ["ARRIVED", "ROUTE_ASSIGNED"].includes(s.phase);
  const show = (kind: string, target = "") =>
    open({ kind, target, route: s.route_version, revision: s.revision });
  const stale =
    modal && (modal.route !== s.route_version || modal.revision !== s.revision);
  const supportBtn = (
    <button
      className="dr-link"
      disabled={moving}
      onClick={() => show("help", current || "")}
    >
      <LifeBuoy size={18} />
      Request assistance
    </button>
  );
  const mapStop =
    focus === undefined
      ? r
      : s.rows.find((row) =>
          row.ids.some((id) =>
            s.deliveries.some((x) => x.id === id && x.node === focus),
          ),
        ) || r;
  async function act() {
    if (updated) {
      view(s!.route_version);
      locate(undefined);
      return;
    }
    if (action === "confirm") {
      show("confirm", current || "");
      return;
    }
    if (await send(action, r?.bay)) {
      locate(undefined);
      expand(["packages", "park"].includes(action) ? 2 : 1);
      if (action === "navigate") view(s!.route_version);
    }
  }
  const list = (items: Delivery[], trip?: Trip) =>
    items.map((d) => (
      <details
        className={"dr-item " + (d.id === current ? "current" : "")}
        key={d.id}
      >
        <summary>
          <span>
            {d.id} · {d.count} pkg · {d.weight} kg
          </span>
          <strong>{d.status}</strong>
        </summary>
        {details(s, d, trip)}
        {trip && (
          <button
            onClick={() => {
              locate(d.node);
              expand(1);
              router.push("/driver/access");
            }}
          >
            View on map
          </button>
        )}
        {d.assisted && (
          <button onClick={() => show("help", d.id)}>
            Request handling help
          </button>
        )}
        {d.id === current && s.phase === "AT_CUSTOMER" && (
          <button onClick={() => show("fail", d.id)}>
            Report delivery issue
          </button>
        )}
      </details>
    ));
  const matches = (d: Delivery) =>
    d.id.toLowerCase().includes(search.toLowerCase()) &&
    (filter === "Issues"
      ? ["Failed", "Blocked"].includes(d.status)
      : filter === d.status);
  const messages = s.events.filter((e) => !e.read);
  const title = updated
    ? "Parking location updated"
    : blocked
      ? "Waiting for dispatch"
      : returning
        ? "Return to your vehicle"
        : walking
          ? "Delivery " + current
          : s.phase === "FINISHED"
            ? "Shift complete"
            : s.phase === "ALL_RESOLVED"
              ? "Route resolved"
              : !r
                ? "No assigned stop"
                : s.parked
                  ? "Collect packages"
                  : moving
                    ? "Drive to " + r.bay
                    : s.phase === "ARRIVED"
                      ? "At bay " + r.bay
                      : "Parking bay " + r.bay;
  return (
    <div id="driver">
      <div className="dr-head">
        <div className="dr-logo">
          <MapPin />
          ParkRoute
        </div>
        <span className="dr-chip">
          {s.vehicle} ·{" "}
          {s.phase === "OFF_SHIFT"
            ? "Off shift"
            : s.phase === "FINISHED"
              ? "Ended"
              : "On shift"}
        </span>
        <Link href="/driver/notifications" aria-label="Notifications">
          <Bell />
          {messages.length > 0 && !moving && <i />}
        </Link>
      </div>
      {(offline || error) && (
        <div role="alert" className="dr-alert">
          {offline
            ? "Connection lost. Showing your last available route."
            : error}
        </div>
      )}
      {!quiet && !moving && !home && tab !== "notifications" && messages[0] && (
        <Link className="dr-banner" href="/driver/notifications">
          {messages[0].message}
        </Link>
      )}
      <div className="dr-main" hidden={!home}>
        <div className="dr-progress">
          <div>
            <strong>
              {done} of {total} delivered
            </strong>
            <span>
              {total - done - failed} remaining
              {last && total > done + failed && !failed
                ? " / ETA " + time(s, last.end).slice(0, 5)
                : ""}
              {failed ? " · " + failed + " failed" : ""}
            </span>
          </div>
          <div className="dr-track">
            <i style={{ width: (100 * done) / (total || 1) + "%" }} />
          </div>
        </div>
        <MapView s={s} r={mapStop} focus={focus} />
        {focus !== undefined && (
          <button className="dr-reset" onClick={() => locate(undefined)}>
            Show active route
          </button>
        )}
        <div className={"dr-sheet level" + level} ref={sheet}>
          <div
            className="dr-grip"
            onPointerDown={(e) => {
              touch.current = e.clientY;
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onPointerMove={(e) => {
              if (
                e.currentTarget.hasPointerCapture(e.pointerId) &&
                sheet.current
              )
                sheet.current.style.transform =
                  "translateY(" +
                  Math.min(
                    60,
                    Math.max(-60, (e.clientY - touch.current) * 0.55),
                  ) +
                  "px)";
            }}
            onPointerUp={(e) => {
              if (sheet.current) sheet.current.style.transform = "";
              const dy = e.clientY - touch.current;
              expand(
                Math.max(
                  0,
                  Math.min(
                    2,
                    level + (Math.abs(dy) < 15 ? 0 : dy > 0 ? -1 : 1),
                  ),
                ),
              );
            }}
            onPointerCancel={() => {
              if (sheet.current) sheet.current.style.transform = "";
            }}
          >
            <i />
          </div>
          <div className="dr-title">
            <div>
              <span className="dr-kicker">
                {s.parked
                  ? "Confirmed · " + s.parked
                  : r
                    ? "Reserved · " + r.bay
                    : "Route " + s.route_version}
              </span>
              <h1>{title}</h1>
            </div>
            <button
              aria-label="Collapse details"
              disabled={level === 0}
              onClick={() => expand(level - 1)}
            >
              <ChevronDown />
            </button>
            <button
              aria-label="Expand details"
              disabled={level === 2}
              onClick={() => expand(level + 1)}
            >
              <ChevronUp />
            </button>
          </div>
          <div className="dr-body" key={s.phase + s.route_version}>
            {updated && (
              <div className="dr-good">
                Previous bay {s.previous} → New bay {r?.bay}
              </div>
            )}
            {blocked && (
              <p>
                No suitable parking location is currently available. Please wait
                for dispatcher assistance.
              </p>
            )}
            {!r && total === 0 && <p>No deliveries assigned to {s.vehicle}.</p>}
            {moving && <b>Use controls only when safely stopped.</b>}
            {r && (
              <>
                <div className="dr-line">
                  {walking && segment ? (
                    <>
                      <Footprints />
                      {(segment.path.length - 1) * 40} m ·{" "}
                      {duration(segment.seconds)} · Bay {r.bay}
                    </>
                  ) : (
                    <>
                      <Truck />
                      {r.drive_m} m · {duration(r.drive)} · ETA{" "}
                      {time(s, r.arrival)}
                    </>
                  )}
                </div>
                <div className="dr-meta">
                  {group.reduce((n, d) => n + d.count, 0)} pkg · {r.ids.length}{" "}
                  {r.ids.length === 1 ? "address" : "addresses"} · {r.walk_m} m
                  walk
                </div>
                {s.phase === "NEXT" && (
                  <div role="status" className="dr-good">
                    {
                      s.events.find(
                        (e) => e.kind === "delivery" || e.kind === "failure",
                      )?.message
                    }
                  </div>
                )}
                {walking && current && (
                  <strong>
                    {current} · {group.find((x) => x.id === current)?.weight} kg
                  </strong>
                )}
                {s.parked && (
                  <div className="dr-line">
                    <Package />
                    {r.weight} kg / {s.kg} kg carrying limit
                  </div>
                )}
                {level === 2 && (
                  <>
                    <div className="dr-line">
                      <Clock3 />
                      {time(s, r.start)} – {time(s, r.end)} ·{" "}
                      {duration(r.end - r.start)}
                    </div>
                    <p>
                      One walking tour · {duration(r.walking)} including return.
                      Carry up to {s.packages} pkg within the configured {s.kg}{" "}
                      kg limit.
                    </p>
                    <h2>Collection order</h2>
                    {list(group, r)}
                    <p>
                      Planned finish {last && time(s, last.end)} · Route{" "}
                      {s.route_version}
                    </p>
                    <p>
                      Simulated guidance only. No GPS or verified street
                      directions.
                    </p>
                  </>
                )}
              </>
            )}
            {!moving && !quiet && messages[0] && level === 2 && (
              <p role="status">{messages[0].message}</p>
            )}
            {level === 2 && !moving && supportBtn}
          </div>
          <div className="dr-actions">
            {s.phase === "FINISHED" ? (
              <div className="dr-good">
                <CheckCircle /> {done} delivered · {failed} failed
              </div>
            ) : (
              <button
                className="dr-primary"
                disabled={disabled || (!total && action === "start")}
                onClick={act}
              >
                {busy === "report"
                  ? "Reassigning…"
                  : busy
                    ? "Sending…"
                    : updated
                      ? "View Updated Route"
                      : label}
                <ArrowRight size={20} />
              </button>
            )}
            {canReport && !updated && (
              <button
                className="dr-link"
                onClick={() => show("report", r?.bay)}
              >
                <TriangleAlert size={17} />
                Parking unavailable?
              </button>
            )}
            {blocked && level !== 2 && supportBtn}
            {s.phase === "AT_CUSTOMER" && (
              <button
                className="dr-link"
                onClick={() => show("fail", current || "")}
              >
                Report delivery issue
              </button>
            )}
          </div>
        </div>
      </div>

      {!home && (
        <div className="dr-page" key={tab}>
          {tab === "deliveries" && (
            <>
              <h1>Deliveries</h1>
              <label className="dr-search">
                <Search size={19} />
                <input
                  placeholder="Search by reference"
                  value={search}
                  onChange={(e) => find(e.target.value)}
                />
              </label>
              <div className="dr-filters">
                {["Pending", "Completed", "Issues"].map((f) => (
                  <button
                    aria-pressed={filter === f}
                    key={f}
                    onClick={() => choose(f)}
                  >
                    {f}
                  </button>
                ))}
              </div>
              {s.rows.map((row, i) => {
                const items = row.ids
                  .map((id) => s.deliveries.find((x) => x.id === id)!)
                  .filter(matches);
                return items.length ? (
                  <div className="dr-card" key={i}>
                    <h2>
                      Bay {row.bay} · {time(s, row.start)}
                    </h2>
                    {list(items, row)}
                  </div>
                ) : null;
              })}
              {list(
                s.deliveries.filter(
                  (d) => matches(d) && d.status === "Blocked",
                ),
              )}
              {!s.deliveries.some(matches) && <p>No matching deliveries.</p>}
            </>
          )}
          {tab === "profile" && (
            <>
              <h1>Profile</h1>
              <div className="dr-card">
                <User />
                <h2>{s.driver}</h2>
                <p>
                  Driver ID · Demo-{s.vehicle}
                  <br />
                  Vehicle {s.vehicle} · Carrier {s.carrier}
                  <br />
                  {s.phase.replaceAll("_", " ")} · Simulation mode
                </p>
                <label>
                  <input
                    type="checkbox"
                    checked={quiet}
                    onChange={(e) => {
                      mute(e.target.checked);
                      localStorage.setItem(
                        "driverQuiet",
                        e.target.checked ? "yes" : "no",
                      );
                    }}
                  />
                  Quiet notification banners
                </label>
              </div>
              {supportBtn}
              <button onClick={() => send("logout")} disabled={disabled}>
                <LogOut />
                Sign out
              </button>
            </>
          )}
          {tab === "history" && (
            <>
              <h1>History</h1>
              {s.history.length === 0 && <p>No finished shifts yet.</p>}
              {s.history.map((h) => (
                <details className="dr-card" key={h.start}>
                  <summary>
                    {at(h.start)} · {duration(Math.round(h.end - h.start))}
                  </summary>
                  <p>Bays {h.bays.join(", ")}</p>
                  {Object.entries(h.results).map(([id, status]) => (
                    <p key={id}>
                      {id} · {status}
                    </p>
                  ))}
                  {h.issues.map((e) => (
                    <p key={e.id}>
                      {e.message} · {e.resolved ? "Acknowledged" : "Unresolved"}
                    </p>
                  ))}
                </details>
              ))}
              <h2>Dispatch activity</h2>
              {s.events.map((e) => (
                <p key={e.id}>
                  {at(e.time)} · {e.message}
                </p>
              ))}
            </>
          )}
          {tab === "notifications" && (
            <>
              <h1>Notifications</h1>
              {s.events.map((e) => (
                <div className="dr-card" key={e.id}>
                  <b>{e.message}</b>
                  <p>
                    {at(e.time)} {e.resolved && " · Acknowledged"}
                  </p>
                  {!e.read && (
                    <button
                      disabled={disabled}
                      onClick={() => send("read", e.id)}
                    >
                      Mark read
                    </button>
                  )}
                </div>
              ))}
            </>
          )}
        </div>
      )}
      <div className="dr-nav" role="navigation" aria-label="Driver">
        {nav.map(([t, n, I]) => (
          <Link
            key={n}
            href={t ? "/driver/" + t : "/driver/access"}
            onClick={() => {
              if (!t) locate(undefined);
            }}
            aria-current={tab === t || (!t && home) ? "page" : undefined}
          >
            <I size={22} />
            {n}
          </Link>
        ))}
      </div>
      {modal && (
        <dialog
          className="dr-dialog"
          ref={dialog}
          onCancel={() => open(undefined)}
        >
          <div className="dr-title">
            <h1>
              {
                {
                  report: "Parking unavailable",
                  fail: "Delivery issue",
                  confirm: "Confirm delivery",
                  help: "Request assistance",
                }[modal.kind]
              }
            </h1>
            <button aria-label="Close" onClick={() => open(undefined)}>
              <X />
            </button>
          </div>
          <p>{modal.target} · Only continue when safely stopped.</p>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              if (
                await send(
                  modal.kind === "confirm" ? "complete" : modal.kind,
                  modal.target,
                  String(data.get("reason") || ""),
                  String(data.get("note") || ""),
                )
              ) {
                open(undefined);
                expand(1);
                warn("");
                locate(undefined);
              }
            }}
          >
            {modal.kind !== "confirm" && (
              <>
                <label>
                  Reason
                  <select name="reason">
                    {(modal.kind === "report"
                      ? parking
                      : modal.kind === "fail"
                        ? failure
                        : support
                    ).map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <textarea
                  name="note"
                  maxLength={240}
                  aria-label="Notes"
                  placeholder="Optional notes for dispatch"
                />
              </>
            )}
            {(error || stale || offline) && (
              <p role="alert">
                {stale
                  ? "Route changed. Close and review."
                  : error || "Disconnected"}
              </p>
            )}
            <button className="dr-primary" disabled={disabled || !!stale}>
              {busy
                ? busy === "report"
                  ? "Reassigning…"
                  : "Sending…"
                : modal.kind === "confirm"
                  ? "Delivered successfully"
                  : modal.kind === "help"
                    ? "Send request"
                    : "Submit report"}
            </button>
          </form>
        </dialog>
      )}
    </div>
  );
}
