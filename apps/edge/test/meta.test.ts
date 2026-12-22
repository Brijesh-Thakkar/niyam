import { expect, it } from "vitest";

import { parseMeta } from "../src/meta.ts";

const META = { service: "niyam-api", today_ist: "2026-12-23", database: "ok", release: null };

it("accepts exactly the expected fields", () => {
  expect(parseMeta(META)).toEqual(META);
  expect(parseMeta({ ...META, today_ist: "2028-02-29" })).toBeDefined();
});

it.each([
  ["nothing", null],
  ["text", "niyam-api"],
  ["a list", []],
  ["a missing field", { ...META, release: undefined }],
  ["an unknown field", { ...META, extra: 1 }],
  ["another service", { ...META, service: "other" }],
  ["a database that is down", { ...META, database: "down" }],
  ["a release, before any exists", { ...META, release: "2026.1" }],
  ["a date that is a number", { ...META, today_ist: 20261223 }],
  ["a date in another format", { ...META, today_ist: "23-12-2026" }],
  ["a date with a time", { ...META, today_ist: "2026-12-23T00:00:00Z" }],
  ["a month that doesn't exist", { ...META, today_ist: "2026-13-01" }],
  ["a day that doesn't exist", { ...META, today_ist: "2026-02-30" }],
])("refuses %s", (_, value) => {
  expect(parseMeta(value)).toBeUndefined();
});
