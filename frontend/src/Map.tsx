import {
  MapContainer,
  Polyline,
  Polygon,
  Marker,
  Popup,
  Tooltip,
  TileLayer,
  useMap,
} from "react-leaflet";
import L from "leaflet";
import { State, Run, colors, Row, minutes } from "./types";
import { useEffect, useState, useRef, useCallback } from "react";
import { Layers, LocateFixed, Maximize2, Minimize2 } from "lucide-react";

function Streets({ onFailure }: { onFailure: () => void }) {
  const loaded = useRef(false);
  useEffect(() => {
    const timeout = window.setTimeout(() => {
      if (!loaded.current) onFailure();
    }, 9000);
    return () => window.clearTimeout(timeout);
  }, [onFailure]);
  return (
    <TileLayer
      maxZoom={19}
      url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      attribution='© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
      eventHandlers={{
        tileload: () => {
          loaded.current = true;
        },
        tileerror: () => {
          if (!loaded.current) onFailure();
        },
      }}
    />
  );
}
function Fit({
  points,
  target,
}: {
  points: State["coords"];
  target?: [number, number];
}) {
  const map = useMap();
  const lat = target?.[0],
    lng = target?.[1];
  useEffect(() => {
    if (lat !== undefined && lng !== undefined)
      map.panInside([lat, lng], { padding: [65, 80], animate: true });
  }, [lat, lng, map]);
  useEffect(() => {
    const obs = new ResizeObserver(() => {
      if (!map.getContainer().isConnected) return;
      map.invalidateSize({ animate: false });
      map.fitBounds(points, { padding: [32, 48], animate: false });
    });
    obs.observe(map.getContainer());
    return () => obs.disconnect();
  }, [map, points]);
  return (
    <button
      className="fit"
      aria-label="Fit district"
      onClick={() => map.fitBounds(points, { padding: [32, 48] })}
    >
      <LocateFixed size={16} />
    </button>
  );
}
const icon = (label: string, bg: string, size: number, kind: string) =>
  L.divIcon({
    className: "pin " + kind,
    iconSize: [size, size],
    html: '<span style="background:' + bg + '">' + label + "</span>",
  });
