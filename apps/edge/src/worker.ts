/** The edge Worker: it answers /api/* itself, or signs and forwards the three routes it knows. */

import {
  type ApiResult,
  askAnswer,
  askMeta,
  askQuestion,
  callApi,
  type Dependencies,
} from "./api.ts";
import { isJson, readJson } from "./body.ts";
import type { Meta, SiteMeta } from "./meta.ts";
import { isQuestion } from "./question.ts";
import { SECURITY_HEADERS } from "./security-headers.ts";
import { type Env, loadSettings, type Settings, SettingsError } from "./settings.ts";
import { checkToken } from "./turnstile.ts";

const META_PATH = "/api/v1/meta";
const QUESTIONS_PATH = "/api/v1/questions";
const ANSWER_PATH = /^\/api\/v1\/answers\/(ans_[0-9a-f]{32})$/;
/** The same as MAX_BODY_BYTES in the API. */
const MOST_BODY_BYTES = 8 * 1024;
const TIMEOUT_MS = 10_000;
const RETRY_AFTER_SECONDS = "5";
/** The period of the rate limit in wrangler.jsonc. After it, a visitor is under the limit again. */
const LIMIT_PERIOD_SECONDS = "60";
/** An IPv6 address written in full, with an IPv4 address at its end. */
const MAX_ADDRESS_LENGTH = 45;

/** The text is fixed, so an error can't leak anything (SEC-18). */
const ERRORS = {
  bad_request: [400, "The request is not valid."],
  bot_check_failed: [403, "The check against bots must be done again."],
  not_found: [404, "Nothing was found at this address."],
  method_not_allowed: [405, "This address does not accept this method."],
  key_reused: [409, "This key belongs to another question."],
  too_many_requests: [429, "There were too many requests from this address."],
  bad_gateway: [502, "The service gave an answer that could not be used."],
  waking: [503, "The service is waking up. This can take about a minute."],
  unavailable: [503, "The service is not available right now."],
  asking_is_off: [503, "Questions can't be asked right now."],
} as const;

/** Build the Worker's handler. Tests pass their own API and clock. */
export function createHandler(dependencies: Dependencies) {
  return async (request: Request, env: Env): Promise<Response> => {
    const requestId = crypto.randomUUID().replaceAll("-", "");

    // Static files are served before the Worker runs, so anything else outside /api/ is unknown.
    const { pathname } = new URL(request.url);
    const isQuestions = request.method === "POST" && pathname === QUESTIONS_PATH;
    if (request.method !== "GET" && !isQuestions) {
      const allowed = pathname === QUESTIONS_PATH ? "POST" : "GET";
      return failure("method_not_allowed", requestId, { Allow: allowed });
    }
    const answerId = ANSWER_PATH.exec(pathname)?.[1];
    if (!isQuestions && pathname !== META_PATH && answerId === undefined) {
      return failure("not_found", requestId);
    }
    if (request.url.includes("?")) return failure("bad_request", requestId);

    let settings: Settings;
    try {
      settings = loadSettings(env);
    } catch (error) {
      if (!(error instanceof SettingsError)) throw error;
      log(error.message, requestId);
      return failure("unavailable", requestId);
    }

    const clientIp = clientAddress(request, settings);
    if (clientIp === undefined) {
      log("client_ip_missing", requestId);
      return failure("bad_request", requestId);
    }

    const refusal = await checkRateLimit(env, settings, clientIp);
    if (refusal !== undefined) {
      log(refusal, requestId);
      return refusal === "rate_limited"
        ? failure("too_many_requests", requestId, { "Retry-After": LIMIT_PERIOD_SECONDS })
        : failure("unavailable", requestId);
    }

    if (isQuestions) return ask(request, settings, clientIp, requestId, dependencies);
    if (answerId !== undefined) {
      const result = await callApi(askAnswer(answerId), settings, clientIp, dependencies);
      return respond(result, requestId);
    }
    const result = await callApi(askMeta, settings, clientIp, dependencies);
    if (result.kind === "ok" && result.body.is_demo && !settings.isLocal) {
      // Invented rules must never look like real ones, whatever the API says.
      log("demo_rules", requestId);
      return failure("bad_gateway", requestId);
    }
    if (typeof settings.turnstile === "string") log(settings.turnstile, requestId);
    return respond(result, requestId, (meta) => siteMeta(meta, settings));
  };
}

