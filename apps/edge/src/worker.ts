/** The edge Worker: it answers /api/* itself, or signs and forwards the one route it knows. */

import { type ApiResult, type Dependencies, fetchMeta } from "./api.ts";
import { SECURITY_HEADERS } from "./security-headers.ts";
import { type Env, loadSettings, type Settings, SettingsError } from "./settings.ts";

const META_PATH = "/api/v1/meta";
const TIMEOUT_MS = 10_000;
const RETRY_AFTER_SECONDS = "5";
/** The period of the rate limit in wrangler.jsonc. After it, a visitor is under the limit again. */
const LIMIT_PERIOD_SECONDS = "60";
/** An IPv6 address written in full, with an IPv4 address at its end. */
const MAX_ADDRESS_LENGTH = 45;

/** The text is fixed, so an error can't leak anything (SEC-18). */
const ERRORS = {
  bad_request: [400, "The request is not valid."],
  not_found: [404, "Nothing was found at this address."],
  method_not_allowed: [405, "This address does not accept this method."],
  too_many_requests: [429, "There were too many requests from this address."],
  bad_gateway: [502, "The service gave an answer that could not be used."],
  waking: [503, "The service is waking up. This can take about a minute."],
  unavailable: [503, "The service is not available right now."],
} as const;

/** Build the Worker's handler. Tests pass their own API and clock. */
export function createHandler(dependencies: Dependencies) {
  return async (request: Request, env: Env): Promise<Response> => {
    const requestId = crypto.randomUUID().replaceAll("-", "");

    // Static files are served before the Worker runs, so anything else outside /api/ is unknown.
    const { pathname } = new URL(request.url);
    if (request.method !== "GET") return failure("method_not_allowed", requestId, { Allow: "GET" });
    if (pathname !== META_PATH) return failure("not_found", requestId);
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

    return respond(await fetchMeta(settings, clientIp, META_PATH, dependencies), requestId);
  };
}

/**
 * Return why this visitor must not reach the API, or `undefined` if they may.
 *
 * This is only a rough first filter. Cloudflare counts separately in each of its locations, and
 * not exactly. The exact limits will be in the database, and come later (SEC-26).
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

function respond(result: ApiResult, ownRequestId: string): Response {
  const requestId = result.requestId ?? ownRequestId;
  if (result.kind === "ok") return json(result.meta, 200, requestId);
  log(result.reason, requestId);
  switch (result.kind) {
    case "waking":
      return failure("waking", requestId, { "Retry-After": RETRY_AFTER_SECONDS });
    case "unavailable":
      return failure("unavailable", requestId);
    case "bad_response":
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