const streets = Array.from({ length: 36 }, (_, i) =>
  i < 15 ? [21 * i, 21 * i + 20] : [i - 15, i - 15 + 294],
);
const points = [1, 19, 295, 313];
export default function MapView({
  s,
  r,
  vehicle,
  inspect,
  osm,
  setMap,
  light,
}: {
  s: State;
  r: Run;
  vehicle: string;
  inspect: (x: Row) => void;
  osm: boolean;
  setMap: (enabled: boolean) => void;
  light: boolean;
}) {
  const [hidden, set] = useState<string[]>(["Baseline"]);
  const [expanded, expand] = useState(false);
  const [failed, fail] = useState(() => !navigator.onLine);
  const fallback = useCallback(() => fail(true), []);
  useEffect(() => {
    const offline = () => fail(true),
      online = () => fail(false),
      escape = (e: KeyboardEvent) => {
        if (e.key === "Escape") expand(false);
      };
    window.addEventListener("offline", offline);
    window.addEventListener("online", online);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("offline", offline);
      window.removeEventListener("online", online);
      window.removeEventListener("keydown", escape);
    };
  }, []);
  const show = (k: string) => !hidden.includes(k);
  const p = s.coords;
  const [bounds] = useState(() => points.map((i) => p[i]));
  const line = (a: number[]) => a.map((i) => p[i]);
  const rows = r.rows.filter((x) => !vehicle || x.vehicle === vehicle);
  const done = s.manual
    ? new Set(
        Object.values(s.operations.drivers).flatMap((d) =>
          Object.keys(d.results).filter((id) => d.results[id] === "Completed"),
        ),
      )
    : new Set(
        rows.flatMap((x) =>
          Object.keys(x.done).filter((id) => x.done[id] <= s.now),
        ),
      );
  const tiles = osm && !failed;
  return (
    <div className={"canvas" + (expanded ? " expanded" : "")}>
      <div className="map-tools">
        <button
          type="button"
          aria-label="OpenStreetMap"
          aria-pressed={tiles}
          onClick={() => {
            fail(false);
            setMap(!tiles);
          }}
        >
          {tiles ? "OpenStreetMap" : osm ? "Offline · Retry" : "Street map"}
        </button>
        <button
          type="button"
          title={expanded ? "Exit full screen" : "Full screen map"}
          aria-label={expanded ? "Exit full screen" : "Full screen map"}
          onClick={() => expand(!expanded)}
        >
          {expanded ? <Minimize2 /> : <Maximize2 />}
        </button>
      </div>
      <details className="layers">
        <summary>
          <Layers size={15} /> Layers
        </summary>
        {[
          "Driving",
          "Walking",
          "Deliveries",
          "Bays",
          "Vehicles",
          "Depots",
          "Baseline",
        ].map((k) => (
          <label key={k}>
            <input
              type="checkbox"
              checked={show(k)}
              onChange={() =>
                set(show(k) ? [...hidden, k] : hidden.filter((i) => i !== k))
              }
            />
            {k}
          </label>
        ))}
      </details>
      <MapContainer
        bounds={bounds}
        boundsOptions={{ padding: [32, 48] }}
        zoomSnap={0.1}
        zoomAnimation={false}
        fadeAnimation={false}
        markerZoomAnimation={false}
        key={String(tiles)}
        attributionControl={tiles}
        preferCanvas
      >
        <Fit
          points={bounds}
          target={
            r.positions[vehicle] ? p[r.positions[vehicle].node] : undefined
          }
        />
        {tiles ? (
          <Streets onFailure={fallback} />
        ) : (
          <>
            {Array.from({ length: 280 }, (_, i) => {
              const a = i + Math.floor(i / 20);
              return (
                <Polygon
                  key={i}
                  positions={line([a, a + 1, a + 22, a + 21])}
                  pathOptions={{
                    stroke: false,
                    fillOpacity: 1,
                    fillColor: [
                      22, 23, 42, 43, 173, 174, 193, 194, 250, 251,
                    ].includes(i)
                      ? light
                        ? "#c6e7d5"
                        : "#193e3b"
                      : light
                        ? "#e4ebf1"
                        : ["#172638", "#19293c", "#162436", "#1c2c40"][
                            (i * 7) % 4
                          ],
                  }}
                />
              );
            })}
            {streets.map((a, i) => (
              <Polyline
                key={i}
                positions={line(a)}
                pathOptions={{
                  color: light
                    ? i % 5 === 2
                      ? "#becbd8"
                      : "#ffffff"
                    : i % 5 === 2
                      ? "#415268"
                      : "#2c3d50",
                  weight: i % 5 === 2 ? 6 : 2,
                  opacity: 0.9,
                }}
              />
            ))}
            {[
              [48, "DWARAKA NAGAR"],
              [242, "ASILMETTA"],
              [101, "Sector 3"],
              [212, "Market Road"],
            ].map(([i, label]) => (
              <Marker
                key={i}
                position={p[+i]}
                icon={L.divIcon({
                  className: "district",
                  html: String(label),
                  iconSize: [130, 14],
                })}
              />
            ))}
          </>
        )}
        {show("Baseline") &&
          s.runs[0].rows.map((x, i) => (
            <Polyline
              key={i}
              positions={line(x.route)}
              pathOptions={{ weight: 8, color: "#94a3b8" }}
            />
          ))}
        {rows.map((x) => (
          <span key={x.ids[0]}>
            {show("Driving") && (
              <Polyline
                positions={line(x.route)}
                pathOptions={{
                  weight: 4,
                  color: colors[x.carrier],
                  opacity: 1,
                }}
                eventHandlers={{ click: () => inspect(x) }}
              />
            )}
            {show("Walking") && (
              <Polyline
                positions={line(x.foot)}
                pathOptions={{
                  weight: 3,
                  color: tiles || light ? "#743fb8" : "#c4a4ff",
                  dashArray: "5 6",
                  opacity: 1,
                }}
                eventHandlers={{ click: () => inspect(x) }}
              />
            )}
          </span>
        ))}
        {show("Deliveries") &&
          s.deliveries
            .filter((d) => !vehicle || d.vehicle === vehicle)
            .map((d) => (
              <Marker
                key={d.id}
                position={p[d.node]}
                icon={icon(
                  "",
                  done.has(d.id) ? "#25da92" : "#f1f5ff",
                  10,
                  "customer",
                )}
              >
                <Popup>
                  {d.id} · {d.vehicle} · {d.weight} kg
                  <br />
                  Service {d.service}s · Due +{minutes(d.deadline)}
                </Popup>
              </Marker>
            ))}
        {show("Bays") &&
          s.bays.map((b) => {
            const group = rows.filter((x) => x.bay === b.id);
            return (
              <Marker
                key={b.id}
                position={p[b.node]}
                icon={icon(
                  "P",
                  b.closed
                    ? "#ef4444"
                    : (
                          s.manual
                            ? Object.values(s.operations.drivers).some(
                                (d) => d.parked === b.id,
                              )
                            : group.some(
                                (x) => x.start <= s.now && s.now < x.end,
                              )
                        )
                      ? "#ed923c"
                      : group.length
                        ? "#0ba990"
                        : "#586c85",
                  26,
                  "bay",
                )}
              >
                <Tooltip>
                  {b.id} · {b.closed ? "Closed" : group.length + " visits"}
                </Tooltip>
                <Popup>
                  {b.id} · {b.capacity} lane(s) · {b.search}s search
                  {group.map((x) => (
                    <button key={x.ids[0]} onClick={() => inspect(x)}>
                      {x.vehicle} · {x.ids.join(", ")}
                    </button>
                  ))}
                </Popup>
              </Marker>
            );
          })}
        {show("Depots") &&
          [...new Set(s.vehicles.map((v) => v.node))].map((i) => (
            <Marker
              key={i}
              position={p[i]}
              icon={icon("D", "#475569", 24, "bay")}
            >
              <Tooltip>Depot</Tooltip>
            </Marker>
          ))}
        {show("Vehicles") &&
          s.vehicles
            .filter((v) => !vehicle || v.id === vehicle)
            .map((v) => {
              const q = r.positions[v.id];
              return (
                <span key={v.id}>
                  <Marker
                    zIndexOffset={500}
                    position={p[q.node]}
                    icon={L.divIcon({
                      className: "pin vehicle",
                      iconSize: [32, 32],
                      iconAnchor: [
                        16 +
                          s.vehicles
                            .filter(
                              (a) =>
                                (!vehicle || a.id === vehicle) &&
                                r.positions[a.id].node === q.node,
                            )
                            .findIndex((a) => a.id === v.id) *
                            34,
                        45,
                      ],
                      html:
                        '<span style="background:' +
                        colors[v.carrier] +
                        '">' +
                        v.id +
                        "</span>",
                    })}
                  >
                    <Tooltip>
                      {s.carriers[v.carrier]} · {q.status}
                    </Tooltip>
                  </Marker>
                  {q.driver != null && (
                    <Marker
                      position={p[q.driver]}
                      icon={icon("●", "#8659cf", 17, "")}
                    />
                  )}
                </span>
              );
            })}
      </MapContainer>
      <div className="legend">
        <span>{tiles ? "Simulated routes" : "Synthetic grid"}</span>{" "}
        <b style={{ color: light ? "#1659ad" : colors.A }}>━ SwiftDrop</b>
        <b style={{ color: light ? "#994500" : colors.B }}>━ UrbanParcel</b>
        <b style={{ color: light ? "#673bb2" : "#c4a4ff" }}>┄ Walk</b>● Stop{" "}
        <b>P Bay</b> D Depot
      </div>
    </div>
  );
}
