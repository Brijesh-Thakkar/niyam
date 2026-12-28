/**
 * Checks a Turnstile token with Cloudflare before the API sees a question (SEC-27).
 *
 * https://developers.cloudflare.com/turnstile/get-started/server-side-validation/
 */

import { readJson } from "./body.ts";
import { type Question, TURNSTILE_ACTION } from "./question.ts";
import type { Turnstile } from "./settings.ts";

export type BotCheck = "passed" | "refused" | "failed";

/** Ask Cloudflare once. Anything but a clear yes for this site and this action is a no. */
export async function checkToken(
  turnstile: Turnstile,
  { turnstile_token: token, idempotency_key: key }: Question,
  clientIp: string,
  hostname: string,
  fetch: (request: Request) => Promise<Response>,
  timeoutMs: number,
): Promise<BotCheck> {
  const verify = async (signal: AbortSignal): Promise<unknown> => {
    const response = await fetch(
      new Request(turnstile.verifyUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          secret: turnstile.secret,
          response: token,
          remoteip: clientIp,
          // The page may send one question again while the API wakes up. With the same value,
          // Cloudflare gives the same result again and doesn't call the token used.
          idempotency_key: await uuidFrom(`${key} ${token}`),
        }),
        redirect: "manual",
        signal,
      }),
    );
    return readJson(response, 64 * 1024);
  };

  const timeout = new AbortController();
  // The race also covers an answer that starts and then stops arriving.
  const timedOut = new Promise<undefined>((resolve) => {
    timeout.signal.addEventListener("abort", () => {
      resolve(undefined);
    });
  });
  const timer = setTimeout(() => {
    timeout.abort();
  }, timeoutMs);
  let reply: unknown;
  try {
    reply = await Promise.race([timedOut, verify(timeout.signal)]);
  } catch {
    return "failed";
  } finally {
    clearTimeout(timer);
  }
  if (typeof reply !== "object" || reply === null) return "failed";
  const result = reply as { success?: unknown; hostname?: unknown; action?: unknown };
  if (result.success !== true) return "refused";
  // Cloudflare's own test keys always answer with a hostname of theirs. They only work locally.
  if (turnstile.isTest) return "passed";
  return result.hostname === hostname && result.action === TURNSTILE_ACTION ? "passed" : "refused";
}

/** Make a UUID that is always the same for the same text. */
async function uuidFrom(text: string): Promise<string> {
  const hash = new Uint8Array(
    await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)),
  );
  const hex = hash.toHex();
  const variant = "89ab"[(hash[8] ?? 0) % 4] ?? "8";
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    `4${hex.slice(13, 16)}`,
    `${variant}${hex.slice(17, 20)}`,
    hex.slice(20, 32),
  ].join("-");
}
