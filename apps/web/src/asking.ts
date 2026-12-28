/** Sends a question, and asks for its progress until there is a result. */

import {
  type Answer,
  isAccepted,
  isAnswer,
  isStopped,
  type Question,
  type State,
  type Stopped,
} from "@niyam/edge/question";
import { useCallback, useEffect, useRef, useState } from "react";

import { send, sleep } from "./requests.ts";
import { GAPS, GIVE_UP_AFTER_SECONDS } from "./service-status.ts";

export type Draft = Omit<Question, "turnstile_token" | "idempotency_key">;

export type Problem =
  | "no_connection"
  | "still_asleep"
  | "bot_check_failed"
  | "asking_is_off"
  | "too_many_requests"
  | "lost"
  | "unexpected";

export type Asking =
  | { kind: "idle" }
  | { kind: "sending"; isWaking: boolean }
  | { kind: "progress"; state: State }
  | { kind: "answer"; answer: Answer }
  | { kind: "stopped"; stop: Stopped["stop"]; draft: Draft }
  | { kind: "problem"; problem: Problem };

/** The Worker allows 30 requests in a minute, so 2 seconds would be too fast. */
const POLL_SECONDS = 3;
const SLOW_POLL_SECONDS = 6;
const SLOW_AFTER_SECONDS = 30;
/** The Worker counts again from zero after this. */
const LIMIT_PERIOD_SECONDS = 60;
/** The API gives up on an answer after 3 minutes, and then says so. */
const LOST_AFTER_SECONDS = 240;
const FINAL: readonly State[] = ["answered", "refused", "failed", "limit_reached"];

/** Return what is happening, and a function that asks. */
export function useAsking(): [Asking, (draft: Draft, token: string) => Promise<void>] {
  const [asking, setAsking] = useState<Asking>({ kind: "idle" });
  const running = useRef<AbortController>(undefined);
  /** The key of a question that may have arrived although we never heard back. */
  const unsure = useRef<{ draft: string; key: string }>(undefined);

  useEffect(
    () => () => {
      running.current?.abort();
    },
    [],
  );

  const ask = useCallback(async (draft: Draft, token: string) => {
    running.current?.abort();
    const stop = new AbortController();
    running.current = stop;
    const report = (next: Asking) => {
      if (!stop.signal.aborted) setAsking(next);
    };
    // The same key again means that one question can't count twice.
    const same = JSON.stringify(draft);
    const key = unsure.current?.draft === same ? unsure.current.key : crypto.randomUUID();
    unsure.current = { draft: same, key };

    const question = { ...draft, turnstile_token: token, idempotency_key: key };
    const result = await post(question, draft, report, stop.signal);
    if (stop.signal.aborted) return;
    if (typeof result === "string") {
      unsure.current = undefined;
      report(await follow(result, report, stop.signal));
      return;
    }
    const isUnsure = result.kind === "problem" && UNSURE.includes(result.problem);
    if (!isUnsure) unsure.current = undefined;
    report(result);
  }, []);
  return [asking, ask];
}

const UNSURE: readonly Problem[] = ["no_connection", "still_asleep", "unexpected"];

/** Send the question, again and again while the API wakes up. Return the answer's ID. */
async function post(
  question: Question,
  draft: Draft,
  report: (asking: Asking) => void,
  stop: AbortSignal,
): Promise<string | Asking> {
  const started = performance.now();
  report({ kind: "sending", isWaking: false });
  for (const gap of [...GAPS, Infinity]) {
    const { status, body, code } = await send("/api/v1/questions", stop, question);
    if (status === 202 && isAccepted(body)) return body.answer_id;
    if (status === 422 && isStopped(body)) return { kind: "stopped", stop: body.stop, draft };
    if (code !== "waking") return { kind: "problem", problem: problemOf(status, code) };
    const nextTry = (performance.now() - started) / 1000 + gap;
    if (stop.aborted || nextTry > GIVE_UP_AFTER_SECONDS) break;
    report({ kind: "sending", isWaking: true });
    await sleep(gap);
  }
  return { kind: "problem", problem: "still_asleep" };
}

function problemOf(status: number, code: string | undefined): Problem {
  if (status === 0) return "no_connection";
  switch (code) {
    case "bot_check_failed":
    case "asking_is_off":
    case "too_many_requests":
      return code;
    default:
      return "unexpected";
  }
}

/** Ask for the progress until the state is final. A failed request is only tried again. */
async function follow(
  answerId: string,
  report: (asking: Asking) => void,
  stop: AbortSignal,
): Promise<Asking> {
  const started = performance.now();
  report({ kind: "progress", state: "queued" });
  for (;;) {
    const waited = (performance.now() - started) / 1000;
    if (stop.aborted || waited > LOST_AFTER_SECONDS) return { kind: "problem", problem: "lost" };
    const { status, body } = await send(`/api/v1/answers/${answerId}`, stop);
    if (status === 200 && isAnswer(body)) {
      if (FINAL.includes(body.state)) return { kind: "answer", answer: body };
      report({ kind: "progress", state: body.state });
    }
    if (status === 404) return { kind: "problem", problem: "lost" };
    if (status === 429) await sleep(LIMIT_PERIOD_SECONDS);
    else await sleep(waited < SLOW_AFTER_SECONDS ? POLL_SECONDS : SLOW_POLL_SECONDS);
  }
}
