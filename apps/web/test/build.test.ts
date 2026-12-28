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

it("has two pages, scripts, a stylesheet and the headers", () => {
  const pages = [...files.keys()].filter((name) => name.endsWith(".html"));
  expect(pages.sort()).toEqual(["how-it-works.html", "index.html"]);
  expect(named(".js").length).toBeGreaterThan(0);
  expect(named(".css")).toHaveLength(1);
});

it("gives static files the same headers as the Worker", () => {
  expect(files.get("_headers")).toBe(headersFile());
});

const SITE = "https://niyam.example";
/** Attributes that hold an address which the browser loads, runs or opens. */
const ADDRESSES = ["src", "srcset", "href", "xlink:href", "action", "formaction", "data", "poster"];

/**
 * Name every element of a page that is inline or comes from another site. It reads the page with
 * an HTML parser, as a browser does, because a pattern can't follow all the ways to write a tag.
 */
function blockedParts(html: string): string[] {
  const page = new DOMParser().parseFromString(html, "text/html");
  return [...page.querySelectorAll("*")].filter(isBlocked).map((element) => element.localName);
}

function isBlocked(element: Element): boolean {
  // The parser keeps the contents of a template apart, so nothing here would look inside one.
  if (element.matches("style, base, template, [style], [srcdoc]")) return true;
  if (element.matches("script") && (!element.hasAttribute("src") || element.textContent.trim())) {
    return true;
  }
  return [...element.attributes].some(
    ({ name, value }) =>
      name.startsWith("on") ||
      // This also finds javascript: and data:, because they have no origin.
      (ADDRESSES.includes(name) && URL.parse(value, SITE)?.origin !== SITE),
  );
}

it("has no inline script, style or event handler", () => {
  const html = named(".html").join();
  expect(html).toContain("<script");
  expect(blockedParts(html)).toEqual([]);
});

it.each([
  "<script>run()</script>",
  "<SCRIPT>run()</SCRIPT>",
  "<script\n>run()</script\n>",
  '<script src="/a.js">run()</script>',
  '<SCRIPT SRC="//other.example/a.js"></SCRIPT>',
  '<script src="https://other.example/a.js"></script>',
  '<script src="data:text/javascript,run()"></script>',
  "<STYLE>p { color: red }</STYLE>",
  '<p STYLE="color: red">text</p>',
  '<img src="/a.png" ONERROR="run()">',
  "<svg/onload=run()>",
  "<template><script>run()</script></template>",
  '<a href="JavaScript:run()">text</a>',
  '<a href="java&#115;cript:run()">text</a>',
  '<base href="https://other.example/">',
  '<link rel="stylesheet" href="//other.example/a.css">',
])("would notice %s", (html) => {
  expect(blockedParts(html)).not.toEqual([]);
});

it("accepts files of our own", () => {
  const html = '<script src="/a.js"> </script><link rel="stylesheet" href="/a.css"><p>on = 1</p>';
  expect(blockedParts(html)).toEqual([]);
});

it("loads nothing from another site", () => {
  expect(named(".html").join()).not.toMatch(/(?:https?:)?\/\/\w/);
  expect(named(".css").join()).not.toMatch(/@import|url\(/);
  // React's code holds the addresses of its error pages and of XML namespaces. It loads neither.
  // RBI's address is a link to its home page (LAW-01). Only Turnstile is ever loaded.
  const addresses = named(".js").flatMap((code) => code.match(/https?:\/\/[\w./-]+/g) ?? []);
  const hosts = new Set(addresses.map((address) => new URL(address).origin));
  expect([...hosts].sort()).toEqual([
    "http://www.w3.org",
    "https://challenges.cloudflare.com",
    "https://react.dev",
    "https://www.rbi.org.in",
  ]);
  const ofRbi = addresses.filter((address) => address.includes("rbi.org.in"));
  expect(new Set(ofRbi)).toEqual(new Set(["https://www.rbi.org.in/"]));
});
