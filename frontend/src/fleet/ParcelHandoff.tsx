"use client";

import { useEffect, useState } from "react";
import { call } from "../types";
import {
  FleetDelivery,
  FleetDriver,
  FleetSnapshot,
  formatDuration,
  formatISTTime,
} from "./types";

type Proposal = {
  proposal_id: string;
  expires_at: number;
  partial_feasible: boolean;
  remaining: string[];
  recipients: {
    driver_id: string;
    stop_ids: string[];
    remaining_kg: number;
    work_seconds: number;
    drive_delta_seconds: number;
  }[];
};

export function useExpired(expires?: number) {
  const [elapsed, setElapsed] = useState<number>();
  useEffect(() => {
    if (!expires) return;
    const timer = setTimeout(
      () => setElapsed(expires),
      Math.max(0, expires * 1000 - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [expires]);
  return expires !== undefined && elapsed === expires;
}

export function ParcelHandoff({
  driver,
  held,
  busy,
  setBusy,
  onRefresh,
  notify,
}: {
  driver: FleetDriver;
  held: FleetDelivery[];
  busy: boolean;
  setBusy: (value: boolean) => void;
  onRefresh: (snapshot: FleetSnapshot) => void;
  notify: (message: string, error?: boolean) => void;
}) {
  const [proposal, setProposal] = useState<Proposal>();
  const [recovered, setRecovered] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState("");
  const expired = useExpired(proposal?.expires_at);
  const interrupted = held.filter((o) => o.status === "IN_PROGRESS");
  const path = "admin/fleet/drivers/" + driver.id + "/handoff";

  async function submit(confirm: boolean) {
    setBusy(true);
    setError("");
    setAccepted(false);
    try {
      if (confirm && proposal) {
        const next = await call(path, {
          proposal_id: proposal.proposal_id,
          confirm_proposal: true,
          recover_in_progress: recovered,
          allow_partial: proposal.partial_feasible,
        });
        onRefresh(next);
        setProposal(undefined);
        setRecovered(false);
        notify("Transferred the reviewed stops from " + driver.id + ".");
      } else {
        setProposal(
          await call(path + "/propose", { recover_in_progress: recovered }),
        );
      }
    } catch (e) {
      setError((e as Error).message);
      setProposal(undefined);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="fleet-handoff"
      aria-label={"Parcel handoff for " + driver.id}
    >
      <strong>Parcel handoff · {held.length} stops</strong>
      {interrupted.length > 0 && (
        <label className="fleet-check">
          <input
            type="checkbox"
            checked={recovered}
            disabled={busy}
            onChange={(e) => {
              setRecovered(e.target.checked);
              setProposal(undefined);
              setError("");
            }}
          />
          I recovered the interrupted parcels for{" "}
          {interrupted.map((o) => o.delivery_id).join(", ")}. Include them in
          the review.
        </label>
      )}
      <button
        className="fleet-btn"
        type="button"
        disabled={busy || (!recovered && interrupted.length === held.length)}
        onClick={() => submit(false)}
      >
        Review handoff
      </button>
      {error && (
        <span role="alert" className="fleet-error-text">
          {error}
        </span>
      )}
      {expired && (
        <span role="alert">
          This proposal expired. Review the handoff again.
        </span>
      )}
      {proposal && !expired && (
        <>
          <small>Confirm before {formatISTTime(proposal.expires_at)} IST</small>
          {proposal.recipients.map((r) => (
            <div key={r.driver_id} data-recipient={r.driver_id}>
              <strong>
                {r.driver_id} ← {r.stop_ids.join(", ")}
              </strong>
              <div>
                {r.remaining_kg} kg free after transfer ·{" "}
                {formatDuration(r.work_seconds)} planned work
              </div>
              <small>
                Change in planned driving time{" "}
                {r.drive_delta_seconds < 0 ? "−" : "+"}
                {formatDuration(Math.abs(r.drive_delta_seconds))}
              </small>
            </div>
          ))}
          {proposal.remaining.length > 0 && (
            <strong>
              Staying with {driver.id} · {proposal.remaining.join(", ")}
            </strong>
          )}
          <label className="fleet-check">
            <input
              type="checkbox"
              disabled={busy}
              checked={accepted}
              onChange={(e) => setAccepted(e.target.checked)}
            />
            I verified physical transfer of the listed parcels to the drivers
            shown.
          </label>
          <button
            className="fleet-btn primary"
            type="button"
            disabled={busy || !accepted}
            onClick={() => submit(true)}
          >
            {proposal.partial_feasible
              ? "Confirm partial handoff"
              : "Confirm parcel handoff"}
          </button>
        </>
      )}
    </section>
  );
}
