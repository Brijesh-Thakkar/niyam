import type { SiteMeta } from "@niyam/edge/meta";
import type { Answer, Paragraph, Question } from "@niyam/edge/question";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { AskPage } from "../src/ask-page.tsx";
import { HowPage } from "../src/how-page.tsx";

// All rules here are invented.
const META: SiteMeta = {
  service: "niyam-api",
  today_ist: "2026-12-23",
  database: "ok",
  release: {
    release_id: "2026.01",
    corpus_date: "2026-12-20",
    topics: ["Know Your Customer"],
    entity_types: ["commercial_bank", "nbfc"],
  },
  takes_questions: true,
  questions_left_today: 16,
  is_demo: false,
  turnstile_site_key: "1x00000000000000000000AA",
};
const ID = `ans_${"a".repeat(32)}`;
const PARAGRAPH: Paragraph = {
  paragraph_id: "cb-lamps-2025/7",
  version: 1,
  number: "7",
  direction: "Invented Directions on Lamps, 2025",
  reference: "INV/2025/1",
  headings: ["Chapter II", "Lamps"],
  status: "in_force",
  starts_on: "2025-11-28",
  ends_on: null,
  pieces: [
    { kind: "rule", text: "First words. " },
    { kind: "quote", text: "A bank shall light a lamp." },
    { kind: "left_out", text: "" },
    { kind: "rule", text: "Last words." },
  ],
};
const ANSWERED: Answer = {
  answer_id: ID,
  state: "answered",
  reason: null,
  release_id: "2026.01",
  entity_type: "commercial_bank",
  as_of: "2026-12-23",
  is_partial: false,
  claims: [{ text: "Banks must light a lamp.", paragraphs: [0], changes_on: null }],
  conditions: [],
  checks_passed: ["id", "scope", "quote", "numbers", "duty", "exceptions", "length", "support"],
  paragraphs: [PARAGRAPH],
  has_rule_text: true,
};
const REFUSED: Answer = {
  ...ANSWERED,
  state: "refused",
  reason: "weak_evidence",
  claims: [],
  checks_passed: [],
  paragraphs: [{ ...PARAGRAPH, pieces: [{ kind: "rule", text: "A bank shall light a lamp." }] }],
};

const error = (status: number, code: string) => () =>
  Response.json({ error: { code, message: "", request_id: "" } }, { status });
const accepted = () => Response.json({ answer_id: ID, state: "queued" }, { status: 202 });
const inState = (state: Answer["state"]) => () =>
  Response.json({ ...ANSWERED, state, claims: [], checks_passed: [], paragraphs: [] });

type Reply = () => Response | Promise<Response>;
let meta: Reply;
/** What the API answers, one after the other. The last one is repeated. */
let posts: Reply[];
let gets: Reply[];
let sent: Question[];
let polls: number[];

const turnstile = { render: vi.fn(), reset: vi.fn(), remove: vi.fn() };
interface WidgetOptions {
  action: string;
  sitekey: string;
  callback: (token: string) => void;
  "expired-callback": () => void;
}
const widget = () => turnstile.render.mock.lastCall?.[1] as WidgetOptions;

beforeEach(() => {
  vi.useFakeTimers();
  meta = () => Response.json(META);
  posts = [accepted];
  gets = [() => Response.json(ANSWERED)];
  sent = [];
  polls = [];
  turnstile.render.mockReturnValue("widget");
  window.turnstile = turnstile;
  const next = (replies: Reply[]) => (replies.length > 1 ? replies.shift() : replies[0]);
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    if (path === "/api/v1/meta") return meta();
    if (init.method === "POST" && path === "/api/v1/questions") {
      sent.push(JSON.parse(init.body as string) as Question);
      return next(posts)?.();
    }
    if (path !== `/api/v1/answers/${ID}`) throw new Error(path);
    polls.push(performance.now() / 1000);
    return next(gets)?.();
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  delete window.turnstile;
  document.head.replaceChildren();
});

async function pass(seconds: number): Promise<void> {
  await act(() => vi.advanceTimersByTimeAsync(seconds * 1000));
}

const box = () => screen.getByLabelText<HTMLTextAreaElement>("Question");
const progress = () => screen.getByRole("status", { name: "Your question" }).textContent;
const alerts = () => screen.queryAllByRole("alert").map(({ textContent }) => textContent);

function type(question: string): void {
  fireEvent.change(box(), { target: { value: question } });
}

