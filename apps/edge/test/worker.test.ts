import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SECURITY_HEADERS } from "../src/security-headers.ts";
import type { Env } from "../src/settings.ts";
import { signedHeaders } from "../src/signing.ts";
import worker, { createHandler } from "../src/worker.ts";

const KEY = crypto.getRandomValues(new Uint8Array(32));
/** Cloudflare's rate limiter, always under the limit. */
const UNDER = { limit: () => Promise.resolve({ success: true }) };
const OVER = { limit: () => Promise.resolve({ success: false }) };
const ENV: Env = {
  EDGE_SIGNING_KEY: KEY.toHex(),
  API_ORIGIN: "https://api.example",
  VISITOR_LIMIT: UNDER,
  TURNSTILE_SITE_KEY: `0x${"site".repeat(6)}`,
  TURNSTILE_SECRET_KEY: `0x${"hidden".repeat(6)}`,
};
const NOW = Date.UTC(2026, 11, 23, 6, 30);
const META = {
  service: "niyam-api",
  today_ist: "2026-12-23",
  database: "ok",
  release: null,
  takes_questions: true,
  questions_left_today: 16,
  is_demo: false,
};
const API_REQUEST_ID = "ab".repeat(16);
/** What the API itself says when its database can't be reached. See niyam_api/errors.py. */
const API_ERROR = {
  code: "unavailable",
  message: "The service is not available right now.",
  request_id: API_REQUEST_ID,
};
const HTML = { "Content-Type": "text/html" };
const JSON_TYPE = { "Content-Type": "application/json" };
const VISITOR_IP = "203.0.113.7";
const LONGEST_ADDRESS = "0000:0000:0000:0000:0000:ffff:255.255.255.255";

/** Every request that reached the API. */
let sent: Request[];
let logs: string[];

beforeEach(() => {
  sent = [];
  logs = [];
  vi.spyOn(console, "error").mockImplementation((line: string) => logs.push(line));
});

afterEach(() => {
  vi.restoreAllMocks();
});

type Api = (request: Request) => Response | Promise<Response>;

function metaResponse(body: unknown = META, init: ResponseInit = {}): Response {
  return Response.json(body, { headers: { "x-request-id": API_REQUEST_ID }, ...init });
}

async function visit(
  request: Request | string = "/api/v1/meta",
  { api = () => metaResponse(), env = ENV }: { api?: Api; env?: Env } = {},
): Promise<Response> {
  const handle = createHandler({
    now: () => NOW,
    timeoutMs: 50,
    fetch: async (outgoing) => {
      sent.push(outgoing);
      return api(outgoing);
    },
  });
  return handle(typeof request === "string" ? visitor(request) : request, env);
}

function visitor(path: string, init: RequestInit = {}): Request {
  const headers = new Headers(init.headers);
  if (!headers.has("CF-Connecting-IP")) headers.set("CF-Connecting-IP", VISITOR_IP);
  return new Request(`https://niyam.example${path}`, { ...init, headers });
}

async function errorCode(response: Response): Promise<string> {
  const { error } = await response.json<{
    error: { code: string; message: string; request_id: string };
  }>();
  expect(error.message).toMatch(/^[A-Z].+\.$/);
  expect(error.request_id).toMatch(/^[0-9a-f]{32}$/);
  expect(response.headers.get("x-request-id")).toBe(error.request_id);
  return error.code;
}

