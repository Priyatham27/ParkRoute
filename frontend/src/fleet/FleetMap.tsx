"use client";
import { useEffect, useRef, useState } from "react";
import { Maximize2, Minimize2, LocateFixed } from "lucide-react";
import { mapsKey } from "../LiveMap";
import { FleetPoint, FleetSnapshot, formatINR, formatISTTime } from "./types";

let googleScriptPromise: Promise<void> | undefined;
function ensureGoogleMaps(): Promise<void> {
  return (googleScriptPromise ??= new Promise<void>((resolve, reject) => {
    if (typeof window === "undefined") return reject(Error("Browser required"));
    if (window.google?.maps?.marker) return resolve();
    if (!mapsKey) return reject(Error("Google Maps key missing"));
    const existing = document.querySelector('script[src*="maps.googleapis.com/maps/api/js"]');
    if (existing) {
      const check = setInterval(() => {
        if (window.google?.maps?.marker) {
          clearInterval(check);
          resolve();
        }
      }, 100);
      setTimeout(() => {
        clearInterval(check);
        reject(Error("Maps timeout"));
      }, 20000);
      return;
    }
    const script = document.createElement("script");
    const timeout = setTimeout(() => reject(Error("Maps timeout")), 20000);
    Object.assign(window, {
      parkRouteReady: () => {
        clearTimeout(timeout);
        resolve();
      },
      gm_authFailure: () => {
        clearTimeout(timeout);
        reject(Error("Authorization failed"));
        window.dispatchEvent(new Event("mapsFailed"));
      },
    });
    script.onerror = () => reject(Error("Maps offline"));
    script.src =
      "https://maps.googleapis.com/maps/api/js?" +
      new URLSearchParams({
        key: mapsKey,
        loading: "async",
        callback: "parkRouteReady",
        libraries: "marker,geometry",
        v: "weekly",
      });
    document.head.appendChild(script);
  }));
}

