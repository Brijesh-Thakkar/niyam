import { expect, it } from "vitest";

import { isMeta, isSiteMeta } from "../src/meta.ts";

const RELEASE = {
  release_id: "2026.12",
  corpus_date: "2026-12-20",
  topics: ["Know Your Customer"],
  entity_types: ["commercial_bank", "nbfc"],
};
const META = {
  service: "niyam-api",
  today_ist: "2026-12-23",
  database: "ok",
  release: RELEASE,
  takes_questions: true,
  questions_left_today: 16,
  is_demo: false,
};

it("accepts exactly the expected fields", () => {
  expect(isMeta(META)).toBe(true);
  expect(isMeta({ ...META, release: null })).toBe(true);
  expect(isMeta({ ...META, today_ist: "2028-02-29" })).toBe(true);
  expect(isSiteMeta({ ...META, turnstile_site_key: null })).toBe(true);
  expect(isSiteMeta(META)).toBe(false);
});

it.each([
  ["nothing", null],
  ["text", "niyam-api"],
  ["a list", []],
  ["a missing field", { ...META, release: undefined }],
  ["an unknown field", { ...META, extra: 1 }],
  ["another service", { ...META, service: "other" }],
  ["a database that is down", { ...META, database: "down" }],
  ["a release that is only a name", { ...META, release: "2026.1" }],
  ["a release with an unknown field", { ...META, release: { ...RELEASE, extra: 1 } }],
  ["an unknown institution", { ...META, release: { ...RELEASE, entity_types: ["bank"] } }],
  ["a topic that isn't text", { ...META, release: { ...RELEASE, topics: [1] } }],
  ["a count below zero", { ...META, questions_left_today: -1 }],
  ["half a question", { ...META, questions_left_today: 1.5 }],
  ["a switch that is text", { ...META, takes_questions: "true" }],
  ["a date that is a number", { ...META, today_ist: 20261223 }],
  ["a date in another format", { ...META, today_ist: "23-12-2026" }],
  ["a date with a time", { ...META, today_ist: "2026-12-23T00:00:00Z" }],
  ["a month that doesn't exist", { ...META, today_ist: "2026-13-01" }],
  ["a day that doesn't exist", { ...META, today_ist: "2026-02-30" }],
])("refuses %s", (_, value) => {
  expect(isMeta(value)).toBe(false);
});
