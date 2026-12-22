/** Calls the API with a signed request, and trusts nothing in its response. */

import { type Meta, parseMeta } from "./meta.ts";
import type { Settings } from "./settings.ts";
import { newNonce, signedHeaders } from "./signing.ts";

const MAX_RESPONSE_BYTES = 64 * 1024;

export interface Dependencies {
  fetch: (request: Request) => Promise<Response>;
  /** The time now, in milliseconds. */
  now: () => number;
  timeoutMs: number;
}

/** `reason` is for the log only. `requestId` is the API's, if it sent one. */
export type ApiResult =
  | { kind: "ok"; meta: Meta; requestId: string | undefined }
  | { kind: "waking" | "bad_response"; reason: string; requestId: string | undefined };

/** Ask the API for its meta. This is one attempt, with its own nonce and timestamp. */
export async function fetchMeta(
  settings: Settings,
  clientIp: string,
  path: string,
  { fetch, now, timeoutMs }: Dependencies,
): Promise<ApiResult> {
  const timeout = new AbortController();
  const timedOut = new Promise<ApiResult>((resolve) => {
    timeout.signal.addEventListener("abort", () => {
      resolve({ kind: "waking", reason: "timeout", requestId: undefined });
    });
  });
  const timer = setTimeout(() => {
    timeout.abort();
  }, timeoutMs);

  const attempt = async (): Promise<ApiResult> => {
    const parts = { method: "GET", path, query: "", body: new Uint8Array() };
    const stamp = { clientIp, timestamp: Math.floor(now() / 1000), nonce: newNonce() };
    const headers = await signedHeaders(settings.signingKey, parts, stamp);
    try {
      // Built from scratch, so nothing the visitor sent can be in it.
      const request = new Request(settings.apiOrigin + path, {
        method: parts.method,
        headers: { ...headers, Accept: "application/json" },
        redirect: "manual",
        signal: timeout.signal,
      });
      return await readMeta(await fetch(request));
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

async function readMeta(response: Response): Promise<ApiResult> {
  const header = response.headers.get("x-request-id");
  const requestId = header !== null && /^[0-9a-f]{32}$/.test(header) ? header : undefined;
  const refuse = async (kind: "waking" | "bad_response", reason: string): Promise<ApiResult> => {
    await response.body?.cancel();
    return { kind, reason, requestId };
  };

  if ([502, 503, 504].includes(response.status)) {
    return refuse("waking", `status_${response.status}`);
  }
  if (response.status !== 200) return refuse("bad_response", `status_${response.status}`);
  const contentType = response.headers.get("Content-Type") ?? "";
  if (!/^application\/json(?:\s*;|$)/i.test(contentType)) return refuse("bad_response", "not_json");

  const body = await readLimited(response);
  if (body === undefined) return { kind: "bad_response", reason: "too_large", requestId };
  let value: unknown;
  try {
    value = JSON.parse(body);
  } catch {
    return { kind: "bad_response", reason: "not_json", requestId };
  }
  const meta = parseMeta(value);
  return meta
    ? { kind: "ok", meta, requestId }
    : { kind: "bad_response", reason: "unexpected_fields", requestId };
}

/** Read the body as text, or return undefined as soon as it is known to be too large. */
async function readLimited(response: Response): Promise<string | undefined> {
  const decoder = new TextDecoder();
  let text = "";
  let size = 0;
  const body: ReadableStream<Uint8Array> | null = response.body;
  for await (const chunk of body ?? []) {
    size += chunk.byteLength;
    // Leaving the loop also cancels the rest of the body.
    if (size > MAX_RESPONSE_BYTES) return undefined;
    text += decoder.decode(chunk, { stream: true });
  }
  return text + decoder.decode();
}
