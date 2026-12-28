import { describe, expect, it } from "vitest";

import { loadSettings, SettingsError } from "../src/settings.ts";

const KEY = crypto.getRandomValues(new Uint8Array(32)).toHex();
const GOOD = { EDGE_SIGNING_KEY: KEY, API_ORIGIN: "https://api.example" };

function reasonFor(env: Parameters<typeof loadSettings>[0]): string {
  try {
    loadSettings(env);
  } catch (error) {
    if (!(error instanceof SettingsError)) throw error;
    for (const value of Object.values(env)) {
      if (value) expect(error.message).not.toContain(value);
    }
    return error.message;
  }
  return "accepted";
}

describe("loadSettings", () => {
  it("accepts a strong key and an https API", () => {
    expect(loadSettings(GOOD)).toEqual({
      signingKey: Uint8Array.fromHex(KEY),
      apiOrigin: "https://api.example",
      isLocal: false,
      turnstile: "turnstile_missing",
    });
  });

  it.each([
    ["missing", undefined, "signing_key_missing"],
    ["empty", "", "signing_key_missing"],
    ["not hex", "z".repeat(64), "signing_key_not_hex"],
    ["an odd number of digits", `${KEY}a`, "signing_key_not_hex"],
    ["31 bytes", KEY.slice(2), "signing_key_too_short"],
    ["one repeated byte", "ab".repeat(32), "signing_key_is_an_example"],
    ["the one in .env.example", "deadbeef".repeat(8), "signing_key_is_an_example"],
    ["the one in .env.example, in capitals", "DEADBEEF".repeat(8), "signing_key_is_an_example"],
    ["a test vector's", "0102".repeat(16), "signing_key_is_an_example"],
  ])("refuses a key that is %s", (_, key, reason) => {
    expect(reasonFor({ ...GOOD, EDGE_SIGNING_KEY: key })).toBe(reason);
  });

  it.each([
    ["missing", undefined, "api_origin_missing"],
    ["not a URL", "api.example", "api_origin_not_valid"],
    ["with a path", "https://api.example/v1", "api_origin_not_valid"],
    ["with a trailing slash", "https://api.example/", "api_origin_not_valid"],
    ["with a password", "https://user:pass@api.example", "api_origin_not_valid"],
    ["plain http", "http://api.example", "api_origin_not_https"],
    ["plain http on this computer", "http://127.0.0.1:8000", "api_origin_not_https"],
    ["another protocol", "ftp://api.example", "api_origin_not_https"],
  ])("refuses an API address that is %s", (_, origin, reason) => {
    expect(reasonFor({ ...GOOD, API_ORIGIN: origin })).toBe(reason);
  });

  it("allows plain http in local development, but only to 127.0.0.1", () => {
    const local = { ...GOOD, LOCAL_DEVELOPMENT: "true" };
    expect(loadSettings({ ...local, API_ORIGIN: "http://127.0.0.1:8000" }).isLocal).toBe(true);
    expect(reasonFor({ ...local, API_ORIGIN: "http://api.example" })).toBe("api_origin_not_https");
    expect(reasonFor({ ...local, API_ORIGIN: "http://localhost:8000" })).toBe(
      "api_origin_not_https",
    );
  });

  it("treats anything but the exact word true as not local", () => {
    for (const value of ["", "1", "TRUE", "false"]) {
      expect(loadSettings({ ...GOOD, LOCAL_DEVELOPMENT: value }).isLocal).toBe(false);
    }
  });
});