describe("a normal request", () => {
  it("returns the API's answer", async () => {
    const response = await visit();
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ ...META, turnstile_site_key: ENV.TURNSTILE_SITE_KEY });
    expect(response.headers.get("x-request-id")).toBe(API_REQUEST_ID);
    expect(logs).toEqual([]);
  });

  it("sends exactly the signed path, without following redirects", async () => {
    await visit();
    expect(sent).toHaveLength(1);
    expect(sent[0]?.method).toBe("GET");
    expect(sent[0]?.url).toBe("https://api.example/api/v1/meta");
    expect(sent[0]?.redirect).toBe("manual");
    expect(sent[0]?.body).toBeNull();
  });

  it("signs with the visitor's address and the current time", async () => {
    await visit();
    const headers = Object.fromEntries(sent[0]?.headers ?? []);
    const nonce = headers["x-niyam-nonce"] ?? "";
    const parts = { method: "GET", path: "/api/v1/meta", query: "", body: new Uint8Array() };
    const stamp = { clientIp: VISITOR_IP, timestamp: NOW / 1000, nonce };
    const expected = new Headers(await signedHeaders(KEY, parts, stamp));
    expect(headers).toEqual({ accept: "application/json", ...Object.fromEntries(expected) });
  });

  it("never uses a nonce twice", async () => {
    await visit();
    await visit("/api/v1/meta", { api: () => new Response(null, { status: 503 }) });
    await visit();
    expect(new Set(sent.map((request) => request.headers.get("x-niyam-nonce"))).size).toBe(3);
  });
});

it("copies nothing from the visitor", async () => {
  const forged = {
    "X-Niyam-Client-IP": "198.51.100.1",
    "X-Niyam-Nonce": "f".repeat(32),
    "X-Niyam-Timestamp": "1",
    "X-Niyam-Signature": "f".repeat(64),
    "X-Niyam-Other": "forged",
    "X-Forwarded-For": "198.51.100.1",
    "X-Request-Id": "forged",
    Authorization: "Bearer forged",
    Cookie: "session=forged",
    "User-Agent": "forged",
  };
  const response = await visit(visitor("/api/v1/meta", { headers: forged }));
  expect(response.status).toBe(200);
  const received = JSON.stringify([...(sent[0]?.headers ?? [])]);
  expect(received).toContain(VISITOR_IP);
  expect(received).not.toMatch(/forged|198\.51\.100\.1|f{32}/);
  expect([...(sent[0]?.headers.keys() ?? [])].sort()).toEqual([
    "accept",
    "x-niyam-client-ip",
    "x-niyam-nonce",
    "x-niyam-signature",
    "x-niyam-timestamp",
  ]);
});

describe("requests that never reach the API", () => {
  it.each([
    "/api",
    "/api/",
    "/api/readyz",
    "/api/healthz",
    "/readyz",
    "/healthz",
    "/api/v1",
    "/api/v1/meta/",
    "/api/v1/Meta",
    "/api//v1/meta",
    "//api/v1/meta",
    "/api/v1/questions",
    "/api/v1/%6deta",
    "/%61pi/v1/meta",
    "/api%2Fv1%2Fmeta",
    "/api/v1/meta%00",
    "/api/v1/meta%2F..%2F..%2F..%2Freadyz",
    "/api/v1/meta/../../../readyz",
    "/api/v1/meta/%2e%2e/%2e%2e/%2e%2e/readyz",
    "/api/v1/meta;/readyz",
    "/api/v1/meta\\..\\readyz",
  ])("404 for %s", async (path) => {
    const response = await visit(path);
    expect(response.status).toBe(404);
    expect(await errorCode(response)).toBe("not_found");
    expect(sent).toEqual([]);
  });

  it.each(["?", "?a=1", "?/../readyz", "?%0A"])("400 for the query string %s", async (query) => {
    const response = await visit(`/api/v1/meta${query}`);
    expect(response.status).toBe(400);
    expect(await errorCode(response)).toBe("bad_request");
    expect(sent).toEqual([]);
  });

  it.each(["HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])("405 for %s", async (method) => {
    const response = await visit(visitor("/api/v1/meta", { method }));
    expect(response.status).toBe(405);
    expect(response.headers.get("Allow")).toBe("GET");
    expect(sent).toEqual([]);
  });

  it("405 for another method, even on an unknown path", async () => {
    expect((await visit(visitor("/api/readyz", { method: "POST" }))).status).toBe(405);
    expect(sent).toEqual([]);
  });
});

