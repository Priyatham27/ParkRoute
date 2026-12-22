"use client";
import { useCallback, useEffect, useState } from "react";
import { call } from "../types";
import { FleetSnapshot } from "./types";

export function useFleet() {
  const [snapshot, setSnapshot] = useState<FleetSnapshot | null>(null);
  const [offline, setOffline] = useState("");
  const [lastSync, setLastSync] = useState<number>(0);

  const accept = useCallback((next: FleetSnapshot) => {
    setSnapshot((prev) =>
      !prev || prev.state_version <= next.state_version ? next : prev,
    );
    setLastSync(Date.now() / 1000);
    setOffline("");
  }, []);

  const version = snapshot?.state_version ?? -1;

  const refresh = useCallback(async () => {
    try {
      const data = await call("admin/fleet?since=-1");
      if (data?.dispatch) accept(data);
    } catch {
      setOffline("Backend unreachable · preserving last known state. Retrying…");
    }
  }, [accept]);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const data = await call("admin/fleet?since=" + version);
        if (cancelled) return;
        if (data?.dispatch) {
          accept(data);
        } else {
          setLastSync(Date.now() / 1000);
          setOffline("");
        }
      } catch {
        if (!cancelled) {
          setOffline("Backend unreachable · preserving last known state. Retrying…");
        }
      }
      if (!cancelled) {
        timer = setTimeout(poll, 1200);
      }
    }
    timer = setTimeout(poll, version < 0 ? 0 : 1200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [version, accept]);

  return { snapshot, accept, offline, lastSync, refresh };
}
