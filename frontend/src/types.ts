export type Row = {
  vehicle: string;
  carrier: string;
  bay: string;
  ids: string[];
  route: number[];
  foot: number[];
  lane: number;
  start: number;
  end: number;
  arrival: number;
  drive: number;
  parking: number;
  wait: number;
  walking: number;
  walk_m: number;
  service: number;
  weight: number;
  risk: number;
  alternative: string | null;
  difference: number | null;
  reason: string;
  done: Record<string, number>;
};
export type Run = {
  method: number;
  rows: Row[];
  metrics: Record<string, number>;
  positions: Record<
    string,
    { node: number; driver: number | null; status: string }
  >;
  missing: string[];
  ms: number;
};
export type Config = Record<string, number | boolean>;
export type DriverEvent = {
  id: string;
  kind: string;
  vehicle: string;
  message: string;
  delivery: string | null;
  bay: string | null;
  note: string;
  time: number;
  resolved: boolean;
  read?: boolean;
};
export type State = {
  manual: boolean;
  state_version: number;
  dispatch: string;
  operations: {
    events: DriverEvent[];
    drivers: Record<
      string,
      {
        vehicle: string;
        phase: string;
        current: string | null;
        bay: string | null;
        parked: string | null;
        route_version: number;
        connected: boolean;
        last_contact: number;
        updated: number;
        results: Record<string, string>;
      }
    >;
  };
  id: string;
  names: string[];
  config: Config;
  now: number;
  playing: boolean;
  speed: number;
  coords: [number, number][];
  vehicles: { id: string; node: number; carrier: string }[];
  deliveries: {
    id: string;
    node: number;
    vehicle: string;
    service: number;
    weight: number;
    deadline: number;
  }[];
  bays: {
    id: string;
    node: number;
    capacity: number;
    search: number;
    closed: boolean;
    probability: number;
  }[];
  runs: Run[];
  before: Run[];
  carriers: Record<string, string>;
  log: { time: number; message: string; finish: number[]; wait: number[] }[];
};
export const colors: Record<string, string> = {
  A: "#409aff",
  B: "#ffad57",
  C: "#ef73ac",
  D: "#d5e56a",
};
export const methods = [
  "Driving only",
  "Independent",
  "Fixed slots",
  "Adaptive",
];
export const minutes = (s: number) => +(s / 60).toFixed(1) + " min";
export const api = process.env.NEXT_PUBLIC_API_URL || "/api/";
export const isFieldPreview = () =>
  typeof window !== "undefined" &&
  window.location.origin === "http://127.0.0.1:3378" &&
  api === "/api/";
export class SignInRequired extends Error {}

export async function call(path: string, body?: unknown, method = "POST", presenterKey?: string) {
  const res = await fetch(api + path, {
    method: body === undefined ? "GET" : method,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(isFieldPreview() ? { "X-ParkRoute-Preview": "dispatch" } : {}),
      Authorization: "Bearer " + (presenterKey ?? sessionStorage.getItem("dispatcher") ?? ""),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401 && path === "admin/version")
    throw new SignInRequired("Dispatcher sign-in required");
  const data = await res.json();
  if (!res.ok) {
    if (Array.isArray(data.detail)) {
      const issue = data.detail[0];
      if (typeof issue?.msg === "string") {
        const path = Array.isArray(issue.loc)
          ? issue.loc.filter((part: unknown) => part !== "body")
          : [];
        const label =
          path[0] === "stops" && typeof path[1] === "number"
            ? "Stop " + (path[1] + 1) + " " + path.slice(2).join(" ")
            : path.join(" ");
        throw new ValidationError(
          path,
          (label ? label + " - " : "") +
            issue.msg.replace(/^Value error, /, ""),
        );
      }
    }
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Request failed (" + res.status + ")",
    );
  }
  return data;
}

export class ValidationError extends Error {
  constructor(
    public path: (string | number)[],
    message: string,
  ) {
    super(message);
  }
}