describe("the visitor's address", () => {
  const request = (ip?: string) =>
    new Request("https://niyam.example/api/v1/meta", {
      headers: ip === undefined ? {} : { "CF-Connecting-IP": ip },
    });

  it.each([
    "203.0.113.7",
    "2001:db8::7",
    "2001:DB8::7",
    "::1",
    "::ffff:203.0.113.7",
    "2001:0db8:0000:0000:0000:0000:0000:0007",
    LONGEST_ADDRESS,
  ])("can be %s", async (ip) => {
    expect((await visit(request(ip))).status).toBe(200);
    expect(sent[0]?.headers.get("x-niyam-client-ip")).toBe(ip);
  });

  it("is refused if it is longer than any address", async () => {
    expect(LONGEST_ADDRESS).toHaveLength(45);
    expect((await visit(request(`${LONGEST_ADDRESS}0`))).status).toBe(400);
    expect(sent).toEqual([]);
  });

  it("is refused quickly if it is long and hard to match", async () => {
    // The first version needed 5 to 11 seconds for 4,000 colons, and about 8 times that for these.
    // The right answer takes well under a millisecond, so even a very slow machine passes.
    const started = performance.now();
    const response = await visit(request(`${":".repeat(8_000)}!`));
    expect(performance.now() - started).toBeLessThan(10_000);
    expect(response.status).toBe(400);
    expect(sent).toEqual([]);
  }, 180_000);

  it.each([undefined, "", "not-an-ip", "203.0.113.7, 198.51.100.1", "203.0.113.7:80"])(
    "is refused if it is %s",
    async (ip) => {
      const response = await visit(request(ip));
      expect(response.status).toBe(400);
      expect(await errorCode(response)).toBe("bad_request");
      expect(sent).toEqual([]);
      expect(logs.join()).toContain("client_ip_missing");
    },
  );

  it("is 127.0.0.1 in local development if it is missing", async () => {
    const env = { ...ENV, LOCAL_DEVELOPMENT: "true" };
    expect((await visit(request(), { env })).status).toBe(200);
    expect(sent[0]?.headers.get("x-niyam-client-ip")).toBe("127.0.0.1");
  });
});

describe("the rate limit", () => {
  it("counts each visitor by address", async () => {
    const limit = vi.fn(UNDER.limit);
    const response = await visit("/api/v1/meta", { env: { ...ENV, VISITOR_LIMIT: { limit } } });
    expect(response.status).toBe(200);
    expect(limit.mock.calls).toEqual([[{ key: VISITOR_IP }]]);
  });

  it("refuses a visitor who is over it, without asking the API", async () => {
    const response = await visit("/api/v1/meta", { env: { ...ENV, VISITOR_LIMIT: OVER } });
    expect(response.status).toBe(429);
    expect(response.headers.get("Retry-After")).toBe("60");
    expect(await errorCode(response)).toBe("too_many_requests");
    expect(sent).toEqual([]);
    expect(logs.join()).toContain("rate_limited");
    expect(logs.join()).not.toContain(VISITOR_IP);
  });

  it.each([
    ["is missing", undefined, "rate_limit_missing"],
    ["fails", { limit: () => Promise.reject(new Error("secret detail")) }, "rate_limit_failed"],
  ])("refuses everyone if it %s", async (_, limiter, reason) => {
    const response = await visit("/api/v1/meta", { env: { ...ENV, VISITOR_LIMIT: limiter } });
    expect(response.status).toBe(503);
    expect(await errorCode(response)).toBe("unavailable");
    expect(sent).toEqual([]);
    expect(logs.join()).toContain(reason);
    expect(logs.join()).not.toContain("secret detail");
  });

  it("can be missing in local development", async () => {
    const env = { ...ENV, VISITOR_LIMIT: undefined, LOCAL_DEVELOPMENT: "true" };
    expect((await visit("/api/v1/meta", { env })).status).toBe(200);
  });
});

