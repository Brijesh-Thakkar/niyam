/** Settings of the Worker. It never signs with a bad key (SEC-22). */

const MIN_KEY_BYTES = 32;
const SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify";

/** What Cloudflare passes in. Everything can be missing, so nothing is assumed. */
export interface Env {
  /** A secret, shared with the API. */
  EDGE_SIGNING_KEY?: string | undefined;
  API_ORIGIN?: string | undefined;
  /** Cloudflare's rate limiter, set up in wrangler.jsonc. */
  VISITOR_LIMIT?: RateLimiter | undefined;
  /** From the Turnstile widget. Without both, no question is taken, and the rest works. */
  TURNSTILE_SITE_KEY?: string | undefined;
  /** A secret. It stays in the Worker. */
  TURNSTILE_SECRET_KEY?: string | undefined;
  /** Another address than Cloudflare's, for `make site-demo`. It only works locally. */
  SITEVERIFY_URL?: string | undefined;
  /** "true" only in local development. Never set it in wrangler.jsonc. */
  LOCAL_DEVELOPMENT?: string | undefined;
}

/** The part of Cloudflare's rate limiting binding that we use. */
export interface RateLimiter {
  limit(options: { key: string }): Promise<{ success: boolean }>;
}

export interface Turnstile {
  siteKey: string;
  secret: string;
  verifyUrl: string;
  /** Cloudflare's published test keys, which pass everyone. */
  isTest: boolean;
}

export interface Settings {
  signingKey: Uint8Array<ArrayBuffer>;
  apiOrigin: string;
  /** Or the reason why the check against bots can't be used. */
  turnstile: Turnstile | string;
  isLocal: boolean;
}

/** A setting is not usable. The message names the problem and never the value. */
export class SettingsError extends Error {}

/** Read the settings, or throw a `SettingsError`. */
export function loadSettings(env: Env): Settings {
  const isLocal = env.LOCAL_DEVELOPMENT === "true";
  return {
    signingKey: readKey(env.EDGE_SIGNING_KEY),
    apiOrigin: readOrigin(env.API_ORIGIN, isLocal),
    turnstile: readTurnstile(env, isLocal),
    isLocal,
  };
}

/** This never throws, because a visitor can do everything else without it. */
function readTurnstile(env: Env, isLocal: boolean): Turnstile | string {
  const { TURNSTILE_SITE_KEY: siteKey, TURNSTILE_SECRET_KEY: secret, SITEVERIFY_URL: other } = env;
  if (!siteKey || !secret) return "turnstile_missing";
  // Real keys start with 0x. Cloudflare's test keys start with 1x, 2x and 3x, and check nothing.
  const allowed = isLocal ? /^[0-3]x[\w-]{20,100}$/ : /^0x[\w-]{20,100}$/;
  if (!allowed.test(siteKey) || !allowed.test(secret)) return "turnstile_not_valid";
  return {
    siteKey,
    secret,
    verifyUrl: isLocal && other?.startsWith("http://127.0.0.1:") ? other : SITEVERIFY_URL,
    isTest: isLocal && !secret.startsWith("0x"),
  };
}

function readKey(value: string | undefined): Uint8Array<ArrayBuffer> {
  if (!value) throw new SettingsError("signing_key_missing");
  if (!/^(?:[0-9a-f]{2})+$/i.test(value)) throw new SettingsError("signing_key_not_hex");
  const key = Uint8Array.fromHex(value);
  if (key.length < MIN_KEY_BYTES) throw new SettingsError("signing_key_too_short");
  // Every example key in this repository repeats a pattern of at most 4 bytes. A random key can't.
  if (key.every((byte, index) => byte === key[index % 4])) {
    throw new SettingsError("signing_key_is_an_example");
  }
  return key;
}

function readOrigin(value: string | undefined, isLocal: boolean): string {
  if (!value) throw new SettingsError("api_origin_missing");
  const url = URL.parse(value);
  if (!url) throw new SettingsError("api_origin_not_valid");
  const isLocalHttp = isLocal && url.protocol === "http:" && url.hostname === "127.0.0.1";
  if (url.protocol !== "https:" && !isLocalHttp) throw new SettingsError("api_origin_not_https");
  // Only a scheme, host and port: anything more would change the path that is signed.
  if (url.origin !== value) throw new SettingsError("api_origin_not_valid");
  return value;
}
