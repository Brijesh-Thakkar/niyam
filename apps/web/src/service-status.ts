/** Finds out whether the API works, and waits for it if it is asleep. */

import { parseMeta } from "@niyam/edge/meta";
import { useCallback, useEffect, useState } from "react";

export type ServiceStatus =
  | { kind: "checking" }
  | { kind: "waking" }
  | { kind: "working"; todayIst: string }
  | { kind: "unavailable" };

const GIVE_UP_AFTER_SECONDS = 90;
/** Seconds to wait between tries. They add up to 90, for a Worker that answers at once. */
const GAPS = [2, 3, 5, 8, 12, 15, 20, 25];
/** The Worker gives up on the API after 10 seconds, so it always answers before this. */
const REQUEST_TIMEOUT_SECONDS = 15;

/** Return the status, and a function that starts again. */
export function useServiceStatus(): [ServiceStatus, () => void] {
  const [status, setStatus] = useState<ServiceStatus>({ kind: "checking" });
  const [round, setRound] = useState(0);

  useEffect(() => {
    const stop = new AbortController();
    void watch(setStatus, stop.signal);
    return () => {
      stop.abort();
    };
  }, [round]);

  const tryAgain = useCallback(() => {
    setStatus({ kind: "checking" });
    setRound((previous) => previous + 1);
  }, []);
  return [status, tryAgain];
}

/** Report each status until it is final, or until `stop` is aborted. */
async function watch(report: (status: ServiceStatus) => void, stop: AbortSignal): Promise<void> {
  const started = performance.now();
  for (const gap of [...GAPS, Infinity]) {
    const status = await ask(stop);
    if (stop.aborted) return;
    const nextTry = (performance.now() - started) / 1000 + gap;
    if (status.kind !== "waking" || nextTry > GIVE_UP_AFTER_SECONDS) {
      report(status.kind === "waking" ? { kind: "unavailable" } : status);
      return;
    }
    report(status);
    await sleep(gap);
  }
}

/** Ask once. */
async function ask(stop: AbortSignal): Promise<ServiceStatus> {
  const timeout = new AbortController();
  const timer = setTimeout(() => {
    timeout.abort();
  }, REQUEST_TIMEOUT_SECONDS * 1000);
  try {
    stop.throwIfAborted();
    const response = await fetch("/api/v1/meta", {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.any([stop, timeout.signal]),
    });
    const body: unknown = await response.json();
    if (response.status === 503 && isWaking(body)) return { kind: "waking" };
    const meta = response.status === 200 ? parseMeta(body) : undefined;
    return meta ? { kind: "working", todayIst: meta.today_ist } : { kind: "unavailable" };
  } catch {
    // No connection, no answer in time, or an answer that isn't JSON.
    return { kind: "unavailable" };
  } finally {
    clearTimeout(timer);
  }
}

function isWaking(body: unknown): boolean {
  const { error } = (body ?? {}) as { error?: { code?: unknown } | null };
  return error?.code === "waking";
}

function sleep(seconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, seconds * 1000));
}