describe("bad settings", () => {
  it.each([
    [{ ...ENV, EDGE_SIGNING_KEY: undefined }, "signing_key_missing"],
    [{ ...ENV, EDGE_SIGNING_KEY: "deadbeef".repeat(8) }, "signing_key_is_an_example"],
    [{ ...ENV, API_ORIGIN: "http://api.example" }, "api_origin_not_https"],
  ])("return 503, and only the log says why", async (env, reason) => {
    const response = await visit("/api/v1/meta", { env });
    expect(response.status).toBe(503);
    expect(response.headers.has("Retry-After")).toBe(false);
    expect(await response.clone().text()).not.toContain(reason);
    expect(await errorCode(response)).toBe("unavailable");
    expect(sent).toEqual([]);
    expect(logs.join()).toContain(reason);
    if (env.EDGE_SIGNING_KEY) expect(logs.join()).not.toContain(env.EDGE_SIGNING_KEY);
  });

  it("are refused by the deployed handler too", async () => {
    expect((await worker.fetch(visitor("/api/v1/meta"), {})).status).toBe(503);
  });
});

describe("an API that is asleep", () => {
  const never = () => new Promise<Response>(() => undefined);
  const stalled = () =>
    new Response(new ReadableStream({ pull: () => new Promise(() => undefined) }), {
      headers: { "Content-Type": "application/json" },
    });

  it.each<[string, Api]>([
    ["502", () => new Response("Bad Gateway", { status: 502 })],
    ["503", () => new Response("<h1>Service waking up</h1>", { status: 503, headers: HTML })],
    ["503", () => new Response(null, { status: 503 })],
    ["503", () => new Response("{", { status: 503, headers: JSON_TYPE })],
    ["503", () => Response.json({ message: "Service Unavailable" }, { status: 503 })],
    ["503", () => Response.json({ error: { ...API_ERROR, extra: 1 } }, { status: 503 })],
    ["503", () => Response.json({ error: { ...API_ERROR, code: "other" } }, { status: 503 })],
    ["503", () => Response.json({ error: { ...API_ERROR, request_id: "?" } }, { status: 503 })],
    ["503", () => Response.json({ error: null }, { status: 503 })],
    ["503", () => new Response("x".repeat(65 * 1024), { status: 503, headers: JSON_TYPE })],
    ["502", () => Response.json({ error: API_ERROR }, { status: 502 })],
    ["504", () => new Response(null, { status: 504 })],
    ["network", () => Promise.reject(new TypeError("connect 10.0.0.9: secret detail"))],
    ["timeout", never],
    ["timeout", stalled],
  ])("is reported as waking after a %s", async (reason, api) => {
    const response = await visit("/api/v1/meta", { api });
    expect(response.status).toBe(503);
    expect(response.headers.get("Retry-After")).toMatch(/^[1-9]\d*$/);
    expect(await errorCode(response)).toBe("waking");
    expect(logs).toHaveLength(1);
    expect(logs[0]).toContain(reason);
    expect(logs[0]).not.toContain("secret detail");
  });

  it("stops the request that timed out", async () => {
    await visit("/api/v1/meta", { api: never });
    expect(sent[0]?.signal.aborted).toBe(true);
  });
});

describe("an API that is awake but can't use its database", () => {
  it("is reported as unavailable, with nothing to wait for", async () => {
    const api = () => metaResponse({ error: API_ERROR }, { status: 503 });
    const response = await visit("/api/v1/meta", { api });
    expect(response.status).toBe(503);
    expect(response.headers.has("Retry-After")).toBe(false);
    expect(response.headers.get("x-request-id")).toBe(API_REQUEST_ID);
    expect(await errorCode(response)).toBe("unavailable");
    expect(logs).toHaveLength(1);
    expect(logs[0]).toContain("api_unavailable");
  });

  it("still counts as waking if its answer never ends", async () => {
    const start = new TextEncoder().encode('{"error":');
    const body = new ReadableStream<Uint8Array>({
      start: (controller) => {
        controller.enqueue(start);
      },
    });
    const api = () => new Response(body, { status: 503, headers: JSON_TYPE });
    expect(await errorCode(await visit("/api/v1/meta", { api }))).toBe("waking");
  });
});

