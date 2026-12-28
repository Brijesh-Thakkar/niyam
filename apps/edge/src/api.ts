/** Calls the API with a signed request, and trusts nothing in its response. */

import { isJson, parseJson, readLimited } from "./body.ts";
import { isMeta, type Meta } from "./meta.ts";
import {
  type Accepted,
  type Answer,
  isAccepted,
  isAnswer,
  isStopped,
  type Question,
  type Stopped,
} from "./question.ts";
import type { Settings } from "./settings.ts";
import { type Check, fields, matching, oneOf, text } from "./shape.ts";
import { newNonce, signedHeaders } from "./signing.ts";

const KB = 1024;

export interface Dependencies {
  fetch: (request: Request) => Promise<Response>;
  /** The time now, in milliseconds. */
  now: () => number;
  timeoutMs: number;
}

/** The refusals that the page explains. Any other error of the API is a fault. */
const REFUSALS = {
  403: "bot_check_failed",
  404: "not_found",
  409: "key_reused",
} as const;

export type Refusal = (typeof REFUSALS)[keyof typeof REFUSALS] | "unavailable" | "asking_is_off";

/** `reason` is for the log only. `requestId` is the API's, if it sent one. */
export type ApiResult<T> =
  | { kind: "ok"; status: number; body: T; requestId: string | undefined }
  | { kind: "refused"; code: Refusal; requestId: string | undefined }
  | { kind: "waking" | "bad_response"; reason: string; requestId: string | undefined };

/** One request that the Worker may send, and the only answers that it accepts. */
interface Call<T> {
  method: "GET" | "POST";
  path: string;
  body?: string;
  most: number;
  accepts: Partial<Record<number, Check<T>>>;
  refusals: readonly (keyof typeof REFUSALS)[];
}

export const askMeta: Call<Meta> = {
  method: "GET",
  path: "/api/v1/meta",
  most: 64 * KB,
  accepts: { 200: isMeta },
  refusals: [],
};

export function askQuestion(question: Question): Call<Accepted | Stopped> {
  return {
    method: "POST",
    path: "/api/v1/questions",
    // Written again from the checked fields, so nothing else the visitor sent can be in it.
    body: JSON.stringify(question),
    most: 64 * KB,
    accepts: { 202: isAccepted, 422: isStopped },
    refusals: [403, 409],
  };
}

export function askAnswer(answerId: string): Call<Answer> {
  return {
    method: "GET",
    path: `/api/v1/answers/${answerId}`,
    // The longest paragraphs have tens of thousands of characters.
    most: 1024 * KB,
    accepts: { 200: isAnswer },
    refusals: [404],
  };
}

/** Send one request. This is one attempt, with its own nonce and timestamp. */
export async function callApi<T>(
  call: Call<T>,
  settings: Settings,
  clientIp: string,
  { fetch, now, timeoutMs }: Dependencies,
): Promise<ApiResult<T>> {
  const timeout = new AbortController();
  const timedOut = new Promise<ApiResult<T>>((resolve) => {
    timeout.signal.addEventListener("abort", () => {
      resolve({ kind: "waking", reason: "timeout", requestId: undefined });
    });
  });
  const timer = setTimeout(() => {
    timeout.abort();
  }, timeoutMs);

  const attempt = async (): Promise<ApiResult<T>> => {
    const { method, path } = call;
    const body = new TextEncoder().encode(call.body ?? "");
    const stamp = { clientIp, timestamp: Math.floor(now() / 1000), nonce: newNonce() };
    const headers = await signedHeaders(
      settings.signingKey,
      { method, path, query: "", body },
      stamp,
    );
    try {
      // Built from scratch, so nothing the visitor sent can be in it.
      const request = new Request(settings.apiOrigin + path, {
        method,
        headers: {
          ...headers,
          Accept: "application/json",
          ...(call.body === undefined ? {} : { "Content-Type": "application/json" }),
        },
        ...(call.body === undefined ? {} : { body }),
        redirect: "manual",
        signal: timeout.signal,
      });
      return await read(call, await fetch(request));
    } catch {
      return { kind: "waking", reason: "network", requestId: undefined };
    }
  };

  try {
    // The race also covers a response that starts and then stops arriving.
    return await Promise.race([timedOut, attempt()]);
  } finally {
    clearTimeout(timer);
  }
}

async function read<T>(call: Call<T>, response: Response): Promise<ApiResult<T>> {
  const header = response.headers.get("x-request-id");
  const requestId = header !== null && /^[0-9a-f]{32}$/.test(header) ? header : undefined;
  const { status } = response;
  const refuse = async (kind: "waking" | "bad_response", reason: string): Promise<ApiResult<T>> => {
    await response.body?.cancel();
    return { kind, reason, requestId };
  };

  if (status === 503 && isJson(response)) {
    // Render sends a page of its own while it wakes the API. Only the API sends these errors.
    const value = parseJson(await readLimited(response, call.most));
    return isUnavailable(value)
      ? { kind: "refused", code: value.error.code, requestId }
      : { kind: "waking", reason: "status_503", requestId };
  }
  if ([502, 503, 504].includes(status)) return refuse("waking", `status_${status}`);

  const check = call.accepts[status];
  const refusal = call.refusals.find((one) => one === status);
  if (!check && !refusal) return refuse("bad_response", `status_${status}`);
  if (!isJson(response)) return refuse("bad_response", "not_json");

  const body = await readLimited(response, call.most);
  if (body === undefined) return { kind: "bad_response", reason: "too_large", requestId };
  const value = parseJson(body);
  if (value === undefined) return { kind: "bad_response", reason: "not_json", requestId };
  if (check?.(value)) return { kind: "ok", status, body: value, requestId };
  if (refusal && isError(REFUSALS[refusal])(value)) {
    return { kind: "refused", code: REFUSALS[refusal], requestId };
  }
  return { kind: "bad_response", reason: "unexpected_fields", requestId };
}

/** Check for exactly the error that the API itself sends. See niyam_api/errors.py. */
function isError<const T extends string>(...codes: T[]) {
  return fields<{ error: { code: T; message: string; request_id: string } }>({
    error: fields<{ code: T; message: string; request_id: string }>({
      code: oneOf(...codes),
      message: text(200),
      request_id: matching(/^[0-9a-f]{32}$/),
    }),
  });
}

const isUnavailable = isError("unavailable", "asking_is_off");
