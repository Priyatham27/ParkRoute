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
  invitation?: string | null;
  assignment: null | {
    vehicle: string;
    kg: number;
    packages: number;
    meters: number;
    payload: number;
    stops: Stop[];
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
