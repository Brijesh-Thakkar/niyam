import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { StrictMode } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../src/app.tsx";

const META = {
  service: "niyam-api",
  today_ist: "2026-12-23",
  database: "ok",
  release: null,
  takes_questions: false,
  questions_left_today: 16,
  is_demo: false,
  turnstile_site_key: null,
};
const working = () => Response.json(META);
const waking = () => Response.json({ error: { code: "waking" } }, { status: 503 });
const forever = () => new Promise<Response>(() => undefined);

const api = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", api);
});

afterEach(() => {
  cleanup();
  api.mockReset();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

async function pass(seconds: number): Promise<void> {
  await act(() => vi.advanceTimersByTimeAsync(seconds * 1000));
}

function expectStatus(icon: string, text: RegExp): void {
  const status = screen.getByRole("status");
  expect(status.textContent).toMatch(text);
  expect(status.querySelector("svg")?.dataset["icon"]).toBe(icon);
}

const tryAgain = () => screen.queryByRole("button", { name: "Try again" });

it("shows everything except the status without the API", async () => {
  api.mockImplementation(forever);
  render(<App />);
  await pass(0);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Niyam");
  const page = document.body.textContent;
  expect(page).toContain("In development");
  expect(page).toContain("This is a student project.");
  expect(page).toContain("not affiliated with RBI");
  expect(page).toContain("not legal advice");
  expect(page).toContain("No rules are loaded yet");
  expectStatus("checking", /^Checking/);
  expect(tryAgain()).toBeNull();
});

it("asks for one address, without cookies", async () => {
  api.mockImplementation(forever);
  render(<App />);
  await pass(0);
  expect(api).toHaveBeenCalledTimes(1);
  expect(api.mock.lastCall?.[0]).toBe("/api/v1/meta");
  expect(api.mock.lastCall?.[1]).toMatchObject({ credentials: "omit", cache: "no-store" });
});

it("shows that the service works, with the date in India", async () => {
  api.mockResolvedValue(working());
  render(<App />);
  await pass(0);
  expectStatus("working", /is working.*23 December 2026/);
  await pass(600);
  expect(api).toHaveBeenCalledTimes(1);
});

it("waits for a service that is waking up", async () => {
  api.mockImplementationOnce(() => Promise.resolve(waking()));
  api.mockImplementationOnce(() => Promise.resolve(waking()));
  api.mockImplementation(() => Promise.resolve(working()));
  render(<App />);
  await pass(0);
  expectStatus("waking", /about a minute/);
  await pass(2);
  expectStatus("waking", /about a minute/);
  await pass(3);
  expectStatus("working", /is working/);
});

it("tries for 90 seconds with growing gaps, then stops", async () => {
  const times: number[] = [];
  const started = performance.now();
  api.mockImplementation(() => {
    times.push((performance.now() - started) / 1000);
    return Promise.resolve(waking());
  });
  render(<App />);
  await pass(89);
  expectStatus("waking", /about a minute/);
  await pass(1);
  expectStatus("unavailable", /unavailable/);
  await pass(600);
  expect(times).toEqual([0, 2, 5, 10, 18, 30, 45, 65, 90]);
});

it("starts no try after 90 seconds when each one is slow", async () => {
  const times: number[] = [];
  const started = performance.now();
  api.mockImplementation(async () => {
    times.push((performance.now() - started) / 1000);
    await new Promise((resolve) => setTimeout(resolve, 10_000));
    return waking();
  });
  render(<App />);
  await pass(300);
  expectStatus("unavailable", /unavailable/);
  expect(times).toEqual([0, 12, 25, 40, 58, 80]);
});

it.each<[string, () => Promise<Response>]>([
  ["no connection", () => Promise.reject(new TypeError("Failed to fetch"))],
  ["another error", () => Promise.resolve(Response.json({ error: {} }, { status: 502 }))],
  ["a 503 that isn't waking", () => Promise.resolve(Response.json(null, { status: 503 }))],
  [
    "too many requests",
    () => Promise.resolve(Response.json({ error: { code: "too_many_requests" } }, { status: 429 })),
  ],
  ["text", () => Promise.resolve(new Response("<html>"))],
  ["unexpected fields", () => Promise.resolve(Response.json({ ...META, extra: 1 }))],
])("shows that the service is unavailable after %s", async (_, answer) => {
  api.mockImplementation(answer);
  render(<App />);
  await pass(0);
  expectStatus("unavailable", /unavailable/);
  expect(tryAgain()).not.toBeNull();
});

it("gives up on a request that never ends", async () => {
  api.mockImplementation(
    (_, init) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("stopped", "AbortError"));
        });
      }),
  );
  render(<App />);
  await pass(14);
  expectStatus("checking", /^Checking/);
  await pass(1);
  expectStatus("unavailable", /unavailable/);
});

it("tries again when asked, and keeps the keyboard's place", async () => {
  api.mockImplementationOnce(() => Promise.reject(new TypeError("Failed to fetch")));
  api.mockImplementationOnce(forever);
  render(<App />);
  await pass(0);
  const button = tryAgain();
  if (!button) throw new Error("there is no button");
  fireEvent.click(button);
  await pass(0);
  expectStatus("checking", /^Checking/);
  expect(tryAgain()).toBeNull();
  expect(document.activeElement?.textContent).toBe("Service status");
  expect(api).toHaveBeenCalledTimes(2);
});

it("stops asking when it leaves the page", async () => {
  api.mockImplementation(() => Promise.resolve(waking()));
  const { unmount } = render(<App />);
  await pass(0);
  unmount();
  await pass(600);
  expect(api).toHaveBeenCalledTimes(1);
  expect(api.mock.lastCall?.[1]?.signal?.aborted).toBe(true);
});

it("changes the same live region, so that screen readers announce it", async () => {
  api.mockImplementationOnce(() => Promise.resolve(waking()));
  api.mockImplementation(() => Promise.resolve(working()));
  render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
  const region = screen.getByRole("status");
  await pass(10);
  expect(screen.getByRole("status")).toBe(region);
  expect(region.textContent).toMatch(/is working/);
});

it.each<[string, () => Promise<Response>]>([
  ["checking", forever],
  ["waking", () => Promise.resolve(waking())],
  ["working", () => Promise.resolve(working())],
  ["unavailable", () => Promise.reject(new TypeError("Failed to fetch"))],
])("has no accessibility faults that axe can find while %s", async (icon, answer) => {
  api.mockImplementation(answer);
  render(<App />);
  await pass(0);
  expectStatus(icon, /./);
  vi.useRealTimers();
  // jsdom doesn't draw, so axe can't measure contrast here.
  const rules = { "color-contrast": { enabled: false } };
  const { violations } = await axe.run(document.body, { rules });
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
});
