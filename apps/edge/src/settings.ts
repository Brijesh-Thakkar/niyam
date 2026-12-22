/** Settings of the Worker. It never signs with a bad key (SEC-22). */

const MIN_KEY_BYTES = 32;

/** What Cloudflare passes in. Everything can be missing, so nothing is assumed. */
export interface Env {
  /** A secret, shared with the API. */
  EDGE_SIGNING_KEY?: string | undefined;
  API_ORIGIN?: string | undefined;
  /** Cloudflare's rate limiter, set up in wrangler.jsonc. */
  VISITOR_LIMIT?: RateLimiter | undefined;
  /** "true" only in local development. Never set it in wrangler.jsonc. */
  LOCAL_DEVELOPMENT?: string | undefined;
}

/** The part of Cloudflare's rate limiting binding that we use. */
export interface RateLimiter {
  limit(options: { key: string }): Promise<{ success: boolean }>;
}

export interface Settings {
  signingKey: Uint8Array<ArrayBuffer>;
  apiOrigin: string;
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
    isLocal,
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
