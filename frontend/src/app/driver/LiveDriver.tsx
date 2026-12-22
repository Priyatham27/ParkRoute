"use client";
import { useState, useRef, useEffect } from "react";
import { Home, Package, History, User, Bell, MapPin } from "lucide-react";
import { LiveMap } from "../../LiveMap";
import { phone, useLive, now, gps, Live, condition } from "../../live";
import { actions, at, parking, failure, support, duration } from "./model";

export default function LiveDriver() {
  const [ready, set] = useState(false),
    [busy, wait] = useState(false),
    [error, warn] = useState(""),
    [digits, edit] = useState("");
  const started = useRef(false);
  async function connect(token: string) {
    wait(true);
    warn("");
    try {
      await phone("live/pair", { token });
      localStorage.setItem("parkroute.connected", "yes");
      set(true);
    } catch (e) {
      warn(
        e instanceof TypeError
          ? "Connection lost. Check your network and try again."
          : (e as Error).message,
      );
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    // A QR opened into an existing driver tab can change only the fragment.
    const onLink = () => {
      if (new URLSearchParams(location.hash.slice(1)).has("live"))
        location.reload();
    };
    window.addEventListener("hashchange", onLink);
    const cleanup = () => window.removeEventListener("hashchange", onLink);
    if (started.current) return cleanup;
    started.current = true;
    const code = new URLSearchParams(location.hash.slice(1)).get("live");
    history.replaceState(null, "", location.pathname);
    queueMicrotask(() => {
      if (code) void connect(code);
      else if (sessionStorage.getItem("parkroute.expired")) {
        sessionStorage.removeItem("parkroute.expired");
        warn("Session expired. Ask dispatch for a fresh code.");
      } else if (localStorage.getItem("parkroute.connected")) set(true);
    });
    return cleanup;
  }, []);
  return (
    <div id="driver" className="field">
      {ready ? (
        <Shift />
      ) : (
        <div className="dr-page phoneConnect">
          <div className="dr-logo">
            <MapPin />
            ParkRoute
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!busy && digits.length === 6) void connect(digits);
            }}
          >
            <h1>Connect to Dispatch</h1>
            <p>
              Scan your dispatcher&apos;s QR with your camera or enter the
              six-digit code.
            </p>
            <label htmlFor="pin">Driver code</label>
            <input
              id="pin"
              autoComplete="one-time-code"
              inputMode="numeric"
              placeholder="000000"
              required
              value={digits}
              onChange={(e) =>
                edit(e.target.value.replace(/[^0-9]/g, "").slice(0, 6))
              }
            />
            {error && <p role="alert">{error}</p>}
            <button
              disabled={busy || digits.length !== 6}
              className="dr-primary"
            >
              {busy ? "Connecting..." : "Connect"}
            </button>
            <p>
              This device stays paired until sign-out, shift end or 12 hours.
              You choose when to share GPS.
            </p>
          </form>
        </div>
      )}
    </div>
  );
}
function usePosition(s: Live | null, accept: (s: Live) => void) {
  const [enabled, enable] = useState(false),
    [message, notify] = useState("");
  const sending = useRef<Promise<Live> | null>(null);
  const active = !!s?.started && !s.ended,
    version = s?.route_version;
  useEffect(() => {
    if (!enabled || !active) return;
    if (!window.isSecureContext || !navigator.geolocation) {
      queueMicrotask(() => {
        notify(
          "GPS requires HTTPS and device location services. Use Profile for manual coordinates.",
        );
        enable(false);
      });
      return;
    }
    let last: GeolocationPosition | undefined,
      closed = false,
      pending = false;
    const id = navigator.geolocation.watchPosition(
      async (p) => {
        if (closed || pending) return;
        const { latitude, longitude, accuracy, speed, heading } = p.coords;
        if (accuracy > 150) {
          notify("Low accuracy · move outdoors or use manual coordinates.");
          return;
        }
        if (last) {
          const dt = p.timestamp - last.timestamp;
          const meters =
            111320 *
            Math.hypot(
              latitude - last.coords.latitude,
              (longitude - last.coords.longitude) *
                Math.cos((latitude * Math.PI) / 180),
            );
          if (dt < 8000 || (dt < 45000 && meters < 15)) return;
        }
        pending = true;
        try {
          const outgoing: Promise<Live> = phone("location", {
            latitude,
            longitude,
            accuracy,
            speed,
            heading,
            timestamp: p.timestamp / 1000,
            route_version: version,
          });
          sending.current = outgoing;
          const snapshot = await outgoing;
          if (!closed) {
            accept(snapshot);
            last = p;
            notify("");
          }
        } catch {
          if (!closed)
            notify("GPS update failed · check connection and device clock.");
        } finally {
          pending = false;
        }
      },
      (e) => {
        if (closed) return;
        if (e.code === 1) {
          enable(false);
          notify(
            "GPS denied. Allow Location in browser site permissions or use Profile for manual coordinates.",
          );
        } else
          notify("GPS unavailable · check location services or use Profile.");
      },
      { enableHighAccuracy: true, maximumAge: 0, timeout: 18000 },
    );
    return () => {
      closed = true;
      navigator.geolocation.clearWatch(id);
    };
  }, [enabled, active, version, accept]);
  async function stop() {
    enable(false);
    notify("");
    try {
      await sending.current?.catch(() => undefined);
      accept(await phone("location", undefined, "DELETE"));
    } catch {
      notify("Sharing stopped locally. Reconnect to clear the last fix.");
    }
  }
  return { active, enabled, message, notify, stop, enable };
}
function Shift() {
  const { s, accept, offline } = useLive(true),
    pos = usePosition(s, accept);
  const [tab, go] = useState("Home"),
    [busy, wait] = useState(false),
    [error, warn] = useState(""),
    [dialog, show] = useState(""),
    [seen, view] = useState(-1);
  if (!s || !s.assignment) return <p>{offline || "Connecting…"}</p>;
  if (s.ended)
    return (
      <div className="dr-page">
        <h1>Shift finished</h1>
        <p>Location sharing stopped. This device has been signed out.</p>
        <button onClick={() => location.reload()}>Connect to Dispatch</button>
      </div>
    );
  const a = s.assignment,
    p = s.plan,
    b = s.bays.find((x) => x.reserved),
    d = a.stops.find((x) => x.id === s.current),
    driving = s.phase === "DRIVING";
  const done = Object.values(s.results).filter((x) => x === "Completed").length;
  const [act, label] = actions[s.phase] || ["", ""];
  const updated =
    s.phase === "ROUTE_ASSIGNED" &&
    s.previous &&
    s.previous !== s.reservation &&
    seen !== s.route_version;
  const reasons =
    dialog === "report"
      ? parking
      : dialog === "fail"
        ? failure
        : [...support, "Inaccessible entrance", "Oversized package"];
  const dest = s.parked && d ? d : b;
  const leg = s.parked
    ? p?.foot.legs[d ? a.stops.indexOf(d) : a.stops.length]
    : p?.road;
  async function send(action: string, reason = "", note = "") {
    if (!s || busy) return;
    wait(true);
    warn("");
    try {
      const next = await phone("live/action", {
        action,
        reason,
        note,
        request_id: crypto.randomUUID(),
        revision: s.revision,
        route_version: s.route_version,
        target: ["complete", "fail"].includes(action)
          ? s.current || ""
          : s.reservation || "",
      });
      if (action === "end" || action === "logout")
        localStorage.removeItem("parkroute.connected");
      if (action === "logout") {
        location.reload();
        return;
      }
      accept(next);
      show("");
      go("Home");
    } catch (e) {
      warn((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <div className="dr-head">
        <strong className="dr-logo">
          <MapPin size={19} />
          ParkRoute
        </strong>
        <button disabled={driving} onClick={() => go("Profile")}>
          {pos.active && pos.enabled
            ? s.location
              ? "GPS on"
              : "Locating"
            : s.location
              ? "Last fix"
              : "GPS off"}
        </button>
        <button
          disabled={driving}
          aria-label="Activity"
          onClick={() => go("History")}
        >
          <Bell size={19} />
        </button>
      </div>
      <div className="dr-progress">
        <div>
          <strong>
            {done} / {a.stops.length} delivered
          </strong>
          <span>{s.phase.replaceAll("_", " ")}</span>
        </div>
        <div className="dr-track">
          <div
            style={{
              background: "#087F5B",
              height: 6,
              width: (100 * done) / a.stops.length + "%",
            }}
          />
        </div>
      </div>
      {(offline || error || pos.message) && (
        <div role="alert" className="fieldAlert">
          {offline || error || pos.message}
        </div>
      )}
      <div className="fieldMap" hidden={tab !== "Home" || !!dialog}>
        <LiveMap s={s} driver />
      </div>
      {tab === "Home" && !dialog ? (
        <>
          <div className="fieldSheet" key={s.phase + s.route_version}>
            {updated ? (
              <>
                <h1>Parking location updated</h1>
                <p>
                  {s.previous} → {p?.name} ({s.reservation}) · {p?.foot.meters}{" "}
                  m walk
                </p>
                <p>
                  {s.events.find((e) => e.bay === s.previous)?.message} ·{" "}
                  {p?.reason}
                </p>
              </>
            ) : (
              <>
                <h1>
                  {s.ended
                    ? "Shift finished"
                    : s.parked
                      ? d?.id || "Return to " + b?.name
                      : b?.name || d?.id || a.vehicle}
                </h1>
                {b && (
                  <p>
                    Bay {b.id} · {b.access} ·{" "}
                    {condition(b).replaceAll("_", " ")} · Verify on site
                  </p>
                )}
                {d && (
                  <p>
                    {d.id} · {d.count} packages · {d.weight} kg ·{" "}
                    {d.instructions}
                  </p>
                )}
              </>
            )}
            {p && (
              <p>
                Google Maps · {leg?.meters} m · {leg && duration(leg.seconds)}{" "}
                {!s.parked
                  ? " · ETA " + new Date(p.arrival * 1000).toLocaleTimeString()
                  : " · Use caution. Walking routes may lack safe paths."}
              </p>
            )}
            {s.phase === "PARKED" && (
              <p>
                Check all {a.stops.reduce((sum, x) => sum + x.count, 0)}{" "}
                packages before walking. Open Deliveries for your manifest.
              </p>
            )}
            {s.phase === "PACKAGES_READY" &&
              a.stops.map((x) => (
                <p key={x.id}>
                  {x.id} / {x.count} packages / {x.weight} kg / {x.instructions}
                </p>
              ))}
            {s.error && <p role="alert">{s.error}</p>}
            {!s.configured && <p>Live routing needs a dispatcher API key.</p>}
            {pos.active && !driving && (
              <>
                <p>{gps(s.location)}</p>
                {!pos.enabled && !s.location && (
                  <button onClick={() => pos.enable(true)}>
                    Enable location sharing
                  </button>
                )}
              </>
            )}
            {pos.active && driving && <p>{gps(s.location)}</p>}
            {driving && <p>Keep your phone down until safely stopped.</p>}
            {updated ? (
              <button
                className="dr-primary"
                onClick={() => view(s.route_version)}
              >
                View Updated Route
              </button>
            ) : (
              act && (
                <button
                  className="dr-primary"
                  disabled={busy || !!offline}
                  onClick={() =>
                    act === "confirm" ? show("complete") : send(act)
                  }
                >
                  {busy ? "Updating…" : label}
                </button>
              )
            )}
            {pos.active && !driving && (pos.enabled || s.location) && (
              <button onClick={pos.stop}>Stop sharing</button>
            )}
            {!updated && (
              <>
                {dest &&
                  ["ROUTE_ASSIGNED", "WALKING", "RETURNING"].includes(
                    s.phase,
                  ) && (
                    <a
                      target="_blank"
                      rel="noreferrer"
                      href={
                        "https://www.google.com/maps/dir/?api=1&destination=" +
                        dest.latitude +
                        "," +
                        dest.longitude +
                        "&travelmode=" +
                        (s.parked ? "walking" : "driving")
                      }
                    >
                      Open Google Maps directions
                    </a>
                  )}
                {["ARRIVED", "ROUTE_ASSIGNED"].includes(s.phase) && (
                  <button onClick={() => show("report")}>
                    Parking unavailable?
                  </button>
                )}
                {s.phase === "AT_CUSTOMER" && (
                  <button onClick={() => show("fail")}>
                    Unable to deliver
                  </button>
                )}
                {pos.active && !driving && (
                  <button onClick={() => show("help")}>
                    Request assistance
                  </button>
                )}
              </>
            )}
          </div>
        </>
      ) : (
        <div className="dr-page">
          {dialog ? (
            <form
              key={dialog}
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                void send(
                  dialog,
                  String(f.get("reason") || ""),
                  String(f.get("note") || ""),
                );
              }}
            >
              <h1>
                {dialog === "complete"
                  ? "Confirm handoff · " + d?.id
                  : dialog === "report"
                    ? "Parking unavailable · " + b?.name
                    : dialog === "fail"
                      ? "Delivery failed"
                      : "Request assistance"}
              </h1>
              {dialog !== "complete" && (
                <select name="reason" aria-label="Reason">
                  {reasons.map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              )}
              <textarea
                name="note"
                placeholder="Optional note · omit personal details"
                maxLength={240}
              />
              <button disabled={busy || !!offline} className="dr-primary">
                {busy
                  ? "Updating…"
                  : dialog === "complete"
                    ? "Mark delivered"
                    : "Send report"}
              </button>
              <button type="button" disabled={busy} onClick={() => show("")}>
                Cancel
              </button>
            </form>
          ) : (
            <>
              <h1>{tab}</h1>
              {tab === "Profile" ? (
                <>
                  <p>
                    {a.vehicle} · {gps(s.location)}
                  </p>
                  {pos.active && (
                    <>
                      {pos.enabled || s.location ? (
                        <button onClick={pos.stop}>Stop sharing</button>
                      ) : (
                        <button onClick={() => pos.enable(true)}>
                          Enable location sharing
                        </button>
                      )}
                      {!pos.enabled && (
                        <form
                          onSubmit={async (e) => {
                            e.preventDefault();
                            const f = new FormData(e.currentTarget);
                            try {
                              accept(
                                await phone("location", {
                                  source: "MANUAL",
                                  latitude: Number(f.get("latitude")),
                                  longitude: Number(f.get("longitude")),
                                  timestamp: now(),
                                  route_version: s.route_version,
                                }),
                              );
                              pos.notify("");
                              go("Home");
                            } catch (e) {
                              warn((e as Error).message);
                            }
                          }}
                        >
                          <p>Share a manual position only while stopped.</p>
                          {["latitude", "longitude"].map((k) => (
                            <input
                              required
                              key={k}
                              type="number"
                              step="any"
                              name={k}
                              placeholder={k}
                              aria-label={k}
                            />
                          ))}
                          <button>Share manual position</button>
                        </form>
                      )}
                    </>
                  )}
                  <button onClick={() => send("logout")}>Sign out</button>
                </>
              ) : tab === "History" ? (
                s.events.map((e) => (
                  <p key={e.id}>
                    <strong>{e.message}</strong>
                    <br />
                    {at(e.time)} {e.note}
                  </p>
                ))
              ) : (
                <>
                  <p>
                    One walking trip · up to {a.kg} kg, {a.packages} packages
                    and {a.meters} m including return. Planned{" "}
                    {p?.foot.meters ?? "—"} m.
                  </p>
                  {a.stops.map((x) => (
                    <p key={x.id}>
                      <strong>
                        {x.id} · {s.results[x.id] || "Pending"}
                      </strong>
                      <br />
                      {x.count} packages · {x.weight} kg · {x.instructions}
                      <br />
                      {x.latitude}, {x.longitude}
                    </p>
                  ))}
                  <button onClick={() => show("help")}>
                    Request assistance
                  </button>
                </>
              )}
            </>
          )}
        </div>
      )}
      <div className="dr-nav">
        {[Home, Package, History, User].map((Icon, i) => {
          const name = ["Home", "Deliveries", "History", "Profile"][i];
          return (
            <button
              key={name}
              aria-current={tab === name ? "page" : undefined}
              disabled={driving || busy}
              onClick={() => {
                show("");
                go(name);
                warn("");
              }}
            >
              <Icon size={20} />
              {name}
            </button>
          );
        })}
      </div>
    </>
  );
}
