import { expect, it } from "vitest";

import example from "../.dev.vars.example?raw";
import text from "../wrangler.jsonc?raw";
import { loadSettings } from "../src/settings.ts";

// Every comment in the file has a line of its own.
const config = JSON.parse(text.replace(/^\s*\/\/.*$/gm, "")) as Record<string, unknown>;

it("keeps secrets, development settings and the account out of the file", () => {
  expect(config).not.toHaveProperty("account_id");
  expect(JSON.stringify(config["vars"] ?? {})).not.toMatch(
    /EDGE_SIGNING_KEY|TURNSTILE|SITEVERIFY|LOCAL_DEVELOPMENT/,
  );
  expect(config["secrets"]).toEqual({ required: ["EDGE_SIGNING_KEY"] });
});

it("logs no requests and has no preview addresses", () => {
  expect(config).toMatchObject({
    workers_dev: true,
    preview_urls: false,
    observability: { enabled: false },
    logpush: false,
    send_metrics: false,
  });
});

it("runs the Worker first only for the API", () => {
  expect(config["assets"]).toEqual({ directory: "../web/dist", run_worker_first: ["/api/*"] });
});

it("allows each visitor 30 API requests a minute", () => {
  expect(config["ratelimits"]).toEqual([
    { name: "VISITOR_LIMIT", namespace_id: "1001", simple: { limit: 30, period: 60 } },
  ]);
});

it("has an example key that the Worker refuses", () => {
  const key = /^EDGE_SIGNING_KEY=(\w+)$/m.exec(example)?.[1];
  expect(key).toBeDefined();
  expect(() => loadSettings({ EDGE_SIGNING_KEY: key, API_ORIGIN: "https://api.example" })).toThrow(
    "signing_key_is_an_example",
  );
});
