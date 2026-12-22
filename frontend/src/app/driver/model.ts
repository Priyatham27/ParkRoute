import { DriverEvent, Row, api } from "../../types";
export type Delivery = {
  id: string;
  weight: number;
  count: number;
  node: number;
  deadline: number;
  priority: number;
  status: string;
  assisted: boolean;
};
type Part = { kind: string; path: number[]; seconds: number; id?: string };
export type Trip = Pick<
  Row,
  | "bay"
  | "ids"
  | "route"
  | "foot"
  | "weight"
  | "arrival"
  | "start"
  | "end"
  | "walking"
  | "walk_m"
  | "drive"
> & { drive_m: number; parts: Part[] };
export type Snapshot = {
  driver: string;
  vehicle: string;
  carrier: string;
  phase: string;
  current: string | null;
  previous: string | null;
  parked: string | null;
  revision: number;
  route_version: number;
  state_version: number;
  hour: number;
  kg: number;
  packages: number;
  started: number | null;
  ended: number | null;
  walking: number | null;
  position: number;
  excluded: { id: string; node: number }[];
  deliveries: Delivery[];
  coords: [number, number][];
  rows: Trip[];
  stop: number | null;
  events: DriverEvent[];
  history: {
    start: number;
    end: number;
    results: Record<string, string>;
    bays: string[];
    issues: DriverEvent[];
  }[];
};
export const time = (s: Snapshot, t: number) =>
  new Date((s.hour * 3600 + t) * 1000).toISOString().slice(11, 19);
export const duration = (t: number) =>
  t < 60 ? t + " sec" : Math.round(t / 6) / 10 + " min";
export const at = (n: number) => new Date(n * 1000).toLocaleString();
export class Expired extends Error {}
export async function request<T>(url: string, body?: object): Promise<T> {
  const res = await fetch(api + "driver/" + url, {
    method: body ? "POST" : "GET",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + (sessionStorage.getItem("driver") || ""),
    },
    cache: "no-store",
    signal: AbortSignal.timeout(12000),
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) throw new Expired();
  if (!res.ok)
    throw Error(
      res.status === 409
        ? (await res.json()).detail
        : "Could not send. Check your connection.",
    );
  return res.json();
}
export const actions: Record<string, [string, string]> = {
  OFF_SHIFT: ["start", "Start Shift"],
  SHIFT_STARTED: ["route", "Start Route"],
  ROUTE_ASSIGNED: ["navigate", "Start Navigation"],
  DRIVING: ["arrive", "I’m safely stopped at the bay"],
  ARRIVED: ["park", "Confirm Parking"],
  PARKED: ["packages", "View Packages"],
  PACKAGES_READY: ["walk", "Start Walking"],
  WALKING: ["customer", "I’m at the customer"],
  AT_CUSTOMER: ["confirm", "Confirm Delivery"],
  NEXT: ["next", "Next Delivery"],
  RETURN_REQUIRED: ["return", "Return to Vehicle"],
  RETURNING: ["back", "I’m back at the vehicle"],
  ALL_RESOLVED: ["end", "End Shift"],
  BLOCKED: ["retry", "Retry assignment"],
};
export const parking = [
  "Bay occupied",
  "Road blocked",
  "Unsafe parking location",
  "Vehicle cannot access the location",
  "Unloading difficulty",
  "Other issue",
];
export const failure = [
  "Customer unavailable",
  "Incorrect address",
  "Delivery refused",
  "Package damaged",
  "Unable to access location",
  "Other issue",
];
export const support = [
  "Dispatcher assistance",
  "Assisted handling",
  "Closer unloading",
];
