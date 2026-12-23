"use client";
import { useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import {
  Activity,
  BarChart3,
  CheckCircle2,
  CircleDot,
  Coins,
  LayoutDashboard,
  MapPin,
  Package,
  ParkingCircle,
  QrCode,
  RefreshCw,
  Route,
  Settings,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import { call } from "../types";
import { FleetMap } from "./FleetMap";
import {
  ActivitySettingsPanel,
  DeliveriesPanel,
  DriversPanel,
  EarningsAnalyticsPanel,
  OptimizationPanel,
  ParkingPanel,
} from "./FleetPanels";
import {
  FleetPoint,
  formatINR,
  formatISTTime,
} from "./types";
import { useFleet } from "./useFleet";
import "./fleet.css";

type NavKey =
  | "overview"
  | "drivers"
  | "deliveries"
  | "parking"
  | "optimization"
  | "earnings"
  | "analytics"
  | "activity"
  | "settings";

const NAV_ITEMS: { key: NavKey; label: string; icon: typeof LayoutDashboard }[] = [
  { key: "overview", label: "Overview", icon: LayoutDashboard },
  { key: "drivers", label: "Drivers", icon: Users },
  { key: "deliveries", label: "Deliveries", icon: Package },
  { key: "parking", label: "Parking", icon: ParkingCircle },
  { key: "optimization", label: "Optimization", icon: Route },
  { key: "earnings", label: "Earnings", icon: Coins },
  { key: "analytics", label: "Analytics", icon: BarChart3 },
  { key: "activity", label: "Activity", icon: Activity },
  { key: "settings", label: "Settings", icon: Settings },
];

export default function FleetDashboard() {
  const { snapshot, accept, offline, lastSync, refresh } = useFleet();
  const [nav, setNav] = useState<NavKey>("overview");
  const [selectedDriver, setSelectedDriver] = useState("");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ msg: string; err: boolean } | null>(null);
  const [pickTarget, setPickTarget] = useState<NavKey | null>(null);
  const [pickedPoint, setPickedPoint] = useState<FleetPoint | null>(null);
  const [pairModal, setPairModal] = useState<{
    driver_id: string;
    driver_name: string;
    vehicle_id: string;
    token: string;
    code: string;
    expires: number;
    origin: string | null;
  } | null>(null);
  const [copiedLink, setCopiedLink] = useState(false);

  function notify(msg: string, err = false) {
    setToast({ msg, err });
  }

  async function loadDemoFleet() {
    if (!snapshot) return;
    const needsConfirm =
      snapshot.dispatch.status !== "DRAFT" || snapshot.deliveries.length > 0;
    if (
      needsConfirm &&
      !confirm(
        "Replace current staged/active dispatch data with the Rushikonda demonstration fleet (3 drivers, 15 stops, 5 fictional bays)? Past completed earnings remain archived.",
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      const next = await call("admin/fleet/demo/load", { confirm_replace: true });
      accept(next);
      setToast({
        msg: "Loaded Rushikonda demonstration fleet (₹40/stop · Balanced strategy default).",
        err: false,
      });
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  async function pairDriver(driverId: string) {
    setBusy(true);
    try {
      const res = await call(`admin/fleet/drivers/${driverId}/pair`, {});
      setCopiedLink(false);
      setPairModal(res);
      void refresh();
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }

  if (!snapshot) {
    return (
      <div className="fleet-main">
        <div className="fleet-card">
          <h2>Connecting to ParkRoute Fleet Operations…</h2>
          <p style={{ color: "var(--fleet-muted)" }}>
            {offline || "Synchronizing fleet state, drivers, parking calendar, and earnings ledger…"}
          </p>
          {offline && (
            <button type="button" className="fleet-btn primary" onClick={refresh}>
              <RefreshCw size={14} /> Retry Connection
            </button>
          )}
        </div>
      </div>
    );
  }

  const k = snapshot.kpis;
  const sc = snapshot.setup_checklist;
  const checklistDone = Object.values(sc).every(Boolean);

  return (
    <div className="fleet-shell">
      <aside className="fleet-sidebar" aria-label="Live fleet navigation">
        <div className="fleet-nav-title">Live Operations</div>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const badge =
            item.key === "drivers"
              ? snapshot.drivers.length
              : item.key === "deliveries"
                ? snapshot.deliveries.length
                : item.key === "activity" && k.open_issues > 0
                  ? k.open_issues
                  : null;
          return (
            <button
              key={item.key}
              type="button"
              className={`fleet-nav-btn ${nav === item.key ? "active" : ""}`}
              onClick={() => setNav(item.key)}
            >
              <Icon size={17} />
              <span>{item.label}</span>
              {badge !== null && <span className="fleet-nav-badge">{badge}</span>}
            </button>
          );
        })}
        <div style={{ marginTop: "auto", padding: "12px 10px", fontSize: 12, color: "var(--fleet-muted)" }}>
          <div>Dispatch: {snapshot.dispatch.status}</div>
          <div>Strategy: {snapshot.dispatch.strategy}</div>
          <div>Rate: {formatINR(snapshot.dispatch.earning_rate_paise)}/stop</div>
        </div>
      </aside>

      <div style={{ minWidth: 0, display: "flex", flexDirection: "column" }}>
        <nav className="fleet-mobile-tabs" aria-label="Mobile fleet navigation">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`fleet-btn ${nav === item.key ? "primary" : ""}`}
              onClick={() => setNav(item.key)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <main className="fleet-main">
          <header className="fleet-header">
            <div>
              <h1>{NAV_ITEMS.find((i) => i.key === nav)?.label} · Fleet Command</h1>
              <small style={{ color: "var(--fleet-muted)" }}>
                {offline ||
                  `Synchronized · Last sync ${lastSync ? formatISTTime(lastSync) : "just now"} · ${snapshot.dispatch.depot_name}`}
              </small>
            </div>
            <div className="fleet-header-actions">
              {snapshot.public_demo && (
                <span className="fleet-pill warn">PUBLIC DEMO MODE</span>
              )}
              {snapshot.mobile.enabled && snapshot.mobile.origin && (
                <span className="fleet-pill teal">
                  Phone URL: {snapshot.mobile.origin}/driver/live
                </span>
              )}
              <button
                type="button"
                className="fleet-btn primary"
                disabled={busy}
                onClick={loadDemoFleet}
              >
                <Sparkles size={15} /> Load Demo Fleet
              </button>
              {snapshot.dispatch.status !== "DRAFT" && (
                <button
                  type="button"
                  className="fleet-btn"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      accept(await call("admin/fleet/replan", { reason: "Dispatcher manual replan" }));
                      notify("Replanned active unstarted routes using latest positions.");
                    } catch (e) {
                      notify((e as Error).message, true);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <RefreshCw size={14} /> Replan Fleet
                </button>
              )}
            </div>
          </header>

          {toast && (
            <div
              role={toast.err ? "alert" : "status"}
              className="fleet-card"
              style={{
                borderColor: toast.err ? "var(--fleet-danger)" : "var(--fleet-accent)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "10px 14px",
              }}
            >
              <span>{toast.msg}</span>
              <button type="button" className="fleet-btn" onClick={() => setToast(null)}>
                <X size={14} />
              </button>
            </div>
          )}

          {!checklistDone && nav === "overview" && (
            <div className="fleet-checklist" aria-label="Fleet setup checklist">
              <strong style={{ fontSize: 12, marginRight: 6 }}>Setup Checklist:</strong>
              {[
                ["Depot", sc.depot_configured, "settings"],
                ["Drivers", sc.drivers_ready, "drivers"],
                ["Parking", sc.bays_ready, "parking"],
                ["Deliveries", sc.deliveries_ready, "deliveries"],
                ["Optimize", sc.optimized, "optimization"],
                ["Confirm", sc.confirmed, "optimization"],
                ["Pair Phones", sc.paired, "drivers"],
              ].map(([label, done, target]) => (
                <button
                  key={String(label)}
                  type="button"
                  className={`fleet-pill ${done ? "ok" : ""}`}
                  style={{ cursor: "pointer" }}
                  onClick={() => setNav(target as NavKey)}
                >
                  {done ? <CheckCircle2 size={12} /> : <CircleDot size={12} />}
                  {String(label)}
                </button>
              ))}
            </div>
          )}

          {nav === "overview" && (
            <>
              <div className="fleet-kpis">
                <div className="fleet-kpi">
                  <small>Drivers (Reg / Conn / Shift)</small>
                  <strong>
                    {k.registered_drivers} / {k.connected_drivers} / {k.drivers_on_shift}
                  </strong>
                </div>
                <div className="fleet-kpi">
                  <small>Deliveries (Active / Done / Fail)</small>
                  <strong>
                    {k.active_deliveries} / {k.completed_deliveries} / {k.failed_deliveries}
                  </strong>
                </div>
                <div className="fleet-kpi">
                  <small>Pending / Unassigned</small>
                  <strong>{k.pending_deliveries}</strong>
                </div>
                <div className="fleet-kpi">
                  <small>Reservations / Occupied Bays</small>
                  <strong>
                    {k.active_reservations} / {k.occupied_bays}
                  </strong>
                </div>
                <div className="fleet-kpi">
                  <small>Earned / Remaining (Demo)</small>
                  <strong>
                    {formatINR(k.total_earned_paise)} / {formatINR(k.projected_remaining_paise)}
                  </strong>
                </div>
                <div className="fleet-kpi">
                  <small>Open Operational Alerts</small>
                  <strong style={{ color: k.open_issues > 0 ? "var(--fleet-warn)" : undefined }}>
                    {k.open_issues}
                  </strong>
                </div>
              </div>

              <div className="fleet-grid-2">
                <FleetMap
                  snapshot={snapshot}
                  selectedDriver={selectedDriver}
                  onSelectDriver={setSelectedDriver}
                  pickMode={pickTarget}
                  onPickPoint={
                    pickTarget
                      ? (pt) => {
                          setPickedPoint(pt);
                          setNav(pickTarget);
                          setPickTarget(null);
                          notify(`Picked coordinates (${pt.latitude}, ${pt.longitude}).`);
                        }
                      : undefined
                  }
                />

                <div className="fleet-card" style={{ maxHeight: 560, overflowY: "auto" }}>
                  <h2>
                    Fleet Roster ({snapshot.drivers.length})
                    <button type="button" className="fleet-btn" onClick={() => setNav("drivers")}>
                      Manage
                    </button>
                  </h2>
                  {!snapshot.drivers.length && (
                    <p style={{ color: "var(--fleet-muted)" }}>
                      Click <strong>Load Demo Fleet</strong> or go to <strong>Drivers</strong> to begin.
                    </p>
                  )}
                  {snapshot.drivers.map((d) => (
                    <div
                      key={d.id}
                      className={`fleet-driver-row ${selectedDriver === d.id ? "selected" : ""}`}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <button
                          type="button"
                          onClick={() => setSelectedDriver(selectedDriver === d.id ? "" : d.id)}
                          style={{
                            background: "none",
                            border: 0,
                            padding: 0,
                            color: "inherit",
                            fontWeight: 700,
                            cursor: "pointer",
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                          }}
                        >
                          <span
                            style={{
                              width: 10,
                              height: 10,
                              borderRadius: 999,
                              background: d.color,
                              display: "inline-block",
                            }}
                          />
                          {d.id} · {d.name} ({d.vehicle_id})
                        </button>
                        <strong>{formatINR(d.earned_paise)}</strong>
                      </div>
                      <small style={{ color: "var(--fleet-muted)" }}>
                        {d.phase.replaceAll("_", " ")} · {d.completed_count}/{d.assigned_count} stops ·{" "}
                        {d.connected ? `Connected (${d.gps_status})` : "Not paired"}
                      </small>
                      {d.error_message && (
                        <small className="fleet-error-text">{d.error_message}</small>
                      )}
                      {snapshot.dispatch.status !== "DRAFT" && d.available && !d.dropped_out && (
                        <div style={{ display: "flex", gap: 6 }}>
                          <button
                            type="button"
                            className="fleet-btn"
                            onClick={() => pairDriver(d.id)}
                          >
                            <QrCode size={13} /> Pair {d.id}
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="fleet-grid-equal">
                <div className="fleet-card">
                  <h2>
                    Shared Parking Reservations ({snapshot.reservations.length})
                    <button type="button" className="fleet-btn" onClick={() => setNav("parking")}>
                      Calendar
                    </button>
                  </h2>
                  {!snapshot.reservations.length ? (
                    <p style={{ color: "var(--fleet-muted)" }}>
                      Optimize and confirm a fleet dispatch to reserve parking bays.
                    </p>
                  ) : (
                    snapshot.reservations.slice(0, 8).map((r) => (
                      <div key={r.id} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0", borderBottom: "1px solid var(--fleet-line)", fontSize: 13 }}>
                        <span>
                          <strong>{r.bay_id}</strong> (L{r.lane_index + 1}) · {r.driver_id}
                        </span>
                        <span>
                          {formatISTTime(r.reserved_start)} – {formatISTTime(r.reserved_end)} ·{" "}
                          <span className="fleet-pill teal">{r.status}</span>
                        </span>
                      </div>
                    ))
                  )}
                </div>

                <div className="fleet-card">
                  <h2>
                    Recent Activity & Alerts
                    <button type="button" className="fleet-btn" onClick={() => setNav("activity")}>
                      All Events
                    </button>
                  </h2>
                  {!snapshot.events.length ? (
                    <p style={{ color: "var(--fleet-muted)" }}>No fleet events yet.</p>
                  ) : (
                    snapshot.events.slice(0, 6).map((ev) => (
                      <div key={ev.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--fleet-line)", fontSize: 13 }}>
                        <div style={{ display: "flex", justifyContent: "space-between" }}>
                          <strong>{ev.message}</strong>
                          <small style={{ color: "var(--fleet-muted)" }}>{formatISTTime(ev.created_at)}</small>
                        </div>
                        {ev.note && <small style={{ color: "var(--fleet-muted)" }}>{ev.note}</small>}
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          )}

          {nav === "drivers" && (
            <DriversPanel
              snapshot={snapshot}
              onRefresh={accept}
              onPairDriver={pairDriver}
              busy={busy}
              setBusy={setBusy}
              notify={notify}
            />
          )}

          {nav === "deliveries" && (
            <DeliveriesPanel
              snapshot={snapshot}
              onRefresh={accept}
              pickedPoint={pickedPoint}
              onRequestMapPick={() => {
                setPickTarget("deliveries");
                setNav("overview");
              }}
              busy={busy}
              setBusy={setBusy}
              notify={notify}
            />
          )}

          {nav === "parking" && (
            <ParkingPanel
              snapshot={snapshot}
              onRefresh={accept}
              pickedPoint={pickedPoint}
              onRequestMapPick={() => {
                setPickTarget("parking");
                setNav("overview");
              }}
              busy={busy}
              setBusy={setBusy}
              notify={notify}
            />
          )}

          {nav === "optimization" && (
            <OptimizationPanel
              snapshot={snapshot}
              onRefresh={accept}
              busy={busy}
              setBusy={setBusy}
              notify={notify}
            />
          )}

          {(nav === "earnings" || nav === "analytics") && (
            <EarningsAnalyticsPanel snapshot={snapshot} mode={nav} />
          )}

          {(nav === "activity" || nav === "settings") && (
            <ActivitySettingsPanel
              key={snapshot.dispatch.id}
              onReset={(next) => {
                accept(next);
                setSelectedDriver("");
                setPairModal(null);
                setPickTarget(null);
                setPickedPoint(null);
                setNav("overview");
                notify("Demo reset. Start with a new fleet or load the demo.");
              }}
              snapshot={snapshot}
              mode={nav}
              onRefresh={accept}
              pickedPoint={pickedPoint}
              onRequestMapPick={() => {
                setPickTarget("settings");
                setNav("overview");
              }}
              busy={busy}
              setBusy={setBusy}
              notify={notify}
            />
          )}
        </main>
      </div>

      {pairModal && (
        <div className="fleet-modal-backdrop" onClick={() => setPairModal(null)}>
          <div
            className="fleet-modal"
            role="dialog"
            aria-label={`Pair ${pairModal.driver_id}`}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h2 style={{ margin: 0 }}>
                <MapPin size={18} style={{ display: "inline", marginRight: 6 }} />
                Pair {pairModal.driver_id} ({pairModal.driver_name}) · {pairModal.vehicle_id}
              </h2>
              <button type="button" className="fleet-btn" onClick={() => setPairModal(null)}>
                <X size={15} />
              </button>
            </div>
            {(() => {
              const baseOrigin = pairModal.origin || (typeof window !== "undefined" ? window.location.origin : "");
              const driverBaseUrl = `${baseOrigin}/driver/live`;
              const qrUrl = `${driverBaseUrl}#live=${pairModal.token}`;
              const isHttps = driverBaseUrl.startsWith("https://");
              return (
                <div style={{ display: "flex", gap: 18, flexWrap: "wrap", alignItems: "center" }}>
                  <div style={{ background: "#fff", padding: 10, borderRadius: 12 }}>
                    <QRCodeSVG value={qrUrl} size={172} marginSize={2} />
                  </div>
                  <div style={{ flex: 1, minWidth: 200 }}>
                    <p style={{ fontSize: 13, color: "var(--fleet-muted)", margin: "0 0 8px" }}>
                      Scan the private driver QR or open <code>/driver/live</code> and enter this 6-digit code:
                    </p>
                    <div
                      data-testid={`pair-code-${pairModal.driver_id}`}
                      style={{
                        fontSize: 32,
                        fontWeight: 800,
                        letterSpacing: 6,
                        fontVariantNumeric: "tabular-nums",
                        marginBottom: 8,
                      }}
                    >
                      {pairModal.code}
                    </div>
                    <p style={{ fontSize: 12, color: "var(--fleet-muted)", margin: "0 0 10px" }}>
                      One-time pairing · expires at {formatISTTime(pairModal.expires)} IST · Does not disconnect other drivers.
                    </p>
                    {!isHttps && (
                      <p style={{ fontSize: 12, color: "var(--fleet-warn)", margin: "0 0 10px" }}>
                        Local preview URL ({driverBaseUrl}). For physical phones, start with -Mobile or use deployed HTTPS.
                      </p>
                    )}
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="fleet-btn"
                        onClick={async () => {
                          try {
                            await navigator.clipboard.writeText(driverBaseUrl);
                            setCopiedLink(true);
                          } catch {}
                        }}
                      >
                        {copiedLink ? "Copied Link" : "Copy Driver URL"}
                      </button>
                      <a
                        className="fleet-btn primary"
                        href={qrUrl}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Open Driver Tab
                      </a>
                    </div>
                  </div>
                </div>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}