export function FleetMap({
  snapshot,
  selectedDriver,
  onSelectDriver,
  pickMode,
  onPickPoint,
}: {
  snapshot: FleetSnapshot;
  selectedDriver: string;
  onSelectDriver: (id: string) => void;
  pickMode?: string | null;
  onPickPoint?: (pt: FleetPoint) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<google.maps.Map | null>(null);
  const [mapError, setMapError] = useState("");
  const [showRoutes, setShowRoutes] = useState(true);
  const [showWalks, setShowWalks] = useState(true);
  const [showParking, setShowParking] = useState(true);
  const [followDriver, setFollowDriver] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);

  const boundsRef = useRef<google.maps.LatLngBounds | null>(null);
  const fittedKeyRef = useRef("");
  const markersRef = useRef<google.maps.marker.AdvancedMarkerElement[]>([]);
  const linesRef = useRef<google.maps.Polyline[]>([]);
  const infoRef = useRef<google.maps.InfoWindow | null>(null);

  useEffect(() => {
    let active = true;
    const onFail = () => {
      if (active) {
        setMapError(
          mapsKey
            ? "Google Maps unavailable · check browser key restrictions or network."
            : "Google Maps preview unavailable · configure NEXT_PUBLIC_GOOGLE_MAPS_API_KEY.",
        );
      }
    };
    window.addEventListener("mapsFailed", onFail);
    ensureGoogleMaps()
      .then(() => {
        if (!active || !containerRef.current) return;
        const m = new google.maps.Map(containerRef.current, {
          mapId: process.env.NEXT_PUBLIC_GOOGLE_MAP_ID || "DEMO_MAP_ID",
          center: {
            lat: snapshot.dispatch.depot_lat || 17.7812,
            lng: snapshot.dispatch.depot_lng || 83.3854,
          },
          zoom: 15,
          fullscreenControl: false,
          zoomControl: true,
          streetViewControl: false,
          mapTypeControl: false,
        });
        new google.maps.TrafficLayer().setMap(m);
        infoRef.current = new google.maps.InfoWindow();
        setMap(m);
      })
      .catch(onFail);
    return () => {
      active = false;
      window.removeEventListener("mapsFailed", onFail);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!map) return;
    const listener = map.addListener("click", (e: google.maps.MapMouseEvent) => {
      if (e.latLng && onPickPoint) {
        onPickPoint({
          latitude: Number(e.latLng.lat().toFixed(6)),
          longitude: Number(e.latLng.lng().toFixed(6)),
        });
      }
    });
    return () => listener.remove();
  }, [map, onPickPoint]);

  useEffect(() => {
    if (!map || !window.google?.maps?.marker) return;
    for (const m of markersRef.current) m.map = null;
    for (const l of linesRef.current) l.setMap(null);
    markersRef.current = [];
    linesRef.current = [];

    const box = new google.maps.LatLngBounds();
    const info = infoRef.current;

    const addMarker = (
      pt: FleetPoint,
      badge: string,
      title: string,
      bg: string,
      shape: "pill" | "circle" | "square" = "pill",
      extraBorder = "#ffffff",
      onClick?: () => void,
    ) => {
      const pos = { lat: pt.latitude, lng: pt.longitude };
      box.extend(pos);
      const el = document.createElement("div");
      el.textContent = badge;
      const radius = shape === "circle" ? "999px" : shape === "square" ? "6px" : "14px";
      el.style.cssText = `display:inline-flex;align-items:center;justify-content:center;padding:4px 8px;min-width:28px;height:28px;border-radius:${radius};border:2px solid ${extraBorder};background:${bg};color:#fff;font:700 12px/1 Inter,sans-serif;box-shadow:0 2px 6px rgba(15,23,42,.35);cursor:pointer;`;
      const marker = new google.maps.marker.AdvancedMarkerElement({
        position: pos,
        map,
        title,
        content: el,
      });
      marker.addListener("click", () => {
        if (onClick) onClick();
        if (info) {
          const boxEl = document.createElement("div");
          boxEl.textContent = title;
          boxEl.style.cssText = "color:#0f172a;font:600 13px/1.4 Inter,sans-serif;max-width:260px;";
          info.setContent(boxEl);
          info.open({ map, anchor: marker });
        }
      });
      markersRef.current.push(marker);
    };

    // Depot marker
    addMarker(
      { latitude: snapshot.dispatch.depot_lat, longitude: snapshot.dispatch.depot_lng },
      "DEPOT",
      `Depot: ${snapshot.dispatch.depot_name}`,
      "#0F172A",
      "square",
      "#14B8A6",
    );

    // Parking bays
    if (showParking) {
      for (const b of snapshot.bays) {
        const activeRes = snapshot.reservations.filter(
          (r) => r.bay_id === b.id && ["Reserved", "Approaching", "Occupied"].includes(r.status),
        );
        const bg =
          b.condition === "CLOSED"
            ? "#DC2626"
            : b.condition === "OCCUPIED_REPORTED" || b.occupied_count >= b.capacity
              ? "#D97706"
              : b.condition === "AVAILABLE_REPORTED"
                ? "#0D9488"
                : "#64748B";
        addMarker(
          b,
          `${b.id}${activeRes.length ? ` (${activeRes.length}/${b.capacity})` : ""}`,
          `${b.id} · ${b.name} · ${b.condition} · Cap ${b.capacity}${b.is_fictional_demo ? " (Fictional Demo)" : ""}`,
          bg,
          "square",
        );
      }
    }

    const driverColorMap = Object.fromEntries(snapshot.drivers.map((d) => [d.id, d.color]));

    // Delivery stops
    for (const o of snapshot.deliveries) {
      if (selectedDriver && o.assigned_driver_id !== selectedDriver) continue;
      const drvColor = o.assigned_driver_id ? driverColorMap[o.assigned_driver_id] || "#475569" : "#64748B";
      const bg =
        o.status === "COMPLETED"
          ? "#16A34A"
          : o.status === "FAILED"
            ? "#DC2626"
            : o.status === "HANDOFF_PENDING"
              ? "#EA580C"
              : drvColor;
      const badge = o.status === "COMPLETED" ? `✓${o.delivery_id}` : o.delivery_id;
      addMarker(
        o,
        badge,
        `${o.delivery_id} (${o.label}) · ${o.status} · ${o.package_count} pkg, ${o.weight_kg} kg${o.assigned_driver_id ? ` · ${o.assigned_driver_id}` : ""}${o.estimated_arrival ? ` · ETA ${formatISTTime(o.estimated_arrival)}` : ""}`,
        bg,
        "circle",
      );
    }

    // Drivers & their live GPS/manual positions
    for (const d of snapshot.drivers) {
      if (selectedDriver && d.id !== selectedDriver) continue;
      if (d.location) {
        const stale = d.gps_status === "STALE";
        const manual = d.location.source === "MANUAL";
        const title = `${d.id} (${d.name}) · ${d.vehicle_id} · ${d.phase.replaceAll("_", " ")} · ${d.location.source}${d.location.accuracy ? ` ±${Math.ceil(d.location.accuracy)}m` : ""} · Earned ${formatINR(d.earned_paise)}`;
        addMarker(
          d.location,
          `${d.id}${manual ? "·M" : stale ? "·!" : ""}`,
          title,
          d.color,
          "pill",
          stale ? "#F59E0B" : "#FFFFFF",
          () => onSelectDriver(d.id),
        );
      }
    }

    // Vehicle-specific routes and walking circuits
    for (const v of snapshot.visits) {
      if (selectedDriver && v.driver_id !== selectedDriver) continue;
      const color = driverColorMap[v.driver_id] || "#2563EB";
      if (showRoutes && v.road_polyline && window.google?.maps?.geometry?.encoding) {
        const path = google.maps.geometry.encoding.decodePath(v.road_polyline);
        for (const p of path) box.extend(p);
        linesRef.current.push(
          new google.maps.Polyline({
            map,
            path,
            strokeColor: color,
            strokeOpacity: v.status === "COMPLETED" ? 0.35 : 0.9,
            strokeWeight: 5,
          }),
        );
      }
      if (showWalks && v.foot_polyline && window.google?.maps?.geometry?.encoding) {
        const path = google.maps.geometry.encoding.decodePath(v.foot_polyline);
        for (const p of path) box.extend(p);
        linesRef.current.push(
          new google.maps.Polyline({
            map,
            path,
            strokeColor: color,
            strokeOpacity: 0,
            icons: [
              {
                icon: { path: "M 0,-1 0,1", strokeOpacity: 0.9, scale: 3, strokeColor: color },
                offset: "0",
                repeat: "12px",
              },
            ],
          }),
        );
      }
    }

    boundsRef.current = box;

    if (followDriver && selectedDriver) {
      const target = snapshot.drivers.find((d) => d.id === selectedDriver)?.location;
      if (target) {
        map.panTo({ lat: target.latitude, lng: target.longitude });
      }
    } else {
      const fitKey = [
        snapshot.dispatch.id,
        snapshot.deliveries.length,
        snapshot.bays.length,
        snapshot.visits.length,
        selectedDriver,
      ].join(":");
      if (!box.isEmpty() && fitKey !== fittedKeyRef.current) {
        map.fitBounds(box, 52);
        fittedKeyRef.current = fitKey;
      }
    }
  }, [map, snapshot, selectedDriver, showRoutes, showWalks, showParking, followDriver, onSelectDriver]);

  return (
    <div className={`fleet-map-wrap ${fullscreen ? "fleet-map-fullscreen" : ""}`}>
      <div className="fleet-map-toolbar">
        <div className="fleet-map-filters">
          <select
            aria-label="Filter map by driver"
            value={selectedDriver}
            onChange={(e) => onSelectDriver(e.target.value)}
          >
            <option value="">All drivers ({snapshot.drivers.length})</option>
            {snapshot.drivers.map((d) => (
              <option key={d.id} value={d.id}>
                {d.id} · {d.name} ({d.vehicle_id})
              </option>
            ))}
          </select>
          <label className="fleet-check">
            <input
              type="checkbox"
              checked={showRoutes}
              onChange={(e) => setShowRoutes(e.target.checked)}
            />
            Routes
          </label>
          <label className="fleet-check">
            <input
              type="checkbox"
              checked={showWalks}
              onChange={(e) => setShowWalks(e.target.checked)}
            />
            Walk loops
          </label>
          <label className="fleet-check">
            <input
              type="checkbox"
              checked={showParking}
              onChange={(e) => setShowParking(e.target.checked)}
            />
            Parking
          </label>
          {selectedDriver && (
            <label className="fleet-check">
              <input
                type="checkbox"
                checked={followDriver}
                onChange={(e) => setFollowDriver(e.target.checked)}
              />
              Follow
            </label>
          )}
        </div>
        <div className="fleet-map-actions">
          {pickMode && <span className="fleet-pill warn">Click map to set {pickMode}</span>}
          <button
            type="button"
            title="Fit entire fleet"
            onClick={() => {
              if (map && boundsRef.current && !boundsRef.current.isEmpty()) {
                map.fitBounds(boundsRef.current, 52);
              }
            }}
          >
            <LocateFixed size={15} /> Fit fleet
          </button>
          <button
            type="button"
            title={fullscreen ? "Exit fullscreen" : "Fullscreen map"}
            onClick={() => setFullscreen((v) => !v)}
          >
            {fullscreen ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
        </div>
      </div>

      <div className="fleet-map-canvas">
        <div ref={containerRef} style={{ position: "absolute", inset: 0 }} />
        {mapError && (
          <div className="fleet-map-fallback">
            <div>
              <strong>{mapError}</strong>
              <p>
                Depot: {snapshot.dispatch.depot_name} ({snapshot.dispatch.depot_lat.toFixed(4)},{" "}
                {snapshot.dispatch.depot_lng.toFixed(4)}) · {snapshot.drivers.length} drivers ·{" "}
                {snapshot.deliveries.length} deliveries · {snapshot.bays.length} bays
              </p>
            </div>
          </div>
        )}
      </div>

      <div className="fleet-map-legend">
        <span>■ Depot</span>
        <span>■ Bay (Teal=Open, Amber=Occupied, Red=Closed)</span>
        <span>● Stop (✓=Completed)</span>
        {snapshot.drivers.map((d) => (
          <span key={d.id} style={{ color: d.color, fontWeight: 700 }}>
            ● {d.id} ({d.vehicle_id})
          </span>
        ))}
        <span>— Solid: Drive · ┄ Dashed: Walk circuit</span>
      </div>
    </div>
  );
}
