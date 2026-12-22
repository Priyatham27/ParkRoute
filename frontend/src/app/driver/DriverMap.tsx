"use client";
import { useEffect, useState, useCallback, memo } from "react";
import {
  MapContainer,
  Marker,
  Popup,
  Pane,
  Polyline,
  TileLayer,
  useMap,
  ZoomControl,
} from "react-leaflet";
import L from "leaflet";
import { LocateFixed, Maximize2, Layers } from "lucide-react";
import { Snapshot, Trip, time } from "./model";

function Controls({ s, r, focus }: { s: Snapshot; r?: Trip; focus?: number }) {
  const m = useMap();
  const lat = s.coords[s.walking ?? s.position];
  const points = JSON.stringify(
    [s.position, ...(r?.route || []), ...(r?.foot || [])].map(
      (n) => s.coords[n],
    ),
  );
  const target =
    focus === undefined ? undefined : JSON.stringify(s.coords[focus]);
  const fit = useCallback(() => {
    const animate = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (target) m.setView(JSON.parse(target), 18, { animate });
    else
      m.fitBounds(JSON.parse(points), {
        paddingTopLeft: [60, 56],
        paddingBottomRight: [89, 42],
        maxZoom: 18,
        animate,
        duration: 0.35,
      });
  }, [points, m, target]);
  useEffect(() => {
    let t: number;
    const observer = new ResizeObserver(() => {
      m.invalidateSize({ pan: false });
      clearTimeout(t);
      t = window.setTimeout(fit, 100);
    });
    observer.observe(m.getContainer());
    fit();
    return () => {
      clearTimeout(t);
      observer.disconnect();
    };
  }, [fit, m]);
  return (
    <div
      className="dm-controls"
      ref={(n) => {
        if (n) L.DomEvent.disableClickPropagation(n);
      }}
    >
      <button aria-label="Recenter" onClick={() => m.setView(lat, 18)}>
        <LocateFixed />
      </button>
      <button aria-label="Fit route" onClick={fit}>
        <Maximize2 />
      </button>
    </div>
  );
}
function pin(text: string, color: string, wide = false) {
  const w = wide ? 58 : 32;
  return L.divIcon({
    className: "dm-pin",
    iconSize: [w, 32],
    iconAnchor: [w / 2, 32],
    html: '<span style="background:' + color + '">' + text + "</span>",
  });
}
function DriverMap({ s, r, focus }: { s: Snapshot; r?: Trip; focus?: number }) {
  const [tiles, toggle] = useState(true);
  const p = s.coords;
  const bay = r?.route.at(-1);
  const current = s.deliveries.find((d) => d.id === s.current);
  const foot = r?.parts.find(
    (x) =>
      (x.kind === "Returning" && !s.current) ||
      (x.kind === "Walking" && x.path.at(-1) === current?.node),
  );
  return (
    <div className="dm">
      <MapContainer
        center={p[s.position]}
        zoom={17}
        zoomControl={false}
        preferCanvas
        style={{ height: "100%", width: "100%" }}
      >
        {tiles ? (
          <TileLayer
            url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            attribution="© OpenStreetMap contributors"
            eventHandlers={{ tileerror: () => toggle(false) }}
          />
        ) : (
          <Pane name="grid" style={{ zIndex: 300 }}>
            {Array.from({ length: 15 }, (_, i) => (
              <Polyline
                key={i}
                positions={[p[i * 21], p[i * 21 + 20]]}
                pathOptions={{ color: "white", weight: 8, interactive: false }}
              />
            ))}
            {Array.from({ length: 21 }, (_, i) => (
              <Polyline
                key={i}
                positions={[p[i], p[i + 294]]}
                pathOptions={{ color: "white", weight: 8, interactive: false }}
              />
            ))}
          </Pane>
        )}
        <ZoomControl position="bottomleft" />
        {r && (
          <>
            {!s.parked && (
              <Polyline
                positions={r.route.map((i) => p[i])}
                pathOptions={{ color: "#2563eb", weight: 6 }}
              />
            )}
            <Polyline
              positions={r.foot.map((i) => p[i])}
              pathOptions={{
                color: "#7c3aed",
                weight: 4,
                dashArray: "6 8",
                opacity: s.parked ? 0.55 : 1,
              }}
            />
            {s.parked && foot && (
              <Polyline
                positions={foot.path.map((i) => p[i])}
                pathOptions={{ color: "#6d28d9", weight: 6, dashArray: "8 6" }}
              />
            )}
            {r.ids.map((id, i) => {
              const d = s.deliveries.find((x) => x.id === id)!;
              return (
                <Marker
                  key={id}
                  position={p[d.node]}
                  icon={pin(
                    d.status === "Completed" ? "✓" : String(i + 1),
                    d.status === "Completed"
                      ? "#087359"
                      : d.status === "Failed"
                        ? "#b91c1c"
                        : id === s.current
                          ? "#6d28d9"
                          : "#465773",
                  )}
                >
                  <Popup>
                    {id} · {d.count} pkg · {d.status}
                  </Popup>
                </Marker>
              );
            })}
            {bay !== undefined && (
              <Marker
                zIndexOffset={500}
                position={p[bay]}
                icon={pin(r.bay, "#075f80", true)}
              >
                <Popup>
                  {r.bay} · {s.parked ? "Confirmed" : "Reserved"}
                  <br />
                  {time(s, r.start)} – {time(s, r.end)}
                  <br />
                  {r.ids.length} deliveries · {r.walk_m} m walk
                </Popup>
              </Marker>
            )}
          </>
        )}
        {s.excluded.map((x) => (
          <Marker
            key={x.id}
            position={p[x.node]}
            icon={pin(x.id, "#b91c1c", true)}
          >
            <Popup>{x.id} unavailable</Popup>
          </Marker>
        ))}
        <Marker
          position={p[s.position]}
          icon={L.divIcon({
            className: "dm-van",
            html: s.vehicle,
            iconAnchor: [24, -2],
            iconSize: [48, 24],
          })}
        >
          <Popup>Vehicle {s.vehicle} · simulated</Popup>
        </Marker>
        {s.walking !== null && (
          <Marker
            position={p[s.walking]}
            icon={L.divIcon({
              className: "dm-person",
              html: "You",
              iconAnchor: [-15, 0],
              iconSize: [40, 24],
            })}
          />
        )}
        <Controls s={s} r={r} focus={focus} />
      </MapContainer>
      <button className="dm-mode" onClick={() => toggle(!tiles)}>
        <Layers size={15} />
        Simulation mode · {tiles ? "OSM" : "Grid"}
      </button>
    </div>
  );
}
export default memo(DriverMap);
