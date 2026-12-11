import { useEffect, useRef, useState } from "react";
import { getHealth } from "../api/client";
import type { HealthConnectionState, HealthResponse } from "../types/audit";

export interface HealthState {
  connectionState: HealthConnectionState;
  data: HealthResponse | null;
  lastCheckedAt: string | null;
  stale: boolean;
  error: string | null;
}

export function useHealth(pollIntervalMs = 8000): HealthState {
  const [state, setState] = useState<HealthState>({
    connectionState: "CONNECTING",
    data: null,
    lastCheckedAt: null,
    stale: false,
    error: null,
  });

  const inFlightRef = useRef(false);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    async function poll() {
      if (inFlightRef.current || !active) return;
      inFlightRef.current = true;
      try {
        const res = await getHealth(controller.signal);
        if (!active) return;
        const degraded = !res.ledger.available || !res.checkpoint_store.available || !res.docker.available;
        setState({
          connectionState: degraded ? "DEGRADED" : "ONLINE",
          data: res,
          lastCheckedAt: new Date().toISOString(),
          stale: false,
          error: null,
        });
      } catch (err) {
        if (!active || (err instanceof DOMException && err.name === "AbortError")) return;
        const msg = err instanceof Error ? err.message : "Health check failed.";
        setState((prev) => ({
          connectionState: "OFFLINE",
          data: prev.data,
          lastCheckedAt: prev.lastCheckedAt,
          stale: prev.data !== null,
          error: msg,
        }));
      } finally {
        inFlightRef.current = false;
      }
    }

    void poll();
    const timer = window.setInterval(() => {
      void poll();
    }, pollIntervalMs);

    return () => {
      active = false;
      controller.abort();
      window.clearInterval(timer);
    };
  }, [pollIntervalMs]);

  return state;
}
