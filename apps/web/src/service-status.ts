/** Finds out whether the API works, and waits for it if it is asleep. */

import { isSiteMeta, type SiteMeta } from "@niyam/edge/meta";
import { useCallback, useEffect, useState } from "react";

import { send, sleep } from "./requests.ts";

export type ServiceStatus =
  | { kind: "checking" }
  | { kind: "waking" }
  | { kind: "working"; meta: SiteMeta }
  | { kind: "unavailable" };

export const GIVE_UP_AFTER_SECONDS = 90;
/** Seconds to wait between tries. They add up to 90, for a Worker that answers at once. */
export const GAPS = [2, 3, 5, 8, 12, 15, 20, 25];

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
  const { status, body, code } = await send("/api/v1/meta", stop);
  if (status === 503 && code === "waking") return { kind: "waking" };
  return status === 200 && isSiteMeta(body)
    ? { kind: "working", meta: body }
    : { kind: "unavailable" };
}
