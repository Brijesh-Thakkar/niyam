import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Env } from "../src/settings.ts";
import { signedHeaders } from "../src/signing.ts";
import { createHandler } from "../src/worker.ts";

const KEY = crypto.getRandomValues(new Uint8Array(32));
const NOW = Date.UTC(2026, 11, 23, 6, 30);
const VISITOR_IP = "203.0.113.7";
const SECRET = `0x${"hidden".repeat(6)}`;
const VERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const ENV: Env = {
  EDGE_SIGNING_KEY: KEY.toHex(),
  API_ORIGIN: "https://api.example",
  VISITOR_LIMIT: { limit: () => Promise.resolve({ success: true }) },
  TURNSTILE_SITE_KEY: `0x${"site".repeat(6)}`,
  TURNSTILE_SECRET_KEY: SECRET,
};
const ANSWER_ID = `ans_${"a".repeat(32)}`;
const QUESTION = {
  question: "What is the fee? <script>alert(1)</script>",
  entity_type: "nbfc",
  as_of: "2026-12-23",
  is_confirmed: false,
  turnstile_token: "token-1",
  idempotency_key: crypto.randomUUID(),
};
const PASSED = { success: true, hostname: "niyam.example", action: "ask", "error-codes": [] };
const META = {
  service: "niyam-api",
  today_ist: "2026-12-23",
  database: "ok",
  release: null,
  takes_questions: true,
  questions_left_today: 16,
  is_demo: false,
};

/** Every request that left the Worker, with its body. */
let sent: { request: Request; body: string }[];
let logs: string[];

beforeEach(() => {
  sent = [];
  logs = [];
  vi.spyOn(console, "error").mockImplementation((line: string) => logs.push(line));
});

type Reply = () => Response | Promise<Response>;
interface World {
  verify?: Reply;
  api?: Reply;
  env?: Env;
}

const accepted = () => Response.json({ answer_id: ANSWER_ID, state: "queued" }, { status: 202 });

function visit(request: Request, { verify, api = accepted, env = ENV }: World = {}) {
  const handle = createHandler({
    now: () => NOW,
    timeoutMs: 50,
    fetch: async (outgoing) => {
      sent.push({ request: outgoing, body: await outgoing.clone().text() });
      const isCheck = !outgoing.url.startsWith("https://api.example/");
      return isCheck ? await (verify ?? (() => Response.json(PASSED)))() : await api();
    },
  });
  return handle(request, env);
}

