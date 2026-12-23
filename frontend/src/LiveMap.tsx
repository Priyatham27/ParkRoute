"use client";
import { useEffect, useRef, useState } from "react";
import { MapPin } from "lucide-react";
import { driverPin } from "./driverPin";
import { Live, Point, condition, gps } from "./live";

export const mapsKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY;
let ready: Promise<void> | undefined;
function load() {
  return (ready ??= new Promise<void>((resolve, reject) => {
    if (!mapsKey) return reject(Error("Google Maps key missing"));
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
const coords = (p: Point) => ({ lat: p.latitude, lng: p.longitude });
export function LiveMap({
  s,
  driver = false,
  pick,
}: {
  s: Live;
  driver?: boolean;
  pick?: (p: Point) => void;
}) {
  const container = useRef<HTMLDivElement>(null),
    [map, set] = useState<google.maps.Map>(),
    [error, warn] = useState(""),
    bounds = useRef<google.maps.LatLngBounds | null>(null),
    last = useRef("");
  useEffect(() => {
    let active = true;
    const fail = () => {
      if (active)
        warn(
          mapsKey
            ? "Google Maps unavailable · check connection and authorization"
            : "Google Maps unavailable · browser key required",
        );
    };
    window.addEventListener("mapsFailed", fail);
    load()
      .then(() => {
        if (active && container.current) {
          const m = new google.maps.Map(container.current, {
            mapId: process.env.NEXT_PUBLIC_GOOGLE_MAP_ID || "DEMO_MAP_ID",
            center: { lat: 17.72, lng: 83.3 },
            zoom: 12,
            fullscreenControl: true,
            zoomControl: true,
            streetViewControl: false,
            mapTypeControl: false,
          });
          new google.maps.TrafficLayer().setMap(m);
          set(m);
        }
      })
      .catch(fail);
    return () => {
      active = false;
      window.removeEventListener("mapsFailed", fail);
    };
  }, []);
  useEffect(() => {
    if (!map) return;
    const sub = map.addListener("click", (e: google.maps.MapMouseEvent) => {
      if (e.latLng)
        pick?.({ latitude: e.latLng.lat(), longitude: e.latLng.lng() });
    });
    return () => sub.remove();
  }, [map, pick]);
  useEffect(() => {
    if (!map) return;
    const box = new google.maps.LatLngBounds(),
      info = new google.maps.InfoWindow();
    const markers: google.maps.marker.AdvancedMarkerElement[] = [],
      lines: google.maps.Polyline[] = [];
    function pin(p: Point, label: string, title: string, color: string, location = false) {
      const position = coords(p);
      box.extend(position);
      const el = document.createElement("span");
      el.textContent = label;
      el.style.cssText =
        "display:grid;place-items:center;border-radius:20px;border:3px solid white;padding:6px;font:bold 14px sans-serif;color:white;min-width:32px;box-shadow:0 2px 6px #1235;background:" +
        color;
      const marker = new google.maps.marker.AdvancedMarkerElement({
        position,
        map,
        title,
        content: location ? driverPin(color) : el,
        zIndex: location ? 1000 : undefined,
      });
      marker.addListener("click", () => {
        const node = document.createElement("div");
        node.textContent = title;
        node.style.color = "#122235";
        info.setContent(node);
        info.open({ map, anchor: marker });
      });
      markers.push(marker);
    }
    for (const b of s.bays)
      if (!driver || b.reserved)
        pin(
          b,
          "P",
          b.name + " · " + condition(b),
          b.reserved ? "#087F5B" : "#52657B",
        );
    s.assignment?.stops.forEach((d, i) => {
      if (!driver || s.current === d.id)
        pin(
          d,
          String(i + 1),
          d.id + " · " + (s.results[d.id] || "Pending"),
          "#9c4410",
        );
    });
    if (s.location) pin(s.location, "", gps(s.location), s.color || "#1264D8", true);
    function line(poly: string, color: string) {
      if (!poly) return;
      const path = google.maps.geometry.encoding.decodePath(poly);
      for (const p of path) box.extend(p);
      lines.push(
        new google.maps.Polyline({
          map,
          path,
          strokeColor: color,
          strokeWeight: 5,
        }),
      );
    }
    if (s.plan) {
      if (!s.parked) line(s.plan.road.polyline, "#1264D8");
      if (!driver || s.parked) line(s.plan.foot.polyline, "#831bbd");
    }
    bounds.current = box;
    const key = [
      s.route_version,
      !!s.location,
      !!s.parked,
      s.bays.length,
      s.current,
    ].join("/");
    if (!box.isEmpty() && key !== last.current) {
      map.fitBounds(box, 56);
      last.current = key;
    }
    return () => {
      info.close();
      for (const marker of markers) marker.map = null;
      for (const l of lines) l.setMap(null);
    };
  }, [map, s, driver]);
  return (
    <div className="geoMap">
      <div ref={container} style={{ position: "absolute", inset: 0 }} />
      {error ? (
        <div className="geoMessage">{error}</div>
      ) : (
        map && (
          <div className="geoTools">
            <button
              onClick={() => {
                if (bounds.current && !bounds.current.isEmpty())
                  map.fitBounds(bounds.current, 48);
              }}
            >
              Fit
            </button>
            {s.location && (
              <button
                onClick={() => {
                  if (s.location) {
                    map.panTo(coords(s.location));
                    map.setZoom(17);
                  }
                }}
              >
                Locate
              </button>
            )}
          </div>
        )
      )}
      <small className="geoKey">
        <MapPin size={15} fill={s.color || "#1264D8"} color="white" style={{ flexShrink: 0 }} aria-hidden="true" /> Driver · P Parking · 1 Stop · Blue drive · Purple walk
      </small>
    </div>
  );
}
