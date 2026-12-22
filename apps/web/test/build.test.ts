// @vitest-environment node
import { headersFile } from "@niyam/edge/security-headers";
import { build, type Rolldown } from "vite";
import { afterAll, beforeAll, expect, it, vi } from "vitest";

/** Every file of the built page, by name. Files in public/ are copied as they are. */
const files = new Map<string, string>();

beforeAll(async () => {
  vi.stubEnv("NODE_ENV", "production"); // otherwise React's development build is used
  const configFile = `${import.meta.dirname}/../vite.config.ts`;
  const built = await build({ configFile, logLevel: "error", build: { write: false } });
  for (const file of (built as Rolldown.RolldownOutput).output) {
    const source = file.type === "chunk" ? file.code : file.source;
    files.set(
      file.fileName,
      typeof source === "string" ? source : new TextDecoder().decode(source),
    );
  }
});

afterAll(() => {
  vi.unstubAllEnvs();
});

const named = (ending: string) =>
  [...files].filter(([name]) => name.endsWith(ending)).map(([, text]) => text);

it("has a page, a script, a stylesheet and the headers", () => {
  expect(named(".html")).toHaveLength(1);
  expect(named(".js").length).toBeGreaterThan(0);
  expect(named(".css")).toHaveLength(1);
});

it("gives static files the same headers as the Worker", () => {
  expect(files.get("_headers")).toBe(headersFile());
});

it("has no inline script, style or event handler", () => {
  const html = named(".html").join();
  const scripts = html.match(/<script\b[^>]*>[^<]*/g) ?? [];
  expect(scripts.length).toBeGreaterThan(0);
  for (const script of scripts) expect(script).toMatch(/ src="\/[^"]+"[^>]*>\s*$/);
  expect(html).not.toMatch(/<style|\sstyle=|\son\w+=|javascript:/i);
});

it("loads nothing from another site", () => {
  expect(named(".html").join()).not.toMatch(/(?:https?:)?\/\/\w/);
  expect(named(".css").join()).not.toMatch(/@import|url\(/);
  // React's code holds the addresses of its error pages and of XML namespaces. It loads neither.
  const hosts = named(".js").flatMap((code) => code.match(/https?:\/\/[\w.-]+/g) ?? []);
  expect([...new Set(hosts)].sort()).toEqual(["http://www.w3.org", "https://react.dev"]);
});
