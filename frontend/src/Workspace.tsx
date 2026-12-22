"use client";
import { ReactNode, useState } from "react";
import { DisplayTools, useAppearance } from "./DisplayTools";
import FleetDashboard from "./fleet/FleetDashboard";
import Historical from "./Historical";
import { mapsKey } from "./LiveMap";
import "./workspace.css";

export default function Workspace({ children }: { children: ReactNode }) {
  const [mode, choose] = useState(mapsKey ? "Live Operations" : "Simulation");
  const appearance = useAppearance();
  return (
    <>
      <div className="modes">
        <strong>ParkRoute</strong>
        <select
          aria-label="Operational mode"
          value={mode}
          onChange={(e) => choose(e.target.value)}
        >
          {["Live Operations", "Historical Research", "Simulation"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <span>
          {mode === "Simulation"
            ? "Simulated dispatch"
            : mode === "Live Operations"
              ? "Multi-driver fleet dispatch"
              : "Amazon · Research Lab"}
        </span>
        {mode !== "Simulation" && (
          <div style={{ marginLeft: "auto" }}>
            <DisplayTools {...appearance} />
          </div>
        )}
      </div>
      {mode === "Simulation" ? (
        children
      ) : mode === "Live Operations" ? (
        <FleetDashboard />
      ) : (
        <div id="ops">
          <Historical />
        </div>
      )}
    </>
  );
}
