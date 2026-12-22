import { useState, useEffect, useCallback } from "react";
import { api, call } from "./types";
export type Point = { latitude: number; longitude: number };
export type Fix = Point & {
  timestamp: number;
  accuracy: number | null;
  source: string;
};
export type Stop = Point & {
  id: string;
  count: number;
  weight: number;
  instructions: string;
  service: number;
};
export type Bay = Point & {
  id: string;
  name: string;
  access: string;
  condition: string;
  reserved: boolean;
  observed: number;
  reporter: string;
  ttl: number;
  status: string;
  permitted: boolean;
  vehicle: string;
  opens: number;
  closes: number;
  max_minutes: number;
  search: number;
  failure: number;
  capacity: number;
  busy_lanes: number;
  busy_until: number;
};
type Line = {
  meters: number;
  seconds: number;
  static: number;
  polyline: string;
  legs: { meters: number; seconds: number }[];
};
export type Live = {
  fleet_mode?: boolean;
  driver_id?: string;
  driver_name?: string;
  vehicle_id?: string;
  vehicle_type?: string;
  color?: string;
  reservation_status?: string | null;
  invitation?: string | null;
  assignment: null | {
    vehicle: string;
    kg: number;
    packages: number;
    meters: number;
    payload: number;
    stops: Stop[];
  };
  visits?: {
    id: string;
    bay_id: string;
    bay_name: string;
    visit_order: number;
    lane_index: number;
    stop_ids: string[];
    arrival_time: number;
    start_time: number;
    end_time: number;
    walk_meters: number;
    drive_meters: number;
    status: string;
  }[];
  all_deliveries?: {
    delivery_id: string;
    label: string;
    latitude: number;
    longitude: number;
    package_count: number;
    weight_kg: number;
    service_seconds: number;
    instructions: string;
    priority: number;
    status: string;
    assigned_bay_id: string | null;
    visit_id: string | null;
    estimated_arrival: number | null;
    completed_at: number | null;
  }[];
  earnings?: {
    label: string;
    rate_paise: number;
    earned_paise: number;
    remaining_paise: number;
    max_achievable_paise: number;
    original_projected_paise: number;
    completed_stops: number;
    failed_stops: number;
    pending_stops: number;
    transactions: {
      id: string;
      delivery_id: string;
      amount_paise: number;
      rate_paise: number;
      ist_date: string;
      created_at: number;
    }[];
  };
  bays: Bay[];
  phase: string;
  state_version: number;
  revision: number;
  route_version: number;
  previous: string | null;
  current: string | null;
  parked: string | null;
  reservation: string | null;
  location: Fix | null;
  error: string;
  started: number | null;
  ended: number | null;
  configured: boolean;
  updated: number;
  results: Record<string, string>;
  events: {
    id: string;
    bay?: string;
    kind: string;
    time: number;
    message: string;
    note: string;
    resolved: boolean;
  }[];
  plan: null | {
    bay: string;
    name: string;
    reason: string;
    road: Line;
    foot: Line;
    arrival: number;
    start: number;
    end: number;
    drive: number;
    search: number;
    wait: number;
    walking: number;
    service: number;
    failure: number;
    total: number;
    source: string;
    evaluated: number;
    count: number;
    alternative: null | { name: string; total: number };
  };
};
export const now = () => Date.now() / 1000;
export const condition = (b: Bay) =>
  b.status.endsWith("_REPORTED") && now() > b.observed + 60 * b.ttl
    ? "STALE"
    : b.condition;
export const gps = (p: Fix | null) =>
  p
    ? (now() - p.timestamp > 90 ? "Stale · " : "") +
      p.source +
      (p.accuracy ? " ±" + Math.ceil(p.accuracy) + " m" : "") +
      " · " +
      new Date(p.timestamp * 1000).toLocaleTimeString()
    : "Location off";
export class Unauthorized extends Error {}
export async function phone(
  path: string,
  body?: object,
  method = body ? "POST" : "GET",
) {
  const res = await fetch(api + "driver/" + path, {
    method,
    cache: "no-store",
    signal: AbortSignal.timeout(45000),
    headers: {
      "Content-Type": "application/json",
      "X-ParkRoute-Session": "cookie",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401 && path !== "live/pair")
    throw new Unauthorized("Session expired. Ask dispatch for a fresh code.");
  const data = await res.json();
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check position, accuracy or form values.",
    );
  return data;
}
export function useLive(driver = false) {
  const [s, set] = useState<Live | null>(null),
    [offline, warn] = useState(""),
    [tick, refresh] = useState(0);
  const accept = useCallback(
    (data: Live) =>
      set((old) =>
        !old || old.state_version < data.state_version ? data : old,
      ),
    [],
  );
  const version = s?.state_version ?? -1;
  useEffect(() => {
    if (driver && s?.ended) return;
    let done = false,
      timer: ReturnType<typeof setTimeout>;
    async function update() {
      try {
        const data = driver
          ? await phone("live/me?since=" + version)
          : await call("admin/live?since=" + version);
        if (done) return;
        if (data.assignment !== undefined) accept(data);
        warn("");
        refresh((x) => x + 1);
      } catch (e) {
        if (done) return;
        if (e instanceof Unauthorized) {
          localStorage.removeItem("parkroute.connected");
          sessionStorage.setItem("parkroute.expired", "1");
          location.reload();
          return;
        }
        warn("Disconnected · last known information. Retrying…");
      }
      if (!done) timer = setTimeout(update, 1200);
    }
    timer = setTimeout(update, version < 0 ? 0 : 1200);
    return () => {
      done = true;
      clearTimeout(timer);
    };
  }, [version, driver, accept, s?.ended]);
  return { s, accept, offline, tick };
}