async function press(): Promise<void> {
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
  await pass(0);
}

async function open(): Promise<void> {
  render(<AskPage />);
  await pass(0);
}

function solve(token = "token-1"): void {
  act(() => {
    widget().callback(token);
  });
}

/** Open the page, fill in the form, and ask. */
async function ask(question = "Must banks light a lamp?"): Promise<void> {
  await open();
  solve();
  fireEvent.click(screen.getByLabelText("Commercial bank"));
  type(question);
  await press();
}

it.each([
  ["Ask", AskPage],
  ["How it works and its limits", HowPage],
])("has the disclaimer, the source and the date on the page %s", async (name, Page) => {
  render(<Page />);
  await pass(0);
  const text = document.body.textContent;
  expect(text).toContain("This is a student project.");
  expect(text).toContain("not affiliated with the Reserve Bank of India");
  expect(text).toContain("not legal advice");
  expect(text).toContain("Source: Reserve Bank of India");
  expect(text).toContain("were read from its site on 20 December 2026");
  expect(text).not.toContain("Demo");
  const current = screen.getByRole("link", { current: "page" });
  expect(current.textContent).toBe(name);
});

it("links only to RBI's home page and to its own pages", async () => {
  await ask();
  const addresses = screen.getAllByRole("link").map((link) => link.getAttribute("href") ?? "");
  const outside = addresses.filter((address) => !/^[/#]/.test(address));
  expect(new Set(outside)).toEqual(new Set(["https://www.rbi.org.in/"]));
  // Every link inside the page leads somewhere.
  for (const address of addresses.filter((each) => each.startsWith("#"))) {
    expect(document.getElementById(address.slice(1))).not.toBeNull();
  }
});

it("states the limits of this version", async () => {
  render(<HowPage />);
  await pass(0);
  const text = document.body.textContent;
  for (const limit of [
    "Only 8 Directions",
    "No annexes",
    "No older texts",
    "No measured accuracy yet",
  ]) {
    expect(text).toContain(limit);
  }
  expect(text).toContain("Know Your Customer");
  expect(text).toContain("It keeps a code made from it");
});

it("chooses no type of institution, and today's date in India", async () => {
  await open();
  const choices = screen.getAllByRole<HTMLInputElement>("radio");
  expect(choices).toHaveLength(4);
  expect(choices.some(({ checked }) => checked)).toBe(false);
  expect(screen.getByLabelText<HTMLInputElement>("Date").value).toBe("2026-12-23");
});

it("says how many questions were left when the page loaded", async () => {
  await open();
  expect(document.body.textContent).toContain(
    "When this page loaded, 16 questions were left today for all visitors.",
  );
});

it("asks for the type of institution first", async () => {
  await open();
  solve();
  type("Must banks light a lamp?");
  await press();
  expect(alerts()).toEqual(["Choose a type of institution."]);
  expect(document.activeElement).toBe(screen.getByLabelText("Commercial bank"));
  expect(sent).toEqual([]);
});

it("counts whole characters, and doesn't send too many", async () => {
  await open();
  solve();
  fireEvent.click(screen.getByLabelText("Commercial bank"));
  type("😀".repeat(500));
  expect(screen.getByText("500 of 500 characters")).toBeTruthy();
  type("😀".repeat(501));
  expect(screen.getByText("501 of 500 characters: too long")).toBeTruthy();
  await press();
  expect(alerts()).toEqual(["Use at most 500 characters."]);
  type("   ");
  await press();
  expect(alerts()).toEqual(["Write a question first."]);
  expect(sent).toEqual([]);
});

it("warns about personal data, and says where the question goes", async () => {
  await open();
  const hint = document.getElementById("question-hint")?.textContent;
  expect(hint).toContain("Don’t type personal, customer or confidential information.");
  expect(hint).toContain("Cloudflare");
  expect(box().getAttribute("aria-describedby")).toContain("question-hint");
});

it("sends the question once, with a token and a key", async () => {
  await ask();
  expect(widget()).toMatchObject({ sitekey: META.turnstile_site_key, action: "ask" });
  expect(sent).toHaveLength(1);
  expect(sent[0]).toEqual({
    question: "Must banks light a lamp?",
    entity_type: "commercial_bank",
    as_of: "2026-12-23",
    is_confirmed: false,
    turnstile_token: "token-1",
    idempotency_key: expect.stringMatching(/^[0-9a-f-]{36}$/) as string,
  });
  expect(turnstile.reset).toHaveBeenCalledExactlyOnceWith("widget");
});

it("doesn't send a question without a token, or with one that expired", async () => {
  await open();
  fireEvent.click(screen.getByLabelText("Commercial bank"));
  type("Must banks light a lamp?");
  await press();
  expect(alerts()[0]).toContain("The check against bots isn’t finished yet.");
  solve();
  act(() => {
    widget()["expired-callback"]();
  });
  await press();
  expect(sent).toEqual([]);
});

it("loads the check against bots only from Cloudflare", async () => {
  delete window.turnstile;
  await open();
  const scripts = [...document.head.querySelectorAll("script")];
  expect(scripts.map(({ src }) => src)).toEqual([
    "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit",
  ]);
  scripts[0]?.dispatchEvent(new Event("error"));
  await pass(0);
  fireEvent.click(screen.getByLabelText("Commercial bank"));
  type("Must banks light a lamp?");
  await press();
  expect(alerts()[0]).toContain("The check against bots didn’t load.");
  expect(box().value).toBe("Must banks light a lamp?");
});

it("shows the steps, and asks every 3 seconds, and more slowly after 30", async () => {
  gets = [inState("searching")];
  await ask();
  expect(progress()).toBe("Step 3 of 5: Searching the rules in force on this date.");
  await pass(60);
  const gaps = polls.slice(1).map((time, at) => Math.round(time - (polls[at] ?? 0)));
  expect(gaps).toEqual([...Array<number>(10).fill(3), ...Array<number>(5).fill(6)]);
  // The Worker allows 30 requests in 60 seconds.
  expect(polls.length).toBeLessThan(30);
  gets = [() => Response.json(ANSWERED)];
  await pass(6);
  expect(progress()).toBe("");
  expect(screen.getByRole("heading", { name: "Answer" })).toBe(document.activeElement);
});

it("waits a minute after too many requests, and tolerates a lost one", async () => {
  gets = [
    error(429, "too_many_requests"),
    () => Promise.reject(new TypeError("Failed to fetch")),
    () => Response.json(ANSWERED),
  ];
  await ask();
  await pass(59);
  expect(polls).toHaveLength(1);
  await pass(10);
  expect(screen.getByRole("heading", { name: "Answer" })).toBeTruthy();
});

it("stops waiting for an answer that never comes", async () => {
  gets = [inState("writing")];
  await ask();
  await pass(250);
  expect(alerts()[0]).toContain("The answer didn’t arrive.");
  const { length } = polls;
  await pass(600);
  expect(polls).toHaveLength(length);
});

it("shows claims, labelled as written by an AI, beside the exact paragraphs", async () => {
  await ask();
  const claims = screen.getByRole("region", { name: "AI-written summary" });
  expect(claims.textContent).toContain("Banks must light a lamp.");
  expect(within(claims).getByRole("link", { name: "paragraph 7" })).toBeTruthy();
  const checks = within(claims).getByRole("heading", { name: "Checks that passed" }).parentElement;
  expect(checks?.querySelectorAll("li")).toHaveLength(8);
  const card = screen.getByRole("article", { name: "Paragraph 7" });
  expect(card.textContent).toContain("Invented Directions on Lamps, 2025, INV/2025/1");
  expect(card.textContent).toContain("In force on this date");
  expect(card.textContent).toContain("Started on 28 November 2025.");
  expect(card.textContent).toContain("Source: Reserve Bank of India");
  expect(card.querySelector("blockquote")?.textContent).toBe(
    "First words. A bank shall light a lamp. [A part that doesn’t apply on this date is left out.] Last words.",
  );
  expect(card.querySelector("mark")?.textContent).toBe("A bank shall light a lamp.");
  expect(document.body.textContent).not.toMatch(/\d\s*%|confiden(ce|t )/i);
});

it("shows a date on which the rule changes, conditions and a partial answer", async () => {
  gets = [
    () =>
      Response.json({
        ...ANSWERED,
        is_partial: true,
        conditions: ["Only at night."],
        claims: [{ ...ANSWERED.claims[0], changes_on: "2027-04-01" }],
        paragraphs: [{ ...PARAGRAPH, ends_on: "2027-04-01" }],
      }),
  ];
  await ask();
  const text = document.body.textContent;
  expect(text).toContain("This rule changes on 1 April 2027.");
  expect(text).toContain("Ends on 1 April 2027.");
  expect(text).toContain("Only at night.");
  expect(text).toContain("only a part of your question");
});

it("says why it refuses, what to try, and shows the closest paragraphs", async () => {
  gets = [() => Response.json(REFUSED)];
  await ask();
  expect(screen.getByRole("heading", { name: "No answer" })).toBeTruthy();
  const text = document.body.textContent;
  expect(text).toContain("found no paragraph that proves an answer well enough");
  expect(text).toContain("Ask about one thing at a time");
  const closest = screen.getByRole("region", { name: "The closest paragraphs" });
  expect(closest.textContent).toContain("A bank shall light a lamp.");
  expect(text).not.toContain("AI-written summary");
});

it("says when the rule text is switched off", async () => {
  const paragraphs = [{ ...PARAGRAPH, pieces: null }];
  gets = [
    () =>
      Response.json({
        ...ANSWERED,
        claims: [],
        checks_passed: [],
        paragraphs,
        has_rule_text: false,
      }),
  ];
  await ask();
  expect(document.body.textContent).toContain("The text of the rules is switched off");
  expect(document.querySelector("blockquote")).toBeNull();
});

it.each([
  ["failed", "stopped", "The answer failed", "stopped before the answer was ready"],
  ["limit_reached", "visitor_hour", "A limit was reached", "5 questions in the last hour"],
] as const)("explains the state %s", async (state, reason, title, why) => {
  gets = [() => Response.json({ ...REFUSED, state, reason, paragraphs: [] })];
  await ask();
  expect(screen.getByRole("heading", { name: title })).toBeTruthy();
  expect(document.body.textContent).toContain(why);
  expect(box().value).toBe("Must banks light a lamp?");
});

it("shows HTML from a visitor, a model and the database as plain text", async () => {
  const html = '<img src="x" onerror="run()"><script>run()</script><a href="//evil.example">x</a>';
  gets = [
    () =>
      Response.json({
        ...ANSWERED,
        conditions: [html],
        claims: [{ text: html, paragraphs: [0], changes_on: null }],
        paragraphs: [
          {
            ...PARAGRAPH,
            number: html,
            direction: html,
            reference: html,
            headings: [html],
            pieces: [{ kind: "quote", text: html }],
          },
        ],
      }),
  ];
  await ask(html);
  expect(sent[0]?.question).toBe(html);
  expect(document.querySelector("blockquote")?.textContent).toBe(html);
  expect(document.querySelector('#root img, img, [onerror], a[href*="evil"]')).toBeNull();
  expect(document.body.querySelector("script")).toBeNull();
  expect(document.body.textContent.split(html).length).toBeGreaterThan(6);
});

it("refuses an answer in an unexpected shape", async () => {
  gets = [() => Response.json({ ...ANSWERED, paragraphs: [] })];
  await ask();
  await pass(250);
  expect(document.body.textContent).not.toContain("AI-written summary");
  expect(alerts()[0]).toContain("The answer didn’t arrive.");
});

it("keeps the question in the box while the service wakes up", async () => {
  meta = error(503, "waking");
  await open();
  fireEvent.click(screen.getByLabelText("Commercial bank"));
  type("Must banks light a lamp?");
  await press();
  expect(alerts()[0]).toContain("still waking up");
  expect(sent).toEqual([]);
  meta = () => Response.json(META);
  await pass(10);
  expect(box().value).toBe("Must banks light a lamp?");
  expect(screen.getByLabelText<HTMLInputElement>("Commercial bank").checked).toBe(true);
  solve();
  await press();
  expect(sent).toHaveLength(1);
});

it("sends the same question again when the service has fallen asleep", async () => {
  posts = [error(503, "waking"), error(503, "waking"), accepted];
  await ask();
  expect(progress()).toContain("waking up");
  expect(box().value).toBe("Must banks light a lamp?");
  await pass(5);
  expect(sent).toHaveLength(3);
  // One token and one key, so that it can't count twice.
  expect(new Set(sent.map((each) => JSON.stringify(each))).size).toBe(1);
  expect(screen.getByRole("heading", { name: "Answer" })).toBeTruthy();
});

it("gives up after 90 seconds, and uses the same key for the next try", async () => {
  posts = [error(503, "waking")];
  await ask();
  await pass(100);
  expect(alerts()[0]).toContain("didn’t wake up in time");
  expect(box().value).toBe("Must banks light a lamp?");
  posts = [accepted];
  solve("token-2");
  await press();
  expect(sent.at(-1)).toEqual({ ...sent[0], turnstile_token: "token-2" });
});

it.each<[string, Reply, string]>([
  ["a failed bot check", error(403, "bot_check_failed"), "check against bots didn’t pass"],
  ["a switch", error(503, "asking_is_off"), "can’t be asked right now"],
  ["too many requests", error(429, "too_many_requests"), "Wait a minute"],
  ["another error", error(502, "bad_gateway"), "can’t be used"],
  ["no connection", () => Promise.reject(new TypeError("Failed")), "Check your connection"],
])("keeps the question after %s, and needs a new token", async (_, reply, message) => {
  posts = [reply];
  await ask();
  expect(alerts()).toHaveLength(1);
  expect(alerts()[0]).toContain(message);
  expect(box().value).toBe("Must banks light a lamp?");
  expect(turnstile.reset).toHaveBeenCalledTimes(1);
  await press();
  expect(sent).toHaveLength(1);
});

it("lets the visitor choose when the question names another type", async () => {
  const stop = { problem: "other_entity", message: "Which one do you mean?", named: ["nbfc"] };
  posts = [() => Response.json({ stop }, { status: 422 }), accepted];
  await ask("Must an NBFC light a lamp?");
  const region = screen.getByRole("region", { name: "Your question wasn’t sent on" });
  expect(region.textContent).toContain("Which one do you mean?");
  const choices = within(region).getAllByRole<HTMLButtonElement>("button");
  expect(choices.map(({ textContent }) => textContent)).toEqual([
    "Commercial bank",
    "Non-banking financial company (NBFC)",
  ]);
  expect(choices.every(({ disabled }) => disabled)).toBe(true);
  solve("token-2");
  fireEvent.click(within(region).getByRole("button", { name: /NBFC/ }));
  await pass(0);
  expect(sent[1]).toMatchObject({
    entity_type: "nbfc",
    is_confirmed: true,
    turnstile_token: "token-2",
  });
  expect(sent[1]?.idempotency_key).not.toBe(sent[0]?.idempotency_key);
  expect(screen.getByLabelText<HTMLInputElement>(/NBFC/).checked).toBe(true);
});

it("shows why a question with personal data goes no further", async () => {
  const stop = { problem: "personal_data", message: "Take out the PAN.", named: [] };
  posts = [() => Response.json({ stop }, { status: 422 })];
  await ask();
  expect(document.body.textContent).toContain("Take out the PAN.");
  expect(polls).toEqual([]);
});

it("has no form while questions are off, and the rest works", async () => {
  meta = () => Response.json({ ...META, takes_questions: false, turnstile_site_key: null });
  await open();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(document.body.textContent).toContain("Questions can’t be asked right now.");
  expect(document.body.textContent).toContain("20 December 2026");
  expect(turnstile.render).not.toHaveBeenCalled();
});

it("labels the demo, and never calls an invented rule one of RBI's", async () => {
  meta = () => Response.json({ ...META, is_demo: true });
  await ask();
  expect(document.body.textContent).toContain("Demo: these rules are invented");
  const card = screen.getByRole("article", { name: "Paragraph 7" });
  expect(card.textContent).toContain("Source: invented for this demo");
  expect(card.textContent).toContain("An invented Direction (cb-lamps-2025/7)");
  expect(document.body.textContent).not.toMatch(/Source: Reserve Bank|read from its site/);
  expect(card.textContent).not.toMatch(/Reserve Bank|Invented Directions on Lamps/);
});

it.each<[string, () => Promise<void>]>([
  ["the empty form", open],
  ["an answer", ask],
  [
    "a refusal",
    () => {
      gets = [() => Response.json(REFUSED)];
      return ask();
    },
  ],
  [
    "a mistake in the form",
    async () => {
      await open();
      await press();
    },
  ],
  [
    "the page about limits",
    async () => {
      render(<HowPage />);
      await pass(0);
    },
  ],
])("has no accessibility faults that axe can find in %s", async (_, show) => {
  await show();
  vi.useRealTimers();
  // jsdom doesn't draw, so axe can't measure contrast here.
  const rules = { "color-contrast": { enabled: false } };
  const { violations } = await axe.run(document.body, { rules });
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
});