describe("a response we don't expect", () => {
  const tooLarge = JSON.stringify({ ...META, padding: "x".repeat(64 * 1024) });
  const json = { headers: { "Content-Type": "application/json" } };

  it.each<[string, Api]>([
    ["status_401", () => metaResponse({}, { status: 401 })],
    ["status_404", () => metaResponse({}, { status: 404 })],
    ["status_500", () => metaResponse({}, { status: 500 })],
    ["status_201", () => metaResponse(META, { status: 201 })],
    ["status_302", () => new Response(null, { status: 302, headers: { Location: "/readyz" } })],
    ["not_json", () => new Response("<html>", { headers: { "Content-Type": "text/html" } })],
    ["not_json", () => new Response(JSON.stringify(META))],
    ["not_json", () => new Response("{", json)],
    ["not_json", () => new Response(null, json)],
    ["too_large", () => new Response(tooLarge, json)],
    ["unexpected_fields", () => metaResponse({ ...META, extra: "field" })],
    ["unexpected_fields", () => metaResponse({ error: "none" })],
  ])("becomes a 502: %s", async (reason, api) => {
    const response = await visit("/api/v1/meta", { api });
    expect(response.status).toBe(502);
    expect(await errorCode(response)).toBe("bad_gateway");
    expect(logs).toHaveLength(1);
    expect(logs[0]).toContain(reason);
  });

  it("accepts a charset in the content type", async () => {
    const headers = { "Content-Type": "application/json; charset=utf-8" };
    const api = () => new Response(JSON.stringify(META), { headers });
    expect((await visit("/api/v1/meta", { api })).status).toBe(200);
  });
});

describe("headers of every response", () => {
  const bad = { "Set-Cookie": "a=b", Server: "api", "Access-Control-Allow-Origin": "*" };

  it.each<[string, Parameters<typeof visit>]>([
    ["200", ["/api/v1/meta", { api: () => metaResponse(META, { headers: bad }) }]],
    ["404", ["/api/other"]],
    ["404 outside /api/", ["/readyz"]],
    ["429", ["/api/v1/meta", { env: { ...ENV, VISITOR_LIMIT: OVER } }]],
    ["405", [visitor("/api/v1/meta", { method: "POST" })]],
    ["502", ["/api/v1/meta", { api: () => metaResponse({}, { headers: bad }) }]],
    ["503", ["/api/v1/meta", { api: () => new Response(null, { status: 503, headers: bad }) }]],
  ])("%s", async (_, visitArguments) => {
    const response = await visit(...visitArguments);
    expect(Object.fromEntries(response.headers)).toMatchObject(
      Object.fromEntries(new Headers(SECURITY_HEADERS)),
    );
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(response.headers.get("Content-Type")).toBe("application/json");
    expect(response.headers.get("x-request-id")).toMatch(/^[0-9a-f]{32}$/);
    const names = [...response.headers.keys()];
    expect(names).not.toContain("set-cookie");
    expect(names).not.toContain("server");
    expect(names.filter((name) => name.startsWith("access-control-"))).toEqual([]);
  });

  it("replaces a request ID that isn't in the API's format", async () => {
    const api = () => metaResponse(META, { headers: { "x-request-id": "<b>any text</b>" } });
    const response = await visit("/api/v1/meta", { api });
    expect(response.headers.get("x-request-id")).toMatch(/^[0-9a-f]{32}$/);
  });
});
