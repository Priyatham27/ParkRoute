"use client";
import { useState, useEffect, ReactNode } from "react";
import { QRCodeSVG } from "qrcode.react";
import { Smartphone, Copy, ExternalLink } from "lucide-react";
import { State, call, SignInRequired } from "./types";

export function AdminGate({ children }: { children: ReactNode }) {
  const [ready, set] = useState<boolean | null>(null),
    [error, warn] = useState("");
  async function enter(k?: string) {
    if (k !== undefined) sessionStorage.setItem("dispatcher", k);
    try {
      await call("admin/version");
      set(true);
    } catch (e) {
      if (e instanceof SignInRequired) {
        sessionStorage.removeItem("dispatcher");
        set(false);
        warn(k === undefined ? "" : "Check the dispatcher key.");
      } else {
        set(null);
        warn("Unable to reach the dispatch service.");
      }
    }
  }
  useEffect(() => {
    queueMicrotask(() => void enter());
  }, []);
  if (ready === null)
    return (
      <main role="status">
        {error || "Connecting to dispatch..."}
        {error && (
          <button
            onClick={() => {
              warn("");
              void enter();
            }}
          >
            Retry connection
          </button>
        )}
      </main>
    );
  if (ready) return children;
  return (
    <main style={{ maxWidth: 460, margin: "12vh auto", padding: 20 }}>
      <article>
        <h1>ParkRoute · Dispatch</h1>
        <p>
          Private demonstration • Enter the key from the backend’s .env.admin
          file or configured administrator key.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void enter(String(new FormData(e.currentTarget).get("key")).trim());
          }}
        >
          <input
            type="password"
            required
            name="key"
            autoComplete="current-password"
            aria-label="Dispatcher key"
          />
          <button className="primary">Open dashboard</button>
        </form>
        <p role="alert">{error}</p>
      </article>
    </main>
  );
}
export function DriverPanel({
  state: s,
  vehicle,
  publish,
}: {
  state: State;
  vehicle: string;
  publish: (s: State) => void;
}) {
  const [open, show] = useState(false),
    [host, change] = useState(""),
    [id, pick] = useState(""),
    [token, setToken] = useState(""),
    [hint, say] = useState("");
  const [clock, now] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => now(Date.now() / 1000), 4000);
    return () => clearInterval(timer);
  }, []);
  const chosen = id || vehicle;
  const ops = s.operations;
  const d = ops.drivers[chosen];
  async function issue() {
    try {
      say("");
      setToken("");
      setToken(
        (
          await call("admin/driver-pairing", {
            vehicle: chosen,
            dispatch: s.dispatch,
          })
        ).token,
      );
    } catch (e) {
      say((e as Error).message);
    }
  }
  let origin = "";
  try {
    const u = new URL(host);
    if (
      ["http:", "https:"].includes(u.protocol) &&
      !u.username &&
      !u.password &&
      !/^(localhost|127\.|0\.0\.0\.0|\[::1\])/i.test(u.hostname)
    )
      origin = u.origin;
  } catch {}
  const path = "/driver/access#pair=" + token;
  const link = origin + path;
  const count = ops.events.filter(
    (e) => ["parking", "failure", "help"].includes(e.kind) && !e.resolved,
  ).length;
  return (
    <article
      style={{ margin: "10px 0", padding: 12, overflowWrap: "anywhere" }}
    >
      <div className="bar" style={{ flexWrap: "wrap" }}>
        <button
          onClick={() => {
            show(!open);
            pick(vehicle);
            setToken("");
            change(process.env.NEXT_PUBLIC_DRIVER_ORIGIN || location.origin);
          }}
        >
          <Smartphone size={17} />
          {open ? "Close driver panel" : "Open Driver App"}
        </button>
        <strong>
          {s.manual
            ? "Manual · " +
              Object.values(ops.drivers).filter((x) => x.connected).length +
              " paired"
            : "Automatic simulation"}
        </strong>
        {count > 0 && (
          <b className="accent">
            {count} {count === 1 ? "issue" : "issues"}
          </b>
        )}
        <small>
          {ops.events[0] &&
            ops.events[0].vehicle + " · " + ops.events[0].message}
        </small>
      </div>
      {open && (
        <div className="split" style={{ marginTop: 12 }}>
          <div>
            <h2>Demo driver {chosen}</h2>
            <label>
              Vehicle{" "}
              <select
                aria-label="Pair vehicle"
                value={chosen}
                onChange={(e) => {
                  pick(e.target.value);
                  setToken("");
                  say("");
                }}
              >
                {s.vehicles.map((v) => (
                  <option key={v.id}>{v.id}</option>
                ))}
              </select>
            </label>
            <p>
              Pairing pauses automatic simulation until reset. Reset signs all
              drivers out.
            </p>
            <label>
              Trusted phone origin
              <input
                aria-label="Phone origin"
                style={{ width: "100%", minWidth: 0 }}
                placeholder="http://LAN-IP:3000"
                value={host}
                onChange={(e) => change(e.target.value)}
              />
            </label>
            <button className="primary" onClick={issue}>
              Generate driver access
            </button>
            {token && (
              <>
                <p>One use · 5 minutes. Generate another for each preview.</p>
                {origin ? (
                  <>
                    <QRCodeSVG value={link} size={178} marginSize={3} />
                    <p>{link}</p>
                    <button
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(link);
                          say("Copied");
                        } catch {
                          say("Select the displayed link to copy.");
                        }
                      }}
                    >
                      <Copy size={16} />
                      Copy link
                    </button>
                  </>
                ) : (
                  <p>Enter the laptop LAN origin for a phone QR.</p>
                )}
                <a target="_blank" rel="noopener noreferrer" href={path}>
                  <ExternalLink size={16} />
                  Open preview
                </a>
              </>
            )}
            <p role="status">{hint}</p>
          </div>
          <div>
            {d && (
              <>
                <strong>
                  {d.connected
                    ? clock - d.last_contact > 40
                      ? "Connection stale"
                      : "Connected"
                    : "Signed out"}{" "}
                  · {d.phase.replaceAll("_", " ")} · Route {d.route_version}
                </strong>
                <p>
                  {d.current || "No active delivery"} · Bay {d.bay || "—"} ·{" "}
                  {new Date(d.updated * 1000).toLocaleTimeString()}
                </p>
                {Object.entries(d.results).map(([k, v]) => (
                  <div key={k}>
                    {k} · {v}
                  </div>
                ))}
              </>
            )}
            <h2>Driver activity</h2>
            <div style={{ maxHeight: 270, overflow: "auto" }}>
              {ops.events.map((e) => (
                <div key={e.id}>
                  <p>
                    {new Date(e.time * 1000).toLocaleTimeString()} · {e.vehicle}{" "}
                    · {e.message}{" "}
                    {e.delivery && !e.message.includes(e.delivery)
                      ? e.delivery
                      : ""}{" "}
                    {e.note} {e.resolved && " · Acknowledged"}
                  </p>
                  {["parking", "help", "failure"].includes(e.kind) &&
                    !e.resolved && (
                      <form
                        onSubmit={async (ev) => {
                          ev.preventDefault();
                          const data = new FormData(ev.currentTarget);
                          try {
                            await call(
                              "admin/driver-issues/" + e.id + "/resolve",
                              {
                                note: data.get("note"),
                                clear: data.has("clear"),
                              },
                            );
                            publish(await call("simulation/state"));
                          } catch {
                            say("Check driver stage and try again.");
                          }
                        }}
                      >
                        <input
                          name="note"
                          required
                          maxLength={240}
                          aria-label="Dispatcher response"
                          defaultValue="Received by dispatch"
                        />
                        {e.kind === "parking" && (
                          <label>
                            <input name="clear" type="checkbox" />
                            Bay cleared · retry
                          </label>
                        )}
                        <button>Acknowledge</button>
                      </form>
                    )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </article>
  );
}
