"use client";
import { FormEvent, useRef, useState } from "react";
import {
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  Download,
  MapPin,

  QrCode,
  RefreshCw,
  ShieldAlert,
  Trash2,
  Upload,
} from "lucide-react";
import { ParcelHandoff, useExpired } from "./ParcelHandoff";
import { api, call } from "../types";
import {
  FleetDelivery,
  FleetDriver,
  FleetPoint,
  FleetSnapshot,
  OptimizationPreviewResponse,
  OptimizationResult,
  formatDuration,
  formatINR,
  formatISTTime,
} from "./types";

const DRIVER_COLORS = ["#2563EB", "#059669", "#EA580C", "#7C3AED", "#DB2777"];

// ---------------------------------------------------------------------------
// Drivers & Vehicles Panel
// ---------------------------------------------------------------------------
export function DriversPanel({
  snapshot,
  onRefresh,
  onPairDriver,
  busy,
  setBusy,
  notify,
}: {
  snapshot: FleetSnapshot;
  onRefresh: (s: FleetSnapshot) => void;
  onPairDriver: (driverId: string) => void;
  busy: boolean;
  setBusy: (b: boolean) => void;
  notify: (msg: string, isError?: boolean) => void;
}) {
  const formRef = useRef<HTMLFormElement>(null);
  const [editing, setEditing] = useState<FleetDriver | null>(null);
  const [fieldErr, setFieldErr] = useState<{ field: string; message: string } | null>(null);

  function focusErr(field: string, message: string) {
    setFieldErr({ field, message });
    const el = formRef.current?.elements.namedItem(field);
    if (el instanceof HTMLInputElement || el instanceof HTMLSelectElement) {
      el.focus();
    }
  }

  async function submitDriver(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const id = String(f.get("id") || "").trim();
    const name = String(f.get("name") || "").trim();
    const vehicle_id = String(f.get("vehicle_id") || "").trim();
    const vehicle_type = String(f.get("vehicle_type") || "").trim();
    const payload_kg = Number(f.get("payload_kg"));
    const carry_kg = Number(f.get("carry_kg"));
    const max_packages = Number(f.get("max_packages"));
    const max_walk_m = Number(f.get("max_walk_m"));
    const color = String(f.get("color") || DRIVER_COLORS[0]);

    if (!/^[A-Za-z0-9_-]{1,32}$/.test(id)) return focusErr("id", "Use 1–32 letters, digits, _ or -.");
    if (!name) return focusErr("name", "Driver display name is required.");
    if (!/^[A-Za-z0-9_-]{1,32}$/.test(vehicle_id)) return focusErr("vehicle_id", "Valid Vehicle ID is required.");
    if (!(payload_kg > 0)) return focusErr("payload_kg", "Vehicle payload (kg) must be > 0.");
    if (!(carry_kg > 0 && carry_kg <= 60)) return focusErr("carry_kg", "Walking carry limit must be 1–60 kg.");
    if (!(max_packages >= 1 && max_packages <= 40)) return focusErr("max_packages", "Max packages per walk must be 1–40.");
    if (!(max_walk_m >= 50 && max_walk_m <= 5000)) return focusErr("max_walk_m", "Max round-trip walk must be 50–5000 m.");

    setFieldErr(null);
    setBusy(true);
    try {
      const next = editing
        ? await call(
            `admin/fleet/drivers/${editing.id}`,
            { name, vehicle_type, payload_kg, carry_kg, max_packages, max_walk_m, color },
            "PATCH",
          )
        : await call("admin/fleet/drivers", {
            id,
            name,
            vehicle_id,
            vehicle_type,
            payload_kg,
            carry_kg,
            max_packages,
            max_walk_m,
            available: true,
            color,
          });
      onRefresh(next);
      setEditing(null);
      notify(editing ? `Updated driver ${id}` : `Registered driver ${id}`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function toggleAvailability(d: FleetDriver) {
    if (d.available && d.assigned_count > 0) {
      if (
        !confirm(
          `Mark ${d.id} (${d.name}) unavailable? Unstarted deliveries will be flagged for physical parcel handoff confirmation while completed earnings (${formatINR(d.earned_paise)}) stay intact.`,
        )
      ) {
        return;
      }
    }
    setBusy(true);
    try {
      const next = await call(
        `admin/fleet/drivers/${d.id}`,
        { available: !d.available },
        "PATCH",
      );
      onRefresh(next);
      notify(`${d.id} marked ${!d.available ? "available" : "unavailable"}`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }


  return (
    <div className="fleet-grid-equal">
      <div className="fleet-card">
        <h2>
          {editing ? `Edit Driver ${editing.id}` : "Register Driver & Vehicle"}
          {editing && (
            <button type="button" className="fleet-btn" onClick={() => setEditing(null)}>
              New Driver
            </button>
          )}
        </h2>
        <form ref={formRef} key={editing?.id || "new"} onSubmit={submitDriver}>
          <div className="fleet-form-grid">
            <div className="fleet-field">
              <label htmlFor="drv-id">Driver ID</label>
              <input
                id="drv-id"
                name="id"
                defaultValue={editing?.id || `DR0${snapshot.drivers.length + 1}`}
                readOnly={!!editing}
                aria-invalid={fieldErr?.field === "id"}
              />
              {fieldErr?.field === "id" && <span className="fleet-error-text">{fieldErr.message}</span>}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-name">Display Name (Fictional)</label>
              <input
                id="drv-name"
                name="name"
                defaultValue={editing?.name || ""}
                placeholder="Driver A"
                aria-invalid={fieldErr?.field === "name"}
              />
              {fieldErr?.field === "name" && <span className="fleet-error-text">{fieldErr.message}</span>}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-veh">Vehicle ID</label>
              <input
                id="drv-veh"
                name="vehicle_id"
                defaultValue={editing?.vehicle_id || ""}
                readOnly={!!editing}
                placeholder="AP31AB1234"
                aria-invalid={fieldErr?.field === "vehicle_id"}
              />
              {fieldErr?.field === "vehicle_id" && (
                <span className="fleet-error-text">{fieldErr.message}</span>
              )}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-vtype">Vehicle Type</label>
              <input
                id="drv-vtype"
                name="vehicle_type"
                defaultValue={editing?.vehicle_type || "Electric Cargo Van"}
              />
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-payload">Vehicle Payload (kg)</label>
              <input
                id="drv-payload"
                name="payload_kg"
                type="number"
                step="any"
                defaultValue={editing?.payload_kg ?? 220}
                aria-invalid={fieldErr?.field === "payload_kg"}
              />
              {fieldErr?.field === "payload_kg" && (
                <span className="fleet-error-text">{fieldErr.message}</span>
              )}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-carry">Max Walking Carry (kg)</label>
              <input
                id="drv-carry"
                name="carry_kg"
                type="number"
                step="any"
                defaultValue={editing?.carry_kg ?? 14}
                aria-invalid={fieldErr?.field === "carry_kg"}
              />
              {fieldErr?.field === "carry_kg" && (
                <span className="fleet-error-text">{fieldErr.message}</span>
              )}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-pkgs">Max Packages / Walk</label>
              <input
                id="drv-pkgs"
                name="max_packages"
                type="number"
                defaultValue={editing?.max_packages ?? 6}
                aria-invalid={fieldErr?.field === "max_packages"}
              />
              {fieldErr?.field === "max_packages" && (
                <span className="fleet-error-text">{fieldErr.message}</span>
              )}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-walk">Max Round-Trip Walk (m)</label>
              <input
                id="drv-walk"
                name="max_walk_m"
                type="number"
                defaultValue={editing?.max_walk_m ?? 850}
                aria-invalid={fieldErr?.field === "max_walk_m"}
              />
              {fieldErr?.field === "max_walk_m" && (
                <span className="fleet-error-text">{fieldErr.message}</span>
              )}
            </div>
            <div className="fleet-field">
              <label htmlFor="drv-color">Fleet Color</label>
              <select
                id="drv-color"
                name="color"
                defaultValue={editing?.color || DRIVER_COLORS[snapshot.drivers.length % DRIVER_COLORS.length]}
              >
                <option value="#2563EB">Blue</option>
                <option value="#059669">Green</option>
                <option value="#EA580C">Orange</option>
                <option value="#7C3AED">Purple</option>
                <option value="#DB2777">Pink</option>
              </select>
            </div>
          </div>
          <div style={{ marginTop: 12, display: "flex", gap: 8 }}>
            <button type="submit" disabled={busy} className="fleet-btn primary">
              {editing ? "Save Driver Changes" : "Add Driver"}
            </button>
            <small style={{ color: "var(--fleet-muted)", alignSelf: "center" }}>
              Max 5 simultaneous drivers · Fictional identities only
            </small>
          </div>
        </form>
      </div>

      <div className="fleet-card">
        <h2>
          Registered Fleet ({snapshot.drivers.length}/5)
          <span className="fleet-pill teal">{snapshot.kpis.connected_drivers} Connected</span>
        </h2>
        {!snapshot.drivers.length && (
          <p style={{ color: "var(--fleet-muted)" }}>No drivers registered yet. Add a driver or Load Demo Fleet.</p>
        )}
        {snapshot.drivers.map((d) => {
          const held = snapshot.deliveries.filter(
            (o) => o.assigned_driver_id === d.id && ["HANDOFF_PENDING", "IN_PROGRESS"].includes(o.status),
          );
          const hasHandoff = d.dropped_out && held.length > 0;
          return (
            <div key={d.id} className="fleet-driver-row">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span
                    style={{
                      width: 12,
                      height: 12,
                      borderRadius: 999,
                      background: d.color,
                      display: "inline-block",
                    }}
                  />
                  <strong>
                    {d.id} · {d.name}
                  </strong>
                  <span className="fleet-pill">{d.vehicle_id}</span>
                  <span className={`fleet-pill ${d.available ? "ok" : "warn"}`}>
                    {d.available ? d.phase.replaceAll("_", " ") : "Unavailable"}
                  </span>
                </div>
                <strong>{formatINR(d.earned_paise)} earned</strong>
              </div>
              <small style={{ color: "var(--fleet-muted)" }}>
                Payload {d.payload_kg} kg · Walk limit {d.carry_kg} kg / {d.max_packages} pkg / {d.max_walk_m} m ·{" "}
                Assigned {d.assigned_count} · Done {d.completed_count} · Failed {d.failed_count} ·{" "}
                {d.connected ? `Paired (${d.gps_status})` : "Unpaired"}
              </small>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                <button type="button" className="fleet-btn" onClick={() => setEditing(d)}>
                  Edit
                </button>
                <button
                  type="button"
                  className="fleet-btn"
                  disabled={busy || hasHandoff}
                  onClick={() => toggleAvailability(d)}
                >
                  {d.available ? "Mark Unavailable" : "Mark Available"}
                </button>
                {snapshot.dispatch.status !== "DRAFT" && d.available && !d.dropped_out && (
                  <button
                    type="button"
                    className="fleet-btn primary"
                    disabled={busy}
                    onClick={() => onPairDriver(d.id)}
                  >
                    <QrCode size={14} /> Pair Phone
                  </button>
                )}
                {d.connected && (
                  <button
                    type="button"
                    className="fleet-btn"
                    disabled={busy}
                    onClick={async () => {
                      if (!confirm(`Revoke active phone session for ${d.id}?`)) return;
                      setBusy(true);
                      try {
                        onRefresh(await call(`admin/fleet/drivers/${d.id}/revoke`, {}));
                        notify(`Session revoked for ${d.id}`);
                      } catch (err) {
                        notify((err as Error).message, true);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Revoke Session
                  </button>
                )}
                <button
                  type="button"
                  className="fleet-btn danger"
                  disabled={busy}
                  onClick={async () => {
                    if (!confirm(`Remove driver ${d.id}?`)) return;
                    setBusy(true);
                    try {
                      onRefresh(await call(`admin/fleet/drivers/${d.id}`, {}, "DELETE"));
                      notify(`Removed ${d.id}`);
                    } catch (err) {
                      notify((err as Error).message, true);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <Trash2 size={14} />
                </button>
              </div>
              {hasHandoff && (
                <ParcelHandoff driver={d} held={held} busy={busy} setBusy={setBusy}
                  onRefresh={onRefresh} notify={notify} />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Centralized Deliveries & CSV Panel
// ---------------------------------------------------------------------------
export function DeliveriesPanel({
  snapshot,
  onRefresh,
  pickedPoint,
  onRequestMapPick,
  busy,
  setBusy,
  notify,
}: {
  snapshot: FleetSnapshot;
  onRefresh: (s: FleetSnapshot) => void;
  pickedPoint: FleetPoint | null;
  onRequestMapPick: () => void;
  busy: boolean;
  setBusy: (b: boolean) => void;
  notify: (msg: string, isError?: boolean) => void;
}) {
  const formRef = useRef<HTMLFormElement>(null);
  const [editing, setEditing] = useState<FleetDelivery | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [fieldErr, setFieldErr] = useState<{ field: string; message: string } | null>(null);

  const [defaultBatch, setDefaultBatch] = useState<6 | 8 | null>(null);
  const missingDemoBays = [
    { id: "P01", latitude: 17.785096, longitude: 83.381066 },
    { id: "P02", latitude: 17.781017, longitude: 83.380590 },
    ...(defaultBatch === 8 ? [{ id: "P03", latitude: 17.777900, longitude: 83.367670 }] : []),
  ].filter(point => !snapshot.bays.some(bay =>
    bay.permitted && bay.condition === "AVAILABLE_REPORTED" &&
    Math.abs(bay.latitude - point.latitude) < 0.000001 &&
    Math.abs(bay.longitude - point.longitude) < 0.000001
  ));
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [csvText, setCsvText] = useState("");
  const [csvPreview, setCsvPreview] = useState<{
    valid: boolean;
    rows: Record<string, unknown>[];
    errors: { row: number; field: string; message: string }[];
    summary?: { row_count: number; total_packages: number; total_weight_kg: number };
  } | null>(null);

  function focusErr(field: string, message: string) {
    setFieldErr({ field, message });
    const el = formRef.current?.elements.namedItem(field);
    if (el instanceof HTMLInputElement) el.focus();
  }

  async function submitDelivery(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const delivery_id = String(f.get("delivery_id") || "").trim();
    const label = String(f.get("label") || "").trim();
    const latitude = Number(f.get("latitude"));
    const longitude = Number(f.get("longitude"));
    const package_count = Number(f.get("package_count"));
    const weight_kg = Number(f.get("weight_kg"));
    const service_seconds = Number(f.get("service_seconds"));
    const priority = Number(f.get("priority"));
    const instructions = String(f.get("instructions") || "").trim();
    const dlMinsRaw = String(f.get("deadline_minutes") || "").trim();

    if (!/^[A-Za-z0-9_-]{1,32}$/.test(delivery_id))
      return focusErr("delivery_id", "Delivery ID must be 1–32 letters, digits, _ or -.");
    if (!(latitude >= -90 && latitude <= 90))
      return focusErr("latitude", "Latitude must be between -90 and 90.");
    if (!(longitude >= -180 && longitude <= 180))
      return focusErr("longitude", "Longitude must be between -180 and 180.");
    if (!(Number.isInteger(package_count) && package_count >= 1 && package_count <= 100))
      return focusErr("package_count", "Package count must be a whole number (1–100).");
    if (!(weight_kg > 0 && weight_kg <= 500))
      return focusErr("weight_kg", "Weight (kg) must be > 0 and <= 500.");
    if (!(Number.isInteger(service_seconds) && service_seconds >= 1 && service_seconds <= 7200))
      return focusErr("service_seconds", "Service duration must be 1–7200 seconds.");
    let deadline_epoch: number | undefined;
    if (dlMinsRaw) {
      const m = Number(dlMinsRaw);
      if (!(m > 0)) return focusErr("deadline_minutes", "Deadline minutes from now must be > 0.");
      deadline_epoch = Math.floor(Date.now() / 1000 + m * 60);
    }

    setFieldErr(null);
    setBusy(true);
    try {
      const next = editing
        ? await call(
            `admin/fleet/deliveries/${editing.delivery_id}`,
            {
              label,
              latitude,
              longitude,
              package_count,
              weight_kg,
              service_seconds,
              priority,
              instructions,
              ...(deadline_epoch ? { deadline_epoch } : {}),
            },
            "PATCH",
          )
        : await call("admin/fleet/deliveries", {
            delivery_id,
            label,
            latitude,
            longitude,
            package_count,
            weight_kg,
            service_seconds,
            priority,
            instructions,
            ...(deadline_epoch ? { deadline_epoch } : {}),
          });
      onRefresh(next);
      setEditing(null);
      notify(editing ? `Updated ${delivery_id}` : `Added delivery ${delivery_id}`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function previewCsv(textVal?: string, demoSize: 6 | 8 = 6) {
    setBusy(true);
    setCsvPreview(null);
    try {
      if (textVal === undefined) {
        const file = await fetch(demoSize === 8 ? "/demo/parkroute-balanced-8.csv" : "/demo/parkroute-default.csv");
        if (!file.ok) throw new Error("Cannot load the default CSV. Retry or upload a downloaded copy.");
        textVal = await file.text();
        setCsvText(textVal);
        setDefaultBatch(demoSize);
        setReplaceExisting(false);
      }
      const res = await call("admin/fleet/deliveries/import", {
        csv_text: textVal,
        confirm: false,
      });
      setCsvPreview(res);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  const needsReplacement = defaultBatch !== null && snapshot.deliveries.length > 0 && !replaceExisting;
  async function confirmCsv() {
    if (!csvPreview?.valid || needsReplacement) return;
    setBusy(true);
    try {
      const res = await call("admin/fleet/deliveries/import", {
        csv_text: csvText,
        confirm: true,
        replace_existing: replaceExisting,
      });
      onRefresh(res.snapshot);
      setCsvPreview(null);
      setCsvText("");
      setDefaultBatch(null);
      setReplaceExisting(false);
      notify(`Imported ${res.imported} delivery stops.`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  const filtered = snapshot.deliveries.filter((d) => {
    if (statusFilter && d.status !== statusFilter) return false;
    if (
      search &&
      !`${d.delivery_id} ${d.label} ${d.assigned_driver_id || ""}`
        .toLowerCase()
        .includes(search.toLowerCase())
    ) {
      return false;
    }
    return true;
  });

  const latDefault = pickedPoint?.latitude ?? editing?.latitude ?? snapshot.dispatch.depot_lat;
  const lngDefault = pickedPoint?.longitude ?? editing?.longitude ?? snapshot.dispatch.depot_lng;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="fleet-grid-equal">
        <div className="fleet-card">
          <h2>
            {editing ? `Edit Stop ${editing.delivery_id}` : "Add Centralized Delivery Order"}
            <div style={{ display: "flex", gap: 6 }}>
              <button type="button" className="fleet-btn" onClick={onRequestMapPick}>
                <MapPin size={14} /> Pick on Map
              </button>
              {editing && (
                <button type="button" className="fleet-btn" onClick={() => setEditing(null)}>
                  Cancel
                </button>
              )}
            </div>
          </h2>
          <form
            ref={formRef}
            key={`${editing?.delivery_id || "new"}-${pickedPoint?.latitude || ""}`}
            onSubmit={submitDelivery}
          >
            <div className="fleet-form-grid">
              <div className="fleet-field">
                <label htmlFor="del-id">Delivery Reference</label>
                <input
                  id="del-id"
                  name="delivery_id"
                  readOnly={!!editing}
                  defaultValue={editing?.delivery_id || `D${String(snapshot.deliveries.length + 1).padStart(2, "0")}`}
                  aria-invalid={fieldErr?.field === "delivery_id"}
                />
                {fieldErr?.field === "delivery_id" && (
                  <span className="fleet-error-text">{fieldErr.message}</span>
                )}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-label">Display Label</label>
                <input id="del-label" name="label" defaultValue={editing?.label || ""} placeholder="Customer / Building" />
              </div>
              <div className="fleet-field">
                <label htmlFor="del-lat">Latitude</label>
                <input
                  id="del-lat"
                  name="latitude"
                  type="number"
                  step="any"
                  defaultValue={latDefault}
                  aria-invalid={fieldErr?.field === "latitude"}
                />
                {fieldErr?.field === "latitude" && <span className="fleet-error-text">{fieldErr.message}</span>}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-lng">Longitude</label>
                <input
                  id="del-lng"
                  name="longitude"
                  type="number"
                  step="any"
                  defaultValue={lngDefault}
                  aria-invalid={fieldErr?.field === "longitude"}
                />
                {fieldErr?.field === "longitude" && <span className="fleet-error-text">{fieldErr.message}</span>}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-pkgs">Packages</label>
                <input
                  id="del-pkgs"
                  name="package_count"
                  type="number"
                  defaultValue={editing?.package_count ?? 1}
                  aria-invalid={fieldErr?.field === "package_count"}
                />
                {fieldErr?.field === "package_count" && (
                  <span className="fleet-error-text">{fieldErr.message}</span>
                )}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-wt">Weight (kg)</label>
                <input
                  id="del-wt"
                  name="weight_kg"
                  type="number"
                  step="any"
                  defaultValue={editing?.weight_kg ?? 2.5}
                  aria-invalid={fieldErr?.field === "weight_kg"}
                />
                {fieldErr?.field === "weight_kg" && (
                  <span className="fleet-error-text">{fieldErr.message}</span>
                )}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-svc">Service Duration (seconds)</label>
                <input
                  id="del-svc"
                  name="service_seconds"
                  type="number"
                  defaultValue={editing?.service_seconds ?? 75}
                  aria-invalid={fieldErr?.field === "service_seconds"}
                />
                {fieldErr?.field === "service_seconds" && (
                  <span className="fleet-error-text">{fieldErr.message}</span>
                )}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-prio">Priority (1–5)</label>
                <select id="del-prio" name="priority" defaultValue={editing?.priority ?? 2}>
                  {[1, 2, 3, 4, 5].map((p) => (
                    <option key={p} value={p}>
                      {p} {p === 5 ? "(Urgent)" : p === 1 ? "(Standard)" : ""}
                    </option>
                  ))}
                </select>
              </div>
              <div className="fleet-field">
                <label htmlFor="del-dl">Deadline (min from now, optional)</label>
                <input
                  id="del-dl"
                  name="deadline_minutes"
                  type="number"
                  placeholder="Optional"
                  aria-invalid={fieldErr?.field === "deadline_minutes"}
                />
                {fieldErr?.field === "deadline_minutes" && (
                  <span className="fleet-error-text">{fieldErr.message}</span>
                )}
              </div>
              <div className="fleet-field">
                <label htmlFor="del-notes">Handling Instructions</label>
                <input
                  id="del-notes"
                  name="instructions"
                  defaultValue={editing?.instructions || ""}
                  placeholder="Gate / Floor / Fragile"
                />
              </div>
            </div>
            <div style={{ marginTop: 12, display: "flex", gap: 8, alignItems: "center" }}>
              <button type="submit" disabled={busy} className="fleet-btn primary">
                {editing ? "Save Delivery" : "Add Delivery Stop"}
              </button>
              <small style={{ color: "var(--fleet-muted)" }}>
                {snapshot.deliveries.length}/{snapshot.settings.max_stops_per_dispatch} stops · Optimizer assigns drivers automatically
              </small>
            </div>
          </form>
        </div>

        <div className="fleet-card">
          <h2>
            CSV Batch Import
            <a
              className="fleet-btn"
              href={`${api}admin/fleet/deliveries/template`}
              download="parkroute_deliveries_template.csv"
            >
              <Download size={14} /> Template CSV
            </a>
          </h2>
          <div className="fleet-field" style={{ marginBottom: 10 }}>
            <div className="demo-file-links">
              <button type="button" className="fleet-btn primary"
                disabled={busy || snapshot.dispatch.status !== "DRAFT"}
                onClick={() => previewCsv()}>
                Preview default CSV
              </button>
              <a href="/demo/parkroute-default.csv" download>6 stops for 2 drivers</a>
            </div>
            <small>Two walking loops at the demo bays below. Use Compare in Optimization, then choose Balanced.</small>
            <small>P01 (17.785096, 83.381066) &middot; P02 (17.781017, 83.380590)</small>
            <div className="demo-file-links">
              <button type="button" className="fleet-btn" disabled={busy || snapshot.dispatch.status !== "DRAFT"}
                onClick={() => previewCsv(undefined, 8)}>Preview balanced CSV</button>
              <a href="/demo/parkroute-balanced-8.csv" download>8 stops for 2 drivers</a>
              <a href="/demo/parkroute-parking-3.csv" download>3 matching parking bays</a>
            </div>
            {defaultBatch && missingDemoBays.length > 0 && (
              <p role="alert" className="fleet-error-text">
                Check Parking before optimizing. Add or refresh these demo bays at the listed coordinates:{" "}
                {missingDemoBays.map(b => b.id).join(", ")}.
              </p>
            )}
            <div className="demo-file-links">
              <a href="/demo/parkroute-15.csv" download>5-bay example: all 15 stops</a>
              <a href="/demo/parkroute-remaining-12.csv" download>5-bay example: D04 through D15</a>
              <a href="/demo/parkroute-guide.html" target="_blank" rel="noreferrer">Manual entry sheet &amp; scripts</a>
            </div>
            {snapshot.deliveries.length > 0 && (
              <label className="fleet-check">
                <input type="checkbox" checked={replaceExisting} disabled={busy}
                  onChange={e => setReplaceExisting(e.target.checked)} />
                Replace {snapshot.deliveries.length} existing stops instead of appending
              </label>
            )}
            {needsReplacement && <small role="status">Check Replace above to switch this draft to the {defaultBatch} demo stops. No orders change until you confirm.</small>}
            <label htmlFor="csv-upload">Upload CSV File</label>
            <input
              id="csv-upload"
              disabled={busy}
              type="file"
              accept=".csv,text/csv"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                const txt = await file.text();
                setDefaultBatch(null);
                setReplaceExisting(false);
                setCsvText(txt);
                void previewCsv(txt);
              }}
            />
          </div>
          <div className="fleet-field">
            <label htmlFor="csv-paste">Or Paste CSV Rows</label>
            <textarea
              id="csv-paste"
              disabled={busy}
              rows={4}
              value={csvText}
              onChange={(e) => {
                setDefaultBatch(null);
                setCsvText(e.target.value);
                setCsvPreview(null);
              }}
              placeholder="delivery_id,label,latitude,longitude,package_count,weight_kg,service_time_seconds,instructions,priority,deadline_minutes_from_now"
            />
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              className="fleet-btn"
              disabled={busy || !csvText.trim()}
              onClick={() => previewCsv(csvText)}
            >
              <Upload size={14} /> Validate & Preview CSV
            </button>
            {csvPreview?.valid && (
              <button
                type="button"
                className="fleet-btn primary"
                disabled={busy || needsReplacement}
                onClick={confirmCsv}
              >
                <CheckCircle2 size={14} /> Confirm Import ({csvPreview.summary?.row_count} stops)
              </button>
            )}
          </div>
          {csvPreview && (
            <div style={{ marginTop: 10 }}>
              {csvPreview.valid ? (
                <p className="fleet-pill ok">
                  Valid CSV · {csvPreview.summary?.row_count} stops · {csvPreview.summary?.total_packages} pkg ·{" "}
                  {csvPreview.summary?.total_weight_kg} kg
                </p>
              ) : (
                <div style={{ marginTop: 6 }}>
                  {csvPreview.errors.map((err, idx) => (
                    <div key={idx} className="fleet-error-text">
                      Row {err.row}: {err.message}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="fleet-card">
        <h2>
          Centralized Delivery Queue ({filtered.length})
          <div style={{ display: "flex", gap: 8 }}>
            <input
              aria-label="Search deliveries"
              placeholder="Search ID, label, driver..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{
                background: "var(--fleet-input)",
                border: "1px solid var(--fleet-line)",
                borderRadius: 8,
                padding: "6px 10px",
                color: "var(--fleet-text)",
                fontSize: 13,
              }}
            />
            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              style={{
                background: "var(--fleet-input)",
                border: "1px solid var(--fleet-line)",
                borderRadius: 8,
                padding: "6px 10px",
                color: "var(--fleet-text)",
                fontSize: 13,
              }}
            >
              <option value="">All statuses</option>
              {["PENDING", "ASSIGNED", "IN_PROGRESS", "COMPLETED", "FAILED", "UNASSIGNED", "HANDOFF_PENDING"].map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>
        </h2>
        <div className="fleet-table-wrap">
          <table className="fleet-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Label</th>
                <th>Pkgs / Wt</th>
                <th>Driver</th>
                <th>Bay</th>
                <th>Prio</th>
                <th>ETA (IST)</th>
                <th>Status</th>
                <th>Earned</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((o) => {
                const locked = ["COMPLETED", "FAILED", "IN_PROGRESS"].includes(o.status);
                return (
                  <tr key={o.delivery_id}>
                    <td>
                      <strong>{o.delivery_id}</strong>
                    </td>
                    <td>{o.label}</td>
                    <td>
                      {o.package_count} pkg · {o.weight_kg} kg
                    </td>
                    <td>{o.assigned_driver_id || "—"}</td>
                    <td>{o.assigned_bay_id || "—"}</td>
                    <td>P{o.priority}</td>
                    <td>{formatISTTime(o.estimated_arrival)}</td>
                    <td>
                      <span
                        className={`fleet-pill ${
                          o.status === "COMPLETED"
                            ? "ok"
                            : o.status === "FAILED" || o.status === "UNASSIGNED"
                              ? "danger"
                              : o.status === "HANDOFF_PENDING"
                                ? "warn"
                                : "teal"
                        }`}
                      >
                        {o.status}
                      </span>
                    </td>
                    <td>{formatINR(o.earnings_paise)}</td>
                    <td>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="fleet-btn"
                          disabled={locked || busy}
                          onClick={() => setEditing(o)}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="fleet-btn danger"
                          disabled={locked || busy}
                          onClick={async () => {
                            if (!confirm(`Delete unstarted stop ${o.delivery_id}?`)) return;
                            setBusy(true);
                            try {
                              onRefresh(await call(`admin/fleet/deliveries/${o.delivery_id}`, {}, "DELETE"));
                              notify(`Deleted ${o.delivery_id}`);
                            } catch (err) {
                              notify((err as Error).message, true);
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Parking & Shared Reservation Calendar Panel
// ---------------------------------------------------------------------------
export function ParkingPanel({
  snapshot,
  onRefresh,
  pickedPoint,
  onRequestMapPick,
  busy,
  setBusy,
  notify,
}: {
  snapshot: FleetSnapshot;
  onRefresh: (s: FleetSnapshot) => void;
  pickedPoint: FleetPoint | null;
  onRequestMapPick: () => void;
  busy: boolean;
  setBusy: (b: boolean) => void;
  notify: (msg: string, isError?: boolean) => void;
}) {
  const [editing, setEditing] = useState<(typeof snapshot.bays)[0] | null>(null);

  const [parkingPreview, setParkingPreview] = useState<{
    text: string;
    rows: {id: string; name: string; latitude: number; longitude: number; capacity: number;
      status: string; permitted: boolean; ttl_minutes: number}[];
    existing: string[];
  } | null>(null);
  const [allowUpdates, setAllowUpdates] = useState(false);
  const canImport = !busy && snapshot.dispatch.status === "DRAFT";

  async function previewParking(file?: File) {
    setBusy(true);
    setParkingPreview(null);
    setAllowUpdates(false);
    try {
      if (file && file.size > 800000) throw new Error("Choose a smaller parking CSV (up to 100 bays).");
      const source = file ?? await fetch("/demo/parkroute-parking-3.csv");
      if ("ok" in source && !source.ok) throw new Error("Could not load the parking sample.");
      const text = await source.text();
      const preview = await call("admin/fleet/bays/import", { csv_text: text });
      setParkingPreview({ ...preview, text });
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function importParking() {
    if (!parkingPreview || !canImport) return;
    setBusy(true);
    try {
      const next = await call("admin/fleet/bays/import", {
        csv_text: parkingPreview.text,
        confirm: true,
        update_ids: allowUpdates ? parkingPreview.existing : [],
      });
      onRefresh(next);
      setEditing(null);
      setParkingPreview(null);
      notify("Imported " + parkingPreview.rows.length + " parking bays.");
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function saveBay(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = {
      id: String(f.get("id") || "").trim(),
      name: String(f.get("name") || "").trim(),
      latitude: Number(f.get("latitude")),
      longitude: Number(f.get("longitude")),
      capacity: Number(f.get("capacity")),
      access: String(f.get("access") || "").trim(),
      permitted: f.has("permitted"),
      restricted_vehicle: String(f.get("restricted_vehicle") || "").trim(),
      opens: Number(f.get("opens")),
      closes: Number(f.get("closes")),
      max_minutes: Number(f.get("max_minutes")),
      search_seconds: Number(f.get("search_seconds")),
      failure_seconds: Number(f.get("failure_seconds")),
      status: String(f.get("status") || "AVAILABLE_REPORTED"),
      ttl_minutes: Number(f.get("ttl_minutes")),
      busy_lanes: Number(f.get("busy_lanes") || 0),
      busy_until: 0,
      note: String(f.get("note") || "").trim(),
    };
    setBusy(true);
    try {
      const next = await call("admin/fleet/bays", body);
      onRefresh(next);
      setEditing(null);
      notify(`Saved parking observation for ${body.id}`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="fleet-card">
        <h2>Parking CSV import</h2>
        <div className="demo-file-links">
          <button type="button" className="fleet-btn primary" disabled={!canImport}
            onClick={() => previewParking()}>Preview 3 demo bays</button>
          <a href="/demo/parkroute-parking-3.csv" download>Parking CSV template</a>
          <a href="/demo/parkroute-balanced-8.csv" download>8 matching deliveries</a>
        </div>
        {snapshot.dispatch.status !== "DRAFT" ? (
          <p>CSV import is available in draft. Use individual observations during a live route.</p>
        ) : (
          <div className="fleet-field">
            <label htmlFor="parking-csv">Upload parking CSV</label>
            <input id="parking-csv" type="file" accept=".csv,text/csv" disabled={busy}
              onChange={e => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void previewParking(file);
              }} />
            <small>Preview up to 100 bays. The fictional demo bays match the Balanced CSV in Deliveries.</small>
          </div>
        )}
        {parkingPreview && (
          <>
            <div className="fleet-table-wrap">
              <table className="fleet-table">
                <thead><tr><th>Bay</th><th>Action</th><th>Coordinates</th><th>Capacity</th><th>Status</th><th>Permitted</th><th>Valid for</th></tr></thead>
                <tbody>{parkingPreview.rows.map(bay => (
                  <tr key={bay.id}>
                    <td>{bay.id} &middot; {bay.name}</td>
                    <td>{parkingPreview.existing.includes(bay.id) ? "Update" : "Add"}</td>
                    <td>{bay.latitude}, {bay.longitude}</td>
                    <td>{bay.capacity}</td><td>{bay.status}</td><td>{bay.permitted ? "Yes" : "No"}</td>
                    <td>{bay.ttl_minutes} min</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            {parkingPreview.existing.length > 0 && (
              <label className="fleet-check" style={{ whiteSpace: "normal" }}>
                <input type="checkbox" disabled={busy} checked={allowUpdates}
                  onChange={e => setAllowUpdates(e.target.checked)} />
                Replace settings for {parkingPreview.existing.length} matching bays. Omitted fields reset to defaults.
              </label>
            )}
            <div className="demo-file-links">
              <button className="fleet-btn primary" type="button" onClick={importParking}
                disabled={!canImport || (parkingPreview.existing.length > 0 && !allowUpdates)}>Confirm parking import</button>
              <button className="fleet-btn" type="button" disabled={busy} onClick={() => setParkingPreview(null)}>Cancel</button>
            </div>
          </>
        )}
      </div>
      <div className="fleet-grid-equal">
        <div className="fleet-card">
          <h2>
            {editing ? `Update Observation · ${editing.id}` : "Add / Observe Parking Bay"}
            <div style={{ display: "flex", gap: 6 }}>
              <button type="button" className="fleet-btn" onClick={onRequestMapPick}>
                <MapPin size={14} /> Pick on Map
              </button>
              {editing && (
                <button type="button" className="fleet-btn" onClick={() => setEditing(null)}>
                  New Bay
                </button>
              )}
            </div>
          </h2>
          <form key={`${editing?.id || "new"}-${pickedPoint?.latitude || ""}`} onSubmit={saveBay}>
            <div className="fleet-form-grid">
              <div className="fleet-field">
                <label htmlFor="bay-id">Bay ID</label>
                <input
                  id="bay-id"
                  name="id"
                  readOnly={!!editing}
                  defaultValue={editing?.id || `P0${snapshot.bays.length + 1}`}
                />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-name">Bay Name</label>
                <input id="bay-name" name="name" required defaultValue={editing?.name || ""} placeholder="Beach Road Bay" />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-lat">Latitude</label>
                <input
                  id="bay-lat"
                  name="latitude"
                  type="number"
                  step="any"
                  required
                  defaultValue={pickedPoint?.latitude ?? editing?.latitude ?? snapshot.dispatch.depot_lat}
                />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-lng">Longitude</label>
                <input
                  id="bay-lng"
                  name="longitude"
                  type="number"
                  step="any"
                  required
                  defaultValue={pickedPoint?.longitude ?? editing?.longitude ?? snapshot.dispatch.depot_lng}
                />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-cap">Capacity (lanes)</label>
                <input id="bay-cap" name="capacity" type="number" min={1} max={10} defaultValue={editing?.capacity ?? 2} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-status">Observed Status</label>
                <select id="bay-status" name="status" defaultValue={editing?.status ?? "AVAILABLE_REPORTED"}>
                  <option value="AVAILABLE_REPORTED">AVAILABLE_REPORTED</option>
                  <option value="OCCUPIED_REPORTED">OCCUPIED_REPORTED</option>
                  <option value="CLOSED">CLOSED</option>
                  <option value="UNKNOWN">UNKNOWN</option>
                </select>
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-search">Search Delay (s)</label>
                <input id="bay-search" name="search_seconds" type="number" min={0} defaultValue={editing?.search_seconds ?? 25} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-fail">Disruption Risk (s)</label>
                <input id="bay-fail" name="failure_seconds" type="number" min={0} defaultValue={editing?.failure_seconds ?? 20} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-opens">Opens (IST hour)</label>
                <input id="bay-opens" name="opens" type="number" min={0} max={23} defaultValue={editing?.opens ?? 0} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-closes">Closes (IST hour)</label>
                <input id="bay-closes" name="closes" type="number" min={1} max={24} defaultValue={editing?.closes ?? 24} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-max">Max Stay (min)</label>
                <input id="bay-max" name="max_minutes" type="number" min={1} defaultValue={editing?.max_minutes ?? 45} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-ttl">Freshness TTL (min)</label>
                <input id="bay-ttl" name="ttl_minutes" type="number" min={1} max={120} defaultValue={editing?.ttl_minutes ?? 60} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-access">Access Notes</label>
                <input id="bay-access" name="access" defaultValue={editing?.access ?? "Verify local unloading signage"} />
              </div>
              <div className="fleet-field">
                <label htmlFor="bay-note">Observation Note</label>
                <input id="bay-note" name="note" placeholder="Optional update note" />
              </div>
            </div>
            <label className="fleet-check" style={{ marginTop: 10 }}>
              <input type="checkbox" name="permitted" defaultChecked={editing?.permitted ?? true} />
              Unloading permission verified
            </label>
            <div style={{ marginTop: 12 }}>
              <button type="submit" disabled={busy} className="fleet-btn primary">
                Save Observation
              </button>
            </div>
          </form>
        </div>

        <div className="fleet-card">
          <h2>
            Parking Inventory ({snapshot.bays.length})
            <button
              type="button"
              className="fleet-btn"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  onRefresh(await call("admin/fleet/reservations/check-overruns", {}));
                  notify("Checked active parking occupancy for overruns.");
                } catch (err) {
                  notify((err as Error).message, true);
                } finally {
                  setBusy(false);
                }
              }}
            >
              <RefreshCw size={14} /> Check Overruns
            </button>
          </h2>
          <small style={{ color: "var(--fleet-muted)", display: "block", marginBottom: 10 }}>
            Reservations are internal fleet coordination decisions, not legally guaranteed curb bookings.
          </small>
          {snapshot.bays.map((b) => (
            <div key={b.id} className="fleet-driver-row">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <strong>
                  {b.id} · {b.name}
                </strong>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  {b.is_fictional_demo && <span className="fleet-pill warn">Fictional Demo</span>}
                  <span
                    className={`fleet-pill ${
                      b.condition === "AVAILABLE_REPORTED"
                        ? "ok"
                        : b.condition === "CLOSED"
                          ? "danger"
                          : "warn"
                    }`}
                  >
                    {b.condition}
                  </span>
                </div>
              </div>
              <small style={{ color: "var(--fleet-muted)" }}>
                Capacity {b.capacity} · Active res {b.active_reservations_count} ({b.occupied_count} occupied) · Search{" "}
                {b.search_seconds}s · Risk {b.failure_seconds}s · TTL {b.ttl_minutes}m
              </small>
              <div style={{ display: "flex", gap: 6 }}>
                <button type="button" className="fleet-btn" onClick={() => setEditing(b)}>
                  Edit / Re-observe
                </button>
                {b.condition !== "CLOSED" && (
                  <button
                    type="button"
                    className="fleet-btn danger"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        onRefresh(
                          await call(`admin/fleet/bays/${b.id}/observe`, {
                            id: b.id,
                            name: b.name,
                            latitude: b.latitude,
                            longitude: b.longitude,
                            capacity: b.capacity,
                            access: b.access,
                            permitted: b.permitted,
                            restricted_vehicle: b.restricted_vehicle,
                            opens: b.opens,
                            closes: b.closes,
                            max_minutes: b.max_minutes,
                            search_seconds: b.search_seconds,
                            failure_seconds: b.failure_seconds,
                            status: "CLOSED",
                            ttl_minutes: b.ttl_minutes,
                            busy_lanes: b.busy_lanes,
                            busy_until: b.busy_until,
                            is_fictional_demo: b.is_fictional_demo,
                            note: "Bay marked closed from Parking inventory",
                          }),
                        );
                        notify(`Marked ${b.id} CLOSED and replanned affected routes.`);
                      } catch (err) {
                        notify((err as Error).message, true);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    Close Bay
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="fleet-card">
        <h2>Shared Fleet Parking Calendar ({snapshot.reservations.length})</h2>
        {!snapshot.reservations.length ? (
          <p style={{ color: "var(--fleet-muted)" }}>No parking reservations yet. Optimize and confirm an allocation.</p>
        ) : (
          <div className="fleet-table-wrap">
            <table className="fleet-table">
              <thead>
                <tr>
                  <th>Bay</th>
                  <th>Lane</th>
                  <th>Driver / Vehicle</th>
                  <th>ETA</th>
                  <th>Reserved Window (IST)</th>
                  <th>Status</th>
                  <th>Rev</th>
                </tr>
              </thead>
              <tbody>
                {snapshot.reservations.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <strong>{r.bay_id}</strong>
                    </td>
                    <td>Lane {r.lane_index + 1}</td>
                    <td>
                      {r.driver_id} ({r.vehicle_id})
                    </td>
                    <td>{formatISTTime(r.estimated_arrival)}</td>
                    <td>
                      {formatISTTime(r.reserved_start)} – {formatISTTime(r.reserved_end)}
                    </td>
                    <td>
                      <span
                        className={`fleet-pill ${
                          r.status === "Occupied"
                            ? "warn"
                            : r.status === "Completed"
                              ? "ok"
                              : r.status === "Blocked" || r.status === "Released"
                                ? "danger"
                                : "teal"
                        }`}
                      >
                        {r.status}
                        {r.overrun_flagged ? " · OVERRUN" : ""}
                      </span>
                    </td>
                    <td>v{r.revision}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Optimization Preview & Strategy Comparison Panel
// ---------------------------------------------------------------------------
export function OptimizationPanel({
  snapshot,
  onRefresh,
  busy,
  setBusy,
  notify,
}: {
  snapshot: FleetSnapshot;
  onRefresh: (s: FleetSnapshot) => void;
  busy: boolean;
  setBusy: (b: boolean) => void;
  notify: (msg: string, isError?: boolean) => void;
}) {
  const [strategy, setStrategy] = useState<"EFFICIENCY" | "BALANCED" | "FAIRNESS">(
    snapshot.dispatch.strategy || "BALANCED",
  );
  const [selectedDrivers, setSelectedDrivers] = useState<string[]>(
    snapshot.drivers.filter((d) => d.available).map((d) => d.id),
  );
  const [preview, setPreview] = useState<OptimizationPreviewResponse | null>(null);

  const eligibleIds = snapshot.drivers
    .filter((d) => d.available && selectedDrivers.includes(d.id))
    .map((d) => d.id);

  async function runOptimization(compareAll: boolean) {
    if (!eligibleIds.length) return;
    setPreview(null);
    setBusy(true);
    try {
      const res: OptimizationPreviewResponse = await call("admin/fleet/optimize/preview", {
        strategy,
        driver_ids: eligibleIds,
        compare_all: compareAll,
      });
      setPreview(res);
      notify(compareAll ? "Compared Efficiency, Balanced, and Fairness strategies." : `Generated ${strategy} optimization preview.`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function confirmPlan() {
    if (!preview || !canConfirm) return;
    setBusy(true);
    try {
      const next = await call("admin/fleet/optimize/confirm", {
        preview_id: preview.preview_id,
        strategy,
      });
      onRefresh(next);
      setPreview(null);
      notify(`Confirmed ${strategy} fleet allocation. Drivers can now be paired.`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  const activeResult: OptimizationResult | null = preview
    ? preview.comparisons?.[strategy] || preview.result
    : null;
  const stalePreview = preview && preview.state_version !== snapshot.state_version;
  const expired = useExpired(preview?.expires_at);
  const canConfirm = !!activeResult && !busy && !expired && !stalePreview &&
    eligibleIds.length > 0 && activeResult.strategy === strategy &&
    activeResult.served_count > 0 && activeResult.all_routes_validated === true &&
    ["Optimal", "Feasible"].includes(activeResult.solver_status);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="fleet-card">
        <h2>Fleet Optimization Controls (CP-SAT + Google Routes)</h2>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center", marginBottom: 12 }}>
          <div>
            <small style={{ color: "var(--fleet-muted)", display: "block" }}>Common Depot</small>
            <strong>
              {snapshot.dispatch.depot_name} ({snapshot.dispatch.depot_lat.toFixed(4)},{" "}
              {snapshot.dispatch.depot_lng.toFixed(4)})
            </strong>
          </div>
          <div>
            <small style={{ color: "var(--fleet-muted)", display: "block" }}>Orders / Eligible Bays</small>
            <strong>
              {snapshot.deliveries.length} stops ·{" "}
              {snapshot.bays.filter((b) => b.condition === "AVAILABLE_REPORTED" && b.permitted).length} open bays
            </strong>
          </div>
          <div>
            <small style={{ color: "var(--fleet-muted)", display: "block" }}>Strategy</small>
            <select
              aria-label="Optimization strategy"
              value={strategy}
              disabled={busy}
              onChange={(e) => {
                if (!preview?.comparisons) setPreview(null);
                setStrategy(e.target.value as typeof strategy);
              }}
              style={{
                background: "var(--fleet-input)",
                border: "1px solid var(--fleet-line)",
                borderRadius: 8,
                padding: "6px 10px",
                color: "var(--fleet-text)",
              }}
            >
              <option value="EFFICIENCY">Efficiency (Min operational cost)</option>
              <option value="BALANCED">Balanced (Default · ≤ +10% cost)</option>
              <option value="FAIRNESS">Fairness (Min earnings gap · ≤ +25% cost)</option>
            </select>
          </div>
        </div>

        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 14 }}>
          {snapshot.drivers.map((d) => (
            <label key={d.id} className="fleet-check">
              <input
                type="checkbox"
                disabled={busy || !d.available}
                checked={d.available && selectedDrivers.includes(d.id)}
                onChange={(e) => {
                  setPreview(null);
                  setSelectedDrivers((prev) =>
                    e.target.checked ? [...prev, d.id] : prev.filter((x) => x !== d.id),
                  );
                }}
              />
              <span style={{ color: d.color, fontWeight: 700 }}>{d.id}</span> ({d.name})
            </label>
          ))}
        </div>

        {!eligibleIds.length && <p role="alert">Select at least one available driver.</p>}
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <button
            type="button"
            className="fleet-btn primary"
            disabled={busy || !eligibleIds.length || !snapshot.deliveries.length}
            onClick={() => runOptimization(false)}
          >
            {busy ? "Solving…" : `Run ${strategy} Optimization`}
          </button>
          <button
            type="button"
            className="fleet-btn"
            disabled={busy || !eligibleIds.length || !snapshot.deliveries.length}
            onClick={() => runOptimization(true)}
          >
            Compare Efficiency vs Balanced vs Fairness
          </button>
          {activeResult && (
            <button
              type="button"
              className="fleet-btn primary"
              disabled={!canConfirm}
              onClick={confirmPlan}
            >
              <CheckCircle2 size={15} /> Confirm {strategy} Allocation
            </button>
          )}
        </div>
        {busy && (
          <p style={{ color: "var(--fleet-muted)", marginTop: 8, fontSize: 13 }}>
            Computing candidate walking circuits, solving shared-parking CP-SAT schedule, and validating live routes…
          </p>
        )}
        {!snapshot.configured && (
          <p className="fleet-error-text" style={{ marginTop: 8 }}>
            Google Routes API key is not configured on the backend. Live optimization will report Routing provider unavailable until configured (or mocked in tests).
          </p>
        )}
        {expired && (
          <p className="fleet-error-text" role="alert">
            Allocation preview expired. Run optimization again to refresh parking reservations.
          </p>
        )}
        {stalePreview && (
          <p className="fleet-error-text" style={{ marginTop: 8 }}>
            Fleet state changed since this preview was generated. Re-run optimization before confirming.
          </p>
        )}
      </div>

      {preview?.comparisons && (
        <div className="fleet-grid-3">
          {(["EFFICIENCY", "BALANCED", "FAIRNESS"] as const).map((k) => {
            const r = preview.comparisons![k];
            const selected = k === strategy;
            return (
              <div
                key={k}
                className="fleet-card"
                style={{ borderColor: selected ? "var(--fleet-accent)" : undefined }}
              >
                <h2>
                  {k}
                  <span className="fleet-pill teal">{r.solver_status}</span>
                </h2>
                <p style={{ margin: "4px 0", fontSize: 13 }}>
                  Served: <strong>{r.served_count}</strong> · Unassigned: <strong>{r.unassigned_count}</strong>
                </p>
                <p style={{ margin: "4px 0", fontSize: 13 }}>
                  Operational time: <strong>{formatDuration(r.metrics.total_operational_time_seconds)}</strong> (
                  +{r.metrics.cost_vs_efficiency_pct}%)
                </p>
                <p style={{ margin: "4px 0", fontSize: 13 }}>
                  Earnings gap: <strong>{formatINR(r.fairness.earnings_gap_paise)}</strong> · Jain&apos;s:{" "}
                  <strong>{r.fairness.jains_fairness_index ?? "N/A"}</strong>
                </p>
                {r.warnings.map(w => <p key={w} className="fleet-error-text">{w}</p>)}
                <button
                  type="button"
                  className={`fleet-btn ${selected ? "primary" : ""}`}
                  style={{ marginTop: 8, width: "100%" }}
                  disabled={busy}
                  onClick={() => setStrategy(k)}
                >
                  {selected ? "Selected" : `Select ${k}`}
                </button>
              </div>
            );
          })}
        </div>
      )}

      {activeResult && (
        <div className="fleet-card">
          <h2>
            Allocation Preview · {activeResult.strategy} ({activeResult.solver_status} ·{" "}
            {activeResult.solver_ms} ms solver
            {activeResult.telemetry ? ` / ${activeResult.telemetry.provider_ms} ms routing` : ""})
            <span className={`fleet-pill ${activeResult.all_routes_validated === false ? "danger" : "ok"}`}>
              {activeResult.served_count} Served ·{" "}
              {activeResult.all_routes_validated === false ? "Unvalidated Routes" : "Provider-Validated"} · Finish{" "}
              {formatDuration(activeResult.metrics.fleet_completion_time_seconds)}
            </span>
          </h2>
          {activeResult.telemetry && (
            <small style={{ color: "var(--fleet-muted)", display: "block", marginBottom: 8 }}>
              Candidate gen {activeResult.telemetry.candidate_gen_ms} ms · Refinement rounds{" "}
              {activeResult.telemetry.refinement_rounds} · Routing calls {activeResult.telemetry.routing_requests} (
              {activeResult.telemetry.matrix_elements} matrix elements)
            </small>
          )}
          {activeResult.warnings.map((w, i) => (
            <p key={i} className="fleet-error-text">
              {w}
            </p>
          ))}
          <div className="fleet-table-wrap">
            <table className="fleet-table">
              <thead>
                <tr>
                  <th>Driver / Vehicle</th>
                  <th>Stops</th>
                  <th>Pkgs</th>
                  <th>Weight / Payload</th>
                  <th>Visits</th>
                  <th>Drive</th>
                  <th>Walk</th>
                  <th>Wait</th>
                  <th>Est. Work</th>
                  <th>Projected ₹</th>
                </tr>
              </thead>
              <tbody>
                {activeResult.driver_plans.map((p) => (
                  <tr key={p.driver_id}>
                    <td>
                      <strong style={{ color: p.color }}>{p.driver_id}</strong> ({p.vehicle_id})
                    </td>
                    <td>{p.assigned_deliveries}</td>
                    <td>{p.assigned_packages}</td>
                    <td>
                      {p.vehicle_weight_kg} / {p.payload_kg} kg
                    </td>
                    <td>{p.parking_visits}</td>
                    <td>{(p.driving_meters / 1000).toFixed(2)} km</td>
                    <td>{p.walking_meters} m</td>
                    <td>{formatDuration(p.predicted_wait_seconds)}</td>
                    <td>{formatDuration(p.estimated_working_seconds)}</td>
                    <td>
                      <strong>{formatINR(p.expected_earnings_paise)}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {activeResult.unassigned_deliveries.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <h3 style={{ fontSize: 13, fontWeight: 700, marginBottom: 6 }}>Unassigned Deliveries</h3>
              {activeResult.unassigned_deliveries.map((u) => (
                <div key={u.delivery_id} className="fleet-error-text">
                  <AlertTriangle size={13} style={{ display: "inline", marginRight: 4 }} />
                  {u.delivery_id}: {u.reason}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Earnings & Fairness Analytics Panel
// ---------------------------------------------------------------------------
export function EarningsAnalyticsPanel({
  snapshot,
  mode,
}: {
  snapshot: FleetSnapshot;
  mode: "earnings" | "analytics";
}) {
  const e = snapshot.earnings;
  const opt = snapshot.optimization_summary;
  const chartData = e.by_driver.map((d) => ({
    name: d.driver_id,
    Earned: d.earned_paise / 100,
    Remaining: d.remaining_paise / 100,
    Original: d.original_projected_paise / 100,
  }));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="fleet-kpis">
        <div className="fleet-kpi">
          <small>Total Fleet Earned</small>
          <strong>{formatINR(e.total_earned_paise)}</strong>
        </div>
        <div className="fleet-kpi">
          <small>Remaining Opportunity</small>
          <strong>{formatINR(e.total_remaining_paise)}</strong>
        </div>
        <div className="fleet-kpi">
          <small>Original Projected</small>
          <strong>{formatINR(e.total_original_projected_paise)}</strong>
        </div>
        <div className="fleet-kpi">
          <small>Average / Driver</small>
          <strong>{formatINR(e.avg_earned_paise)}</strong>
        </div>
        <div className="fleet-kpi">
          <small>Earnings Gap (Max − Min)</small>
          <strong>{formatINR(e.earnings_gap_paise)}</strong>
        </div>
        <div className="fleet-kpi">
          <small>Actual Jain&apos;s Index</small>
          <strong>{e.fairness_actual.jains_fairness_index ?? "N/A"}</strong>
        </div>
      </div>

      <div className="fleet-card">
        <h2>
          {mode === "earnings" ? "Driver Earnings Breakdown" : "Fairness & Operational Analytics"}
          <span className="fleet-pill teal">{e.label} · Rate {formatINR(e.rate_paise)}/stop</span>
        </h2>
        <p style={{ fontSize: 12, color: "var(--fleet-muted)", marginBottom: 12 }}>
          {e.fairness_actual.explanation} Notice: differences in realized earnings can reflect delivery failures,
          driver availability, or capacity limits rather than unfair initial assignment.
        </p>
        <div className="fleet-grid-equal">
          <div style={{ height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <XAxis dataKey="name" stroke="var(--fleet-muted)" />
                <YAxis stroke="var(--fleet-muted)" />
                <Tooltip />
                <Bar dataKey="Earned" stackId="a" fill="#14b8a6" />
                <Bar dataKey="Remaining" stackId="a" fill="#3b82f6" />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="fleet-table-wrap">
            <table className="fleet-table">
              <thead>
                <tr>
                  <th>Driver</th>
                  <th>Assigned</th>
                  <th>Done</th>
                  <th>Failed</th>
                  <th>Earned</th>
                  <th>Remaining</th>
                  <th>Orig. Proj</th>
                </tr>
              </thead>
              <tbody>
                {e.by_driver.map((d) => (
                  <tr key={d.driver_id}>
                    <td>
                      <strong style={{ color: d.color }}>{d.driver_id}</strong>
                    </td>
                    <td>{d.assigned}</td>
                    <td>{d.completed}</td>
                    <td>{d.failed}</td>
                    <td>
                      <strong>{formatINR(d.earned_paise)}</strong>
                    </td>
                    <td>{formatINR(d.remaining_paise)}</td>
                    <td>{formatINR(d.original_projected_paise)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {mode === "analytics" && opt && (
        <div className="fleet-card">
          <h2>Confirmed Optimization Summary ({opt.strategy} · {opt.solver_status})</h2>
          <div className="fleet-grid-3">
            <div>
              <small style={{ color: "var(--fleet-muted)" }}>Operational Time / Elapsed Work</small>
              <div>
                <strong>{formatDuration(opt.metrics.total_operational_time_seconds)}</strong> /{" "}
                {formatDuration(opt.metrics.elapsed_work_time_seconds)}
              </div>
            </div>
            <div>
              <small style={{ color: "var(--fleet-muted)" }}>Driving / Walking Distance</small>
              <div>
                <strong>{(opt.metrics.total_driving_meters / 1000).toFixed(2)} km</strong> /{" "}
                {opt.metrics.total_walking_meters} m
              </div>
            </div>
            <div>
              <small style={{ color: "var(--fleet-muted)" }}>Initial Projected Jain&apos;s Index</small>
              <div>
                <strong>{opt.fairness.jains_fairness_index ?? opt.fairness.jains_status}</strong> (Gap{" "}
                {formatINR(opt.fairness.earnings_gap_paise)})
              </div>
            </div>
          </div>
        </div>
      )}

      {mode === "earnings" && (
        <div className="fleet-card">
          <h2>Append-Only Earnings Ledger ({e.entries.length} transactions · IST {e.ist_date})</h2>
          {!e.entries.length ? (
            <p style={{ color: "var(--fleet-muted)" }}>No completed delivery credits recorded yet for this dispatch.</p>
          ) : (
            <div className="fleet-table-wrap">
              <table className="fleet-table">
                <thead>
                  <tr>
                    <th>Time (IST)</th>
                    <th>Delivery</th>
                    <th>Driver</th>
                    <th>Vehicle</th>
                    <th>Rate</th>
                    <th>Credited</th>
                  </tr>
                </thead>
                <tbody>
                  {e.entries.map((tx) => (
                    <tr key={tx.id}>
                      <td>{formatISTTime(tx.created_at)}</td>
                      <td>{tx.delivery_id}</td>
                      <td>{tx.driver_id}</td>
                      <td>{tx.vehicle_id}</td>
                      <td>{formatINR(tx.rate_paise)}</td>
                      <td>
                        <strong>{formatINR(tx.amount_paise)}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Activity & Settings Panels
// ---------------------------------------------------------------------------
export function ActivitySettingsPanel({
  snapshot,
  onReset,
  mode,
  onRefresh,
  pickedPoint,
  onRequestMapPick,
  busy,
  setBusy,
  notify,
}: {
  snapshot: FleetSnapshot;
  onReset: (next: FleetSnapshot) => void;
  mode: "activity" | "settings";
  onRefresh: (s: FleetSnapshot) => void;
  pickedPoint: FleetPoint | null;
  onRequestMapPick: () => void;
  busy: boolean;
  setBusy: (b: boolean) => void;
  notify: (msg: string, isError?: boolean) => void;
}) {
  const [resetOpen, setResetOpen] = useState(false);
  const [resetError, setResetError] = useState("");
  async function resetDemo(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget;
    const fields = new FormData(form);
    form.reset();
    setBusy(true);
    setResetError("");
    try {
      const next = await call("admin/fleet/demo/reset", {
        dispatch_id: snapshot.dispatch.id,
        confirmation: String(fields.get("confirmation")),
      }, "POST", String(fields.get("presenter")).trim());
      onReset(next);
    } catch (err) {
      setResetError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveSettings(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const rateRupees = Number(f.get("rate_rupees"));
    const body = {
      earning_rate_paise: Math.round(rateRupees * 100),
      depot_name: String(f.get("depot_name") || "").trim(),
      depot_lat: Number(f.get("depot_lat")),
      depot_lng: Number(f.get("depot_lng")),
      default_strategy: String(f.get("default_strategy") || "BALANCED"),
    };
    if (
      snapshot.dispatch.status !== "DRAFT" &&
      (Math.abs(body.depot_lat - snapshot.dispatch.depot_lat) > 1e-6 ||
        Math.abs(body.depot_lng - snapshot.dispatch.depot_lng) > 1e-6)
    ) {
      if (!confirm("Changing the depot after confirmation will invalidate unstarted driver plans and require re-optimization. Continue?")) {
        return;
      }
    }
    setBusy(true);
    try {
      const next = await call("admin/fleet/settings", body, "PUT");
      onRefresh(next);
      notify("Fleet settings saved. Rate changes apply only to future dispatches.");
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  if (mode === "activity") {
    const groups = new Map<string | null, typeof snapshot.events>();
    for (const driver of snapshot.drivers) groups.set(driver.id, []);
    for (const event of snapshot.events) {
      const id = event.driver_id || null;
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id)!.push(event);
    }
    const openIssues = new Set(snapshot.open_issues.map((issue) => issue.id));

    return (
      <div className="fleet-card">
        <h2>Fleet Activity & Operational Alerts ({snapshot.events.length})</h2>
        {!groups.size && <p>No activity recorded yet.</p>}
        {Array.from(groups, ([id, events]) => {
          const driver = snapshot.drivers.find((item) => item.id === id);
          const alerts = events.filter((event) => openIssues.has(event.id)).length;
          return (
            <details className="fleet-activity" key={id ? "driver-" + id : "fleet"}>
              <summary>
                <span className="fleet-activity-dot" style={{ background: driver?.color ?? "var(--fleet-muted)" }} />
                <span className="fleet-activity-title">
                  <strong>{id ?? "Fleet-wide activity"}{driver && <> &middot; {driver.name}</>}</strong>
                  <small>{events.length} {events.length === 1 ? "event" : "events"}
                    {events.length > 0 && <> &middot; Latest {formatISTTime(events[0].created_at)}</>}</small>
                </span>
                {alerts > 0 && <span className="fleet-pill warn">{alerts} open {alerts === 1 ? "alert" : "alerts"}</span>}
                <ChevronDown size={18} aria-hidden="true" />
              </summary>
              {!events.length && <p>No activity recorded yet.</p>}
              {events.map((ev) => (
                <div key={ev.id} className="fleet-activity-event">
                  <div>
                    <strong>{ev.message}{ev.note && <> &middot; {ev.note}</>}</strong>
                    <small>{formatISTTime(ev.created_at)}</small>
                  </div>
                  <div>
                    <span className="fleet-pill">{ev.kind}</span>
                    {ev.bay_id && <span className="fleet-pill">{ev.bay_id}</span>}
                    {openIssues.has(ev.id) && (
                      <button
                        type="button"
                        className="fleet-btn"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            onRefresh(
                              await call(`admin/fleet/issues/${ev.id}/resolve`, {
                                note: "Acknowledged by dispatcher",
                                clear_exclusion: ev.kind === "parking",
                                replan: false,
                              }),
                            );
                            notify("Issue acknowledged.");
                          } catch (err) {
                            notify((err as Error).message, true);
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        <ShieldAlert size={13} /> Acknowledge
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </details>
          );
        })}
      </div>
    );
  }

  return (
    <div className="fleet-card">
      <h2>
        Common Depot & Earnings Settings
        <button type="button" className="fleet-btn" onClick={onRequestMapPick}>
          <MapPin size={14} /> Pick Depot on Map
        </button>
      </h2>
      <form
        key={`${snapshot.settings.depot_lat}-${pickedPoint?.latitude || ""}`}
        onSubmit={saveSettings}
      >
        <div className="fleet-form-grid">
          <div className="fleet-field">
            <label htmlFor="set-depot-name">Depot Name</label>
            <input id="set-depot-name" name="depot_name" required defaultValue={snapshot.settings.depot_name} />
          </div>
          <div className="fleet-field">
            <label htmlFor="set-depot-lat">Depot Latitude</label>
            <input
              id="set-depot-lat"
              name="depot_lat"
              type="number"
              step="any"
              required
              defaultValue={pickedPoint?.latitude ?? snapshot.settings.depot_lat}
            />
          </div>
          <div className="fleet-field">
            <label htmlFor="set-depot-lng">Depot Longitude</label>
            <input
              id="set-depot-lng"
              name="depot_lng"
              type="number"
              step="any"
              required
              defaultValue={pickedPoint?.longitude ?? snapshot.settings.depot_lng}
            />
          </div>
          <div className="fleet-field">
            <label htmlFor="set-rate">Demonstration Rate (₹ / completed stop)</label>
            <input
              id="set-rate"
              name="rate_rupees"
              type="number"
              step="1"
              min={0}
              required
              defaultValue={snapshot.settings.earning_rate_paise / 100}
            />
          </div>
          <div className="fleet-field">
            <label htmlFor="set-strat">Default Strategy</label>
            <select id="set-strat" name="default_strategy" defaultValue={snapshot.settings.default_strategy}>
              <option value="EFFICIENCY">EFFICIENCY</option>
              <option value="BALANCED">BALANCED</option>
              <option value="FAIRNESS">FAIRNESS</option>
            </select>
          </div>
        </div>
        <p style={{ fontSize: 12, color: "var(--fleet-muted)", marginTop: 10 }}>
          Note: The demonstration earning rate is snapshotted when a dispatch is confirmed. Updating it here affects
          future dispatches only and never modifies already earned entries.
        </p>
        <div style={{ marginTop: 12, display: "flex", gap: 10 }}>
          <button type="submit" disabled={busy} className="fleet-btn primary">
            Save Settings
          </button>
          {snapshot.dispatch.status !== "DRAFT" && (
            <button
              type="button"
              className="fleet-btn danger"
              disabled={busy}
              onClick={async () => {
                if (!confirm("Complete and archive the current fleet dispatch? This preserves completed earnings and prepares a fresh draft.")) {
                  return;
                }
                setBusy(true);
                try {
                  onRefresh(await call("admin/fleet/dispatch/complete", {}));
                  notify("Fleet dispatch completed.");
                } catch (err) {
                  notify((err as Error).message, true);
                } finally {
                  setBusy(false);
                }
              }}
            >
              Complete Fleet Dispatch
            </button>
          )}
        </div>
      </form>
      <section className="demo-controls" aria-label="Demo controls">
        <h2>Demo controls</h2>
        <p>Use a fresh workspace for the next presentation. The reset affects everyone using this server.</p>
        <a href="/demo/parkroute-guide.html" target="_blank" rel="noreferrer">Open the rehearsal and presentation guide</a>
        {!resetOpen ? (
          <button type="button" disabled={busy} className="fleet-btn danger"
            onClick={() => { setResetError(""); setResetOpen(true); }}>
            Reset Demo Workspace
          </button>
        ) : (
          <form onSubmit={resetDemo} autoComplete="off">
            <p role="alert">
              Archive this dispatch, disconnect all phones and clear the active roster,
              vehicles, bays, deliveries and activity. Simulation restarts at zero.
              Archived earnings are preserved. Defaults return to Balanced and &#8377;40 per stop.
            </p>
            <label className="fleet-field">Presenter key
              <input name="presenter" type="password" autoComplete="off" required disabled={busy} />
            </label>
            <label className="fleet-field">Type RESET to confirm
              <input name="confirmation" required pattern="RESET" disabled={busy} autoComplete="off" />
            </label>
            {resetError && <p role="alert" className="fleet-error-text">{resetError}</p>}
            <div className="demo-file-links">
              <button type="button" className="fleet-btn" disabled={busy} onClick={() => setResetOpen(false)}>Cancel</button>
              <button type="submit" className="fleet-btn danger" disabled={busy}>Archive and reset</button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
}