function post(body: unknown = QUESTION, headers: Record<string, string> = {}): Request {
  return new Request("https://niyam.example/api/v1/questions", {
    method: "POST",
    headers: { "CF-Connecting-IP": VISITOR_IP, "Content-Type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

const get = (path: string) =>
  new Request(`https://niyam.example${path}`, { headers: { "CF-Connecting-IP": VISITOR_IP } });

async function codeOf(response: Response): Promise<[number, string]> {
  const { error } = await response.json<{ error: { code: string } }>();
  return [response.status, error.code];
}

const apiError = (code: string, status: number) => () =>
  Response.json({ error: { code, message: "Anything.", request_id: "ab".repeat(16) } }, { status });

describe("a question", () => {
  it("goes to Cloudflare's check first, and then to the API", async () => {
    const response = await visit(post());
    expect(response.status).toBe(202);
    expect(await response.json()).toEqual({ answer_id: ANSWER_ID, state: "queued" });
    expect(sent.map(({ request }) => [request.method, request.url])).toEqual([
      ["POST", VERIFY],
      ["POST", "https://api.example/api/v1/questions"],
    ]);
    expect(JSON.parse(sent[0]?.body ?? "")).toEqual({
      secret: SECRET,
      response: "token-1",
      remoteip: VISITOR_IP,
      idempotency_key: expect.stringMatching(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      ) as string,
    });
    expect(logs).toEqual([]);
  });

  it("is signed together with its body, and copies nothing else", async () => {
    await visit(post(QUESTION, { Cookie: "session=forged", "X-Niyam-Client-IP": "198.51.100.1" }));
    const { request, body } = sent[1] ?? { request: post(), body: "" };
    const headers = Object.fromEntries(request.headers);
    const parts = {
      method: "POST",
      path: "/api/v1/questions",
      query: "",
      body: new TextEncoder().encode(body),
    };
    const nonce = headers["x-niyam-nonce"] ?? "";
    const stamp = { clientIp: VISITOR_IP, timestamp: NOW / 1000, nonce };
    const expected = new Headers(await signedHeaders(KEY, parts, stamp));
    expect(headers).toEqual({
      accept: "application/json",
      "content-type": "application/json",
      ...Object.fromEntries(expected),
    });
    expect(JSON.parse(body)).toEqual(QUESTION);
    expect(body).not.toContain(SECRET);
  });

  it("can be sent again with the same token while the API wakes up", async () => {
    const asleep = () => new Response(null, { status: 503 });
    expect(await codeOf(await visit(post(), { api: asleep }))).toEqual([503, "waking"]);
    await visit(post());
    await visit(post({ ...QUESTION, turnstile_token: "token-2" }));
    const keys = [0, 2, 4].map(
      (at) => (JSON.parse(sent[at]?.body ?? "{}") as Record<string, string>)["idempotency_key"],
    );
    expect(keys[0]).toBe(keys[1]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it.each([
    ["no token", { ...QUESTION, turnstile_token: undefined }],
    ["an empty token", { ...QUESTION, turnstile_token: "" }],
    ["an unknown field", { ...QUESTION, extra: 1 }],
    ["no JSON", "{"],
    ["nothing", ""],
    ["too much", JSON.stringify(QUESTION) + " ".repeat(8 * 1024)],
  ])("is refused with %s, before anyone is asked", async (_, body) => {
    expect(await codeOf(await visit(post(body)))).toEqual([400, "bad_request"]);
    expect(sent).toEqual([]);
  });

  it("is refused as a form, which another site could send", async () => {
    const response = await visit(post(QUESTION, { "Content-Type": "text/plain" }));
    expect(await codeOf(response)).toEqual([400, "bad_request"]);
    expect(sent).toEqual([]);
  });

  it("gets the API's reason if it must stop", async () => {
    const stop = { problem: "personal_data", message: "Ask again without it.", named: [] };
    const response = await visit(post(), { api: () => Response.json({ stop }, { status: 422 }) });
    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({ stop });
  });

  it.each([
    [403, "bot_check_failed", 403, "bot_check_failed"],
    [409, "key_reused", 409, "key_reused"],
    [503, "asking_is_off", 503, "asking_is_off"],
    [503, "unavailable", 503, "unavailable"],
    [403, "other", 502, "bad_gateway"],
    [404, "not_found", 502, "bad_gateway"],
    [422, "invalid_request", 502, "bad_gateway"],
    [401, "unauthorized", 502, "bad_gateway"],
  ])("hears about the API's %i %s", async (status, code, shownStatus, shown) => {
    const response = await visit(post(), { api: apiError(code, status) });
    expect(await codeOf(response)).toEqual([shownStatus, shown]);
  });
});

describe("the check against bots", () => {
  it.each<[string, unknown]>([
    ["a clear no", { success: false, "error-codes": ["timeout-or-duplicate"] }],
    ["another site", { ...PASSED, hostname: "other.example" }],
    ["no hostname", { ...PASSED, hostname: undefined }],
    ["another action", { ...PASSED, action: "login" }],
    ["no action", { ...PASSED, action: undefined }],
    ["text in place of true", { ...PASSED, success: "true" }],
    ["a list", []],
  ])("refuses the question after %s", async (_, reply) => {
    const response = await visit(post(), { verify: () => Response.json(reply) });
    expect(await codeOf(response)).toEqual([403, "bot_check_failed"]);
    expect(sent).toHaveLength(1);
  });

  it.each<[string, Reply]>([
    ["no connection", () => Promise.reject(new TypeError("secret detail"))],
    ["no answer in time", () => new Promise<Response>(() => undefined)],
    ["no JSON", () => new Response("<html>")],
    ["too much", () => new Response(`"${"x".repeat(65 * 1024)}"`)],
  ])("lets nobody through after %s", async (_, verify) => {
    const response = await visit(post(), { verify });
    expect(await codeOf(response)).toEqual([503, "unavailable"]);
    expect(sent).toHaveLength(1);
    expect(logs.join()).toContain("bot_check_failed");
    expect(logs.join()).not.toContain("secret detail");
  });

  it.each([
    ["the secret is missing", { TURNSTILE_SECRET_KEY: undefined }, "turnstile_missing"],
    ["the site key is missing", { TURNSTILE_SITE_KEY: "" }, "turnstile_missing"],
    [
      "the secret is Cloudflare's test key",
      { TURNSTILE_SECRET_KEY: "1x0000000000000000000000000000000AA" },
      "turnstile_not_valid",
    ],
  ])("closes only the questions if %s", async (_, change, reason) => {
    const env = { ...ENV, ...change };
    expect(await codeOf(await visit(post(), { env }))).toEqual([503, "asking_is_off"]);
    expect(sent).toEqual([]);
    expect(logs.join()).toContain(reason);

    const meta = await visit(get("/api/v1/meta"), { env, api: () => Response.json(META) });
    expect(await meta.json()).toEqual({
      ...META,
      takes_questions: false,
      turnstile_site_key: null,
    });
  });

  it("is always Cloudflare's own in production", async () => {
    await visit(post(), { env: { ...ENV, SITEVERIFY_URL: "http://127.0.0.1:9/" } });
    expect(sent[0]?.request.url).toBe(VERIFY);
  });

  it("can be another one on the builder's computer, but nowhere else", async () => {
    const local = { ...ENV, LOCAL_DEVELOPMENT: "true" };
    await visit(post(), { env: { ...local, SITEVERIFY_URL: "http://127.0.0.1:9/" } });
    await visit(post(), { env: { ...local, SITEVERIFY_URL: "https://other.example/" } });
    expect([sent[0]?.request.url, sent[2]?.request.url]).toEqual(["http://127.0.0.1:9/", VERIFY]);
  });

  it("works with the test keys locally, where every token is the same", async () => {
    const env = {
      ...ENV,
      LOCAL_DEVELOPMENT: "true",
      TURNSTILE_SITE_KEY: "1x00000000000000000000AA",
      TURNSTILE_SECRET_KEY: "1x0000000000000000000000000000000AA",
    };
    const verify = () => Response.json({ success: true, hostname: "example.com" });
    expect((await visit(post(), { env, verify })).status).toBe(202);
    const token = (JSON.parse(sent[1]?.body ?? "") as typeof QUESTION).turnstile_token;
    expect(token).toBe(`token-1.${QUESTION.idempotency_key}`);
  });
});

describe("an answer", () => {
  const ANSWER = {
    answer_id: ANSWER_ID,
    state: "writing",
    reason: null,
    release_id: "2026.12",
    entity_type: "nbfc",
    as_of: "2026-12-23",
    is_partial: false,
    claims: [],
    conditions: [],
    checks_passed: [],
    paragraphs: [],
    has_rule_text: true,
  };
  const path = `/api/v1/answers/${ANSWER_ID}`;

  it("is asked for by its ID, without the check against bots", async () => {
    const response = await visit(get(path), { api: () => Response.json(ANSWER) });
    expect(await response.json()).toEqual(ANSWER);
    expect(sent.map(({ request }) => request.url)).toEqual([`https://api.example${path}`]);
  });

  it("can be gone", async () => {
    const response = await visit(get(path), { api: apiError("not_found", 404) });
    expect(await codeOf(response)).toEqual([404, "not_found"]);
  });

  it.each([
    "/api/v1/answers/",
    "/api/v1/answers/ans_1",
    `${path}/`,
    `${path}%0A`,
    `/api/v1/answers/${ANSWER_ID.toUpperCase()}`,
    `/api/v1/answers/../answers/${ANSWER_ID}/x`,
  ])("is not found at %s", async (other) => {
    expect((await visit(get(other))).status).toBe(404);
    expect(sent).toEqual([]);
  });

  it("is refused if the API sends anything unexpected", async () => {
    const api = () => Response.json({ ...ANSWER, confidence: 0.9 });
    expect(await codeOf(await visit(get(path), { api }))).toEqual([502, "bad_gateway"]);
  });
});

it("never shows invented rules in production", async () => {
  const api = () => Response.json({ ...META, is_demo: true });
  expect((await visit(get("/api/v1/meta"), { api })).status).toBe(502);
  expect(logs.join()).toContain("demo_rules");
  const env = { ...ENV, LOCAL_DEVELOPMENT: "true" };
  expect((await visit(get("/api/v1/meta"), { api, env })).status).toBe(200);
});

it("logs nothing that a visitor sent", async () => {
  await visit(post(), { verify: () => Response.json({ success: false }) });
  await visit(post(), { api: () => new Response(QUESTION.question) });
  await visit(post({ ...QUESTION, extra: "private" }));
  expect(logs.length).toBeGreaterThan(0);
  for (const value of ["fee", "token-1", VISITOR_IP, SECRET, "private", QUESTION.idempotency_key]) {
    expect(logs.join()).not.toContain(value);
  }
});

it("answers 405 with the method that works", async () => {
  const wrong = new Request("https://niyam.example/api/v1/questions", { method: "PUT" });
  const response = await visit(wrong);
  expect([response.status, response.headers.get("Allow")]).toEqual([405, "POST"]);
});
