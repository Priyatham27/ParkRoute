"use client";
import { useState, useEffect, ReactNode, FormEvent } from "react";
import { QRCodeSVG } from "qrcode.react";
import { LiveMap, mapsKey } from "./LiveMap";
import { Point, gps, condition, Live, Bay, useLive, now } from "./live";
import { call, isFieldPreview, ValidationError } from "./types";
import { at, duration } from "./app/driver/model";
import Historical from "./Historical";
import "./workspace.css";

export default function Workspace({ children }: { children: ReactNode }) {
  const [mode, choose] = useState(mapsKey ? "Live Operations" : "Simulation");
  return (
    <>
      <div className="modes">
        <strong>ParkRoute</strong>
        <select
          aria-label="Operational mode"
          value={mode}
          onChange={(e) => choose(e.target.value)}
        >
          {["Live Operations", "Historical Research", "Simulation"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <span>
          {mode === "Simulation"
            ? "Simulated dispatch"
            : mode === "Live Operations"
              ? "Field dispatch"
              : "Amazon · Research Lab"}
        </span>
      </div>
      {mode === "Simulation" ? (
        children
      ) : (
        <div id="ops">
          {mode === "Live Operations" ? <Overview /> : <Historical />}
        </div>
      )}
    </>
  );
}

function Overview() {
  const { s, accept, offline } = useLive();
  const [mobile, setMobile] = useState<{
    enabled: boolean;
    origin: string | null;
  }>();
  useEffect(() => {
    if (!isFieldPreview()) return;
    let active = true;
    const check = () =>
      call("admin/live/mobile")
        .then((data) => {
          if (active) setMobile(data);
        })
        .catch(() => {
          if (active) setMobile(undefined);
        });
    void check();
    const timer = setInterval(check, 5000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);
  const [panel, open] = useState("Overview"),
    [edit, select] = useState<Bay>(),
    [picked, pick] = useState<Record<number, Point>>({}),
    [target, focus] = useState(0),
    [qr, issue] = useState<{
      url: string;
      token: string;
      code: string;
      expires: number;
      invitation: string;
    }>(),
    [copied, copy] = useState(false),
    [error, warn] = useState(""),
    [busy, wait] = useState(false);
  if (!s) return <p>{offline || "Connecting…"}</p>;
  const a = s.assignment,
    p = s.plan,
    active = a && !s.ended;
  const issues = s.events.filter(
    (e) => !e.resolved && ["parking", "issue"].includes(e.kind),
  );
  function change(name: string, b?: Bay) {
    select(b);
    pick({});
    focus(0);
    open(name);
    warn("");
    issue(undefined);
  }
  async function update(path: string, body: unknown = {}) {
    wait(true);
    warn("");
    try {
      const result = await call("admin/live/" + path, body);
      if (result.token) {
        copy(false);
        issue({
          ...result,
          url: (result.origin || location.origin) + "/driver/live",
        });
        accept(await call("admin/live"));
      } else {
        accept(result);
        change("Overview");
      }
    } catch (e) {
      const error =
        e instanceof Error ? e : new Error("Unable to save changes.");
      if (path === "assign" || path === "bay") return error;
      warn(error.message);
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <div className="opRow">
        <h1>Live Operations</h1>
        <span>{offline || "Connected · updated " + at(s.updated)}</span>
        <button onClick={() => change("Overview")}>Overview</button>
        <button onClick={() => change("Parking")}>Parking</button>
        {!active && (
          <button className="strong" onClick={() => change("Dispatch")}>
            Create dispatch
          </button>
        )}
        {active && (
          <button onClick={() => update("pair")} disabled={busy}>
            Connect Driver
          </button>
        )}
      </div>
      {mobile?.enabled && (
        <div className="opPanel">
          {mobile.origin ? (
            <>
              <b>Phone access ready</b>
              <p>
                <a
                  href={mobile.origin + "/driver/live"}
                  target="_blank"
                  rel="noreferrer"
                >
                  {mobile.origin}/driver/live
                </a>
              </p>
              <p>
                Allow {mobile.origin + "/*"} on your Google Maps browser key.
                Use Connect Driver after assignment.
              </p>
            </>
          ) : (
            <p role="status">
              Waiting for a verified HTTPS driver link. The dashboard is
              available on this laptop. If the tunnel stops, restart the mobile
              preview.
            </p>
          )}
        </div>
      )}
      {!s.configured && (
        <p role="status">
          Google Routes unavailable · configure the server key before starting a
          route.
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {qr && active && (
        <div className="opPanel connectBox">
          {s.invitation === qr.invitation && qr.expires > now() ? (
            <>
              {qr.url.startsWith("https://") && (
                <QRCodeSVG
                  value={qr.url + "#live=" + qr.token}
                  size={184}
                  marginSize={4}
                />
              )}
              <div>
                <h2>Connect driver / {a.vehicle}</h2>
                <p>
                  {qr.url.startsWith("https://")
                    ? "Scan the QR or open the link and enter this code."
                    : "Open the driver screen locally to test this code."}
                </p>
                <strong className="pairDigits" data-testid="pair-code">
                  {qr.code}
                </strong>
                <p>
                  One use / expires in {Math.ceil(qr.expires - now())} seconds
                </p>
                {qr.url.startsWith("https://") ? (
                  <p>{qr.url}</p>
                ) : (
                  <p role="alert">
                    Local preview only. Start with -Mobile and wait for HTTPS,
                    then generate a new code.
                  </p>
                )}
                <div className="opRow">
                  <button
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(qr.url);
                        copy(true);
                      } catch {
                        warn("Select and copy the link manually.");
                      }
                    }}
                  >
                    {copied ? "Copied" : "Copy driver link"}
                  </button>
                  <a
                    href={qr.url + "#live=" + qr.token}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Open driver
                  </a>
                  <button onClick={() => issue(undefined)}>Hide code</button>
                </div>
              </div>
            </>
          ) : (
            <p>
              {qr.expires <= now()
                ? "Code expired."
                : "Invitation used or replaced."}{" "}
              Select Connect Driver for a new code.
            </p>
          )}
        </div>
      )}
      <div className="opStats">
        {[
          ["Active drivers", Number(!!active && !!s.started)],
          [
            "Completed deliveries",
            Object.values(s.results).filter((v) => v === "Completed").length,
          ],
          ["Assigned bays", Number(!!s.reservation)],
          ["Open issues", issues.length],
        ].map(([k, v]) => (
          <div className="opPanel" key={k}>
            {k}
            <strong>{v}</strong>
          </div>
        ))}
      </div>
      <div className="opGrid">
        <LiveMap
          s={s}
          pick={
            panel !== "Overview"
              ? (p) => pick((prev) => ({ ...prev, [target]: p }))
              : undefined
          }
        />
        <div className="opPanel opDetail">
          {panel === "Overview" ? (
            <>
              <h2>
                {a
                  ? a.vehicle + " · " + s.phase.replaceAll("_", " ")
                  : "No dispatch yet"}
              </h2>
              <p>
                {a
                  ? gps(s.location)
                  : "Add observed bays and create a geographical assignment to get started."}
              </p>
              {s.error && <p role="alert">{s.error}</p>}
              {a?.stops.map((d) => (
                <p key={d.id}>
                  <b>{d.id}</b> · {d.count} packages · {d.weight} kg ·{" "}
                  {s.results[d.id] || "Pending"}
                </p>
              ))}
              {s.reservation && (
                <h2>
                  {s.parked ? "Parked" : "Reserved"} · {s.reservation}
                </h2>
              )}
              {p && (
                <>
                  <p>
                    {p.source} at {at(p.evaluated)} · {p.count} stops
                  </p>
                  <h2>
                    {p.name} · ETA{" "}
                    {new Date(p.arrival * 1000).toLocaleTimeString()}
                  </h2>
                  <p>
                    {p.reason}{" "}
                    {p.alternative &&
                      "Alternative " +
                        p.alternative.name +
                        " · " +
                        duration(p.alternative.total)}
                  </p>
                  <p>
                    Drive {duration(p.drive)} · search {duration(p.search)} ·
                    wait {duration(p.wait)} · walk {duration(p.walking)} (
                    {p.foot.meters} m) · service {duration(p.service)} · risk{" "}
                    {duration(p.failure)} · total {duration(p.total)}
                  </p>
                  <p>
                    Planned slot {at(p.start)} – {at(p.end)}. Reservation does
                    not guarantee availability. Walking directions may lack safe
                    paths. Use caution.
                  </p>
                </>
              )}
              {active &&
                s.started &&
                !s.parked &&
                s.phase !== "ALL_RESOLVED" && (
                  <button disabled={busy} onClick={() => update("replan")}>
                    Recalculate route
                  </button>
                )}
              {issues.map((e) => (
                <div key={e.id}>
                  <p role="alert">
                    {e.message} {e.note}
                  </p>
                  <button
                    disabled={busy}
                    onClick={() => update("resolve/" + e.id)}
                  >
                    Acknowledge
                  </button>
                </div>
              ))}
              {active && !s.parked && s.phase !== "DRIVING" && (
                <button
                  disabled={busy}
                  onClick={() =>
                    confirm("Cancel assignment and disconnect the driver?") &&
                    update("cancel?version=" + s.route_version)
                  }
                >
                  Cancel dispatch
                </button>
              )}
            </>
          ) : (
            <Editor
              key={panel + edit?.id}
              bay={edit}
              parking={panel === "Parking"}
              picked={picked}
              target={target}
              focus={focus}
              save={update}
              busy={busy}
            />
          )}
        </div>
      </div>
      <div className="opGrid">
        <div className="opPanel">
          <h2>Parking · reported conditions</h2>
          {!s.bays.length && <p>No observations yet.</p>}
          {s.bays.map((b) => (
            <div className="opRow" key={b.id}>
              <p>
                <b>
                  {b.id} · {b.name}
                </b>{" "}
                {condition(b)} {b.reserved && " · RESERVED"}
                <br />
                {b.reporter} · {at(b.observed)} · TTL {b.ttl} min ·{" "}
                {b.permitted ? "Access verified" : "Access unverified"}
              </p>
              <button
                onClick={() => {
                  change("Parking", b);
                  window.scrollTo(0, 0);
                }}
              >
                Edit {b.id}
              </button>
            </div>
          ))}
        </div>
        <div className="opPanel opDetail">
          <h2>Activity</h2>
          {s.events.map((e) => (
            <p key={e.id}>
              <b>{e.message}</b> {e.note}
              <br />
              {at(e.time)} {e.resolved && " · Acknowledged"}
            </p>
          ))}
        </div>
      </div>
    </>
  );
}
function Editor({
  bay,
  parking,
  picked,
  target,
  focus,
  save,
  busy,
}: {
  bay?: Bay;
  parking: boolean;
  picked: Record<number, Point>;
  target: number;
  focus: (n: number) => void;
  save: (path: string, body: unknown) => Promise<Error | undefined>;
  busy: boolean;
}) {
  const [n, count] = useState(1);
  const [issue, report] = useState<{ field: string; message: string }>();
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    report(undefined);
    function fail(field: string, message: string) {
      if (!form.isConnected) return;
      const input = form.elements.namedItem(field);
      report({
        field: input instanceof HTMLInputElement ? field : "",
        message,
      });
      if (input instanceof HTMLInputElement) {
        input.focus({ preventScroll: true });
        input.scrollIntoView({ block: "center" });
      }
    }
    async function send(path: string, body: unknown) {
      const error = await save(path, body);
      if (!error) return;
      const loc = error instanceof ValidationError ? error.path : [];
      const index = loc[0] === "stops" ? loc[1] : 0;
      const name = String(loc.at(-1) ?? "");
      const aliases: Record<string, string> = {
        id: "ref",
        latitude: "lat",
        longitude: "lng",
      };
      const key = aliases[name] || name;
      fail(
        loc[0] === "stops" || aliases[name] ? key + index : key,
        error.message,
      );
    }
    const val = (k: string) => String(f.get(k) || "").trim(),
      num = (k: string) => Number(val(k));
    const point = (i: number) => ({
      id: val("ref" + i),
      latitude: num("lat" + i),
      longitude: num("lng" + i),
    });
    const validId = /^[a-zA-Z0-9_-]{1,32}$/;
    const idHint = "Use 1 to 32 letters (A-Z), digits, underscores or hyphens.";
    const refs = new Map<string, number>();
    for (let i = 0; i < n; i++) {
      const ref = val("ref" + i);
      if (!validId.test(ref))
        return fail("ref" + i, "Stop " + (i + 1) + " reference. " + idHint);
      if (refs.has(ref))
        return fail(
          "ref" + i,
          "Stops " +
            refs.get(ref) +
            " and " +
            (i + 1) +
            " share reference " +
            ref +
            ". Enter a unique reference.",
        );
      refs.set(ref, i + 1);
    }
    if (parking)
      await send("bay", {
        ...point(0),
        name: val("name"),
        access: val("access"),
        permitted: f.has("permitted"),
        vehicle: val("vehicle"),
        capacity: num("capacity"),
        opens: num("opens"),
        closes: num("closes"),
        max_minutes: num("max_minutes"),
        search: num("search"),
        failure: num("failure"),
        status: val("status"),
        ttl: num("ttl"),
        busy_lanes: num("busy_lanes"),
        busy_until: val("until") ? new Date(val("until")).getTime() / 1000 : 0,
      });
    else {
      if (!validId.test(val("vehicle")))
        return fail("vehicle", "Vehicle ID. " + idHint);
      const total = Array.from({ length: n }, (_, i) =>
        num("weight" + i),
      ).reduce((a, b) => a + b, 0);
      const payload = num("payload");
      if (total - payload > total * 1e-14)
        return fail(
          "payload",
          "Total weight " +
            Number(total.toPrecision(15)) +
            " kg exceeds vehicle payload " +
            payload +
            " kg. Check stop weights and payload.",
        );
      await send("assign", {
        vehicle: val("vehicle"),
        kg: num("kg"),
        packages: num("packages"),
        meters: num("meters"),
        payload: num("payload"),
        stops: Array.from({ length: n }, (_, i) => ({
          ...point(i),
          count: num("count" + i),
          weight: num("weight" + i),
          service: num("service" + i),
          instructions: val("instructions" + i),
        })),
      });
    }
  }
  function field(
    k: string,
    label: string,
    value?: string | number,
    type = "number",
    optional = false,
  ) {
    const invalid = issue?.field === k;
    const bounds: Record<string, [number, number]> = {
      count: [1, 100],
      service: [1, 7200],
      packages: [1, 40],
      meters: [1, 5000],
    };
    const name = k.replace(/\d+$/, "");
    const limits = bounds[name];
    return (
      <div>
        <label>
          {label}
          <input
            name={k}
            required={!optional}
            type={type}
            aria-invalid={invalid || undefined}
            aria-describedby={invalid ? "editor-error" : undefined}
            min={limits?.[0]}
            max={limits?.[1]}
            step={limits ? 1 : type === "number" ? "any" : undefined}
            defaultValue={value}
            readOnly={!!bay && k === "ref0"}
          />
        </label>
        {invalid && (
          <div id="editor-error" role="alert">
            {issue.message}
          </div>
        )}
      </div>
    );
  }
  return (
    <form onSubmit={submit} onInput={() => report(undefined)}>
      <h2>{parking ? "Report a bay" : "Create dispatch"}</h2>
      <p>
        Use unique references like D01 and D02. Click the map for coordinates or
        type them below.
      </p>
      {Array.from({ length: n }, (_, i) => (
        <div key={i}>
          {!parking && (
            <button type="button" onClick={() => focus(i)}>
              {target === i ? "Map target" : "Select"} · Stop {i + 1}
            </button>
          )}
          {field("ref" + i, "Reference", bay?.id, "text")}
          <div key={picked[i] ? JSON.stringify(picked[i]) : "original"}>
            {field(
              "lat" + i,
              "Latitude",
              picked[i] ? picked[i].latitude : bay?.latitude,
            )}
            {field(
              "lng" + i,
              "Longitude",
              picked[i] ? picked[i].longitude : bay?.longitude,
            )}
          </div>
          {!parking && (
            <>
              {field("count" + i, "Package count")}
              {field("weight" + i, "Total kg")}
              {field("service" + i, "Planned service (s)")}
              {field("instructions" + i, "Handling notes", "", "text", true)}
            </>
          )}
        </div>
      ))}
      {parking ? (
        <>
          {field("name", "Name", bay?.name, "text")}
          {field(
            "vehicle",
            "Only vehicle (optional)",
            bay?.vehicle,
            "text",
            true,
          )}
          {field("access", "Access rules", bay?.access, "text")}
          <label>
            <input
              type="checkbox"
              name="permitted"
              defaultChecked={bay?.permitted}
            />{" "}
            Unloading permission verified
          </label>
          {field("capacity", "Capacity", bay?.capacity ?? 1)}
          {field("opens", "Opens · hour IST", bay?.opens ?? 0)}
          {field("closes", "Closes · hour IST", bay?.closes ?? 24)}
          {field("max_minutes", "Max stay (min)", bay?.max_minutes)}
          {field("search", "Search delay (s)", bay?.search)}
          {field("failure", "Expected disruption (s)", bay?.failure ?? 0)}
          {field("busy_lanes", "Reserved lanes", bay?.busy_lanes ?? 0)}
          {field(
            "until",
            "Until · device time",
            bay && bay.busy_until > now()
              ? new Date(
                  (bay.busy_until - new Date().getTimezoneOffset() * 60) * 1000,
                )
                  .toISOString()
                  .slice(0, 16)
              : "",
            "datetime-local",
            true,
          )}
          <label>
            Observed now
            <select name="status" defaultValue="UNKNOWN">
              {[
                "UNKNOWN",
                "AVAILABLE_REPORTED",
                "OCCUPIED_REPORTED",
                "CLOSED",
              ].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          {field("ttl", "Freshness (min)", bay?.ttl ?? 15)}
        </>
      ) : (
        <>
          {n < 4 && (
            <button
              type="button"
              onClick={() => {
                report(undefined);
                count(n + 1);
                focus(n);
              }}
            >
              Add stop
            </button>
          )}
          {n > 1 && (
            <button
              type="button"
              onClick={() => {
                focus(0);
                report(undefined);
                count(n - 1);
              }}
            >
              Remove last
            </button>
          )}
          <h2>Vehicle & carrying policy</h2>
          {field("vehicle", "Vehicle ID", "", "text")}
          {field("payload", "Payload kg")}
          {field("kg", "Trip kg")}
          {field("packages", "Trip packages")}
          {field("meters", "Max round-trip walk (m)")}
          <small>
            Include the walk back to the vehicle. For 1 km, enter 1000.
          </small>
        </>
      )}
      {issue?.field === "" && (
        <div id="editor-error" role="alert">
          {issue.message}
        </div>
      )}
      <button disabled={busy} className="strong">
        {parking ? "Save observation" : "Assign deliveries"}
      </button>
    </form>
  );
}