/** Check the shape of a question, then the token, and only then ask the API. */
async function ask(
  request: Request,
  settings: Settings,
  clientIp: string,
  requestId: string,
  dependencies: Dependencies,
): Promise<Response> {
  // Refused before anything is read, so a missing secret can't let anyone through.
  const { turnstile } = settings;
  if (typeof turnstile === "string") {
    log(turnstile, requestId);
    return failure("asking_is_off", requestId);
  }
  const question = isJson(request) ? await readJson(request, MOST_BODY_BYTES) : undefined;
  if (!isQuestion(question)) return failure("bad_request", requestId);

  const { hostname } = new URL(request.url);
  const { fetch, timeoutMs } = dependencies;
  const checked = await checkToken(turnstile, question, clientIp, hostname, fetch, timeoutMs);
  if (checked !== "passed") {
    log(`bot_check_${checked}`, requestId);
    return failure(checked === "refused" ? "bot_check_failed" : "unavailable", requestId);
  }
  // Cloudflare's test token is the same every time, and the API takes each one only once.
  const token = turnstile.isTest
    ? `${question.turnstile_token.slice(0, 1_000)}.${question.idempotency_key}`
    : question.turnstile_token;
  const call = askQuestion({ ...question, turnstile_token: token });
  return respond(await callApi(call, settings, clientIp, dependencies), requestId);
}

/** Add the site key, which isn't a secret. Without it the page takes no questions. */
function siteMeta(meta: Meta, { turnstile }: Settings): SiteMeta {
  const siteKey = typeof turnstile === "string" ? null : turnstile.siteKey;
  return {
    ...meta,
    takes_questions: meta.takes_questions && siteKey !== null,
    turnstile_site_key: siteKey,
  };
}

/**
 * Return why this visitor must not reach the API, or `undefined` if they may.
 *
 * This is only a rough first filter. Cloudflare counts separately in each of its locations, and
 * not exactly. The exact limits are in the API's database (SEC-26).
 */
async function checkRateLimit(
  env: Env,
  settings: Settings,
  clientIp: string,
): Promise<"rate_limited" | "rate_limit_missing" | "rate_limit_failed" | undefined> {
  if (!env.VISITOR_LIMIT) return settings.isLocal ? undefined : "rate_limit_missing";
  try {
    const { success } = await env.VISITOR_LIMIT.limit({ key: clientIp });
    return success ? undefined : "rate_limited";
  } catch {
    return "rate_limit_failed";
  }
}

/** The address Cloudflare saw. A visitor can't set this header: Cloudflare replaces it. */
function clientAddress(request: Request, settings: Settings): string | undefined {
  const address = request.headers.get("CF-Connecting-IP");
  if (!address) return settings.isLocal ? "127.0.0.1" : undefined;
  return looksLikeAddress(address) ? address : undefined;
}

/**
 * Refuse what is clearly not an IP address. The API makes the final decision.
 * Each pattern can match a text in only one way, so a hostile value can't make it slow.
 */
function looksLikeAddress(text: string): boolean {
  if (text.length > MAX_ADDRESS_LENGTH) return false;
  if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(text)) return true;
  // IPv6 has at least two colons, and can end with an IPv4 address.
  return /^[0-9a-f:.]+$/i.test(text) && text.split(":").length > 2;
}

function respond<T>(
  result: ApiResult<T>,
  ownRequestId: string,
  change: (body: T) => unknown = (body) => body,
): Response {
  const requestId = result.requestId ?? ownRequestId;
  switch (result.kind) {
    case "ok":
      return json(change(result.body), result.status, requestId);
    case "refused":
      log(`api_${result.code}`, requestId);
      return failure(result.code, requestId);
    case "waking":
      log(result.reason, requestId);
      return failure("waking", requestId, { "Retry-After": RETRY_AFTER_SECONDS });
    case "bad_response":
      log(result.reason, requestId);
      return failure("bad_gateway", requestId);
  }
}

function failure(
  code: keyof typeof ERRORS,
  requestId: string,
  headers: Record<string, string> = {},
): Response {
  const [status, message] = ERRORS[code];
  return json({ error: { code, message, request_id: requestId } }, status, requestId, headers);
}

function json(
  body: unknown,
  status: number,
  requestId: string,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...SECURITY_HEADERS,
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      "x-request-id": requestId,
      ...headers,
    },
  });
}

/** Only fixed words and our own ID: never a header, an address or the text of an error (OPS-02). */
function log(reason: string, requestId: string): void {
  console.error(JSON.stringify({ event: "api_request_failed", reason, request_id: requestId }));
}

export default {
  fetch: createHandler({
    fetch: (request) => fetch(request),
    now: () => Date.now(),
    timeoutMs: TIMEOUT_MS,
  }),
};
