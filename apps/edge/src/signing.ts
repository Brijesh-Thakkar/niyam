/** Signs requests to the API, following contracts/request-signing/README.md (SEC-05). */

/** The parts of a request that a signature covers, exactly as they are sent. */
export interface RequestParts {
  method: string;
  /** Still percent-encoded. */
  path: string;
  /** Without the "?". Empty if there is none. */
  query: string;
  body: Uint8Array<ArrayBuffer>;
}

/** What makes each signature different, even for the same request. */
export interface Stamp {
  clientIp: string;
  /** Unix time in whole seconds. */
  timestamp: number;
  nonce: string;
}

/** Return 16 random bytes in hex. Never use one twice. */
export function newNonce(): string {
  return crypto.getRandomValues(new Uint8Array(16)).toHex();
}

/** Build the text that is signed. */
export async function signedText(parts: RequestParts, stamp: Stamp): Promise<string> {
  const bodyHash = new Uint8Array(await crypto.subtle.digest("SHA-256", parts.body));
  return [
    parts.method,
    parts.path,
    parts.query,
    bodyHash.toHex(),
    stamp.clientIp,
    String(stamp.timestamp),
    stamp.nonce,
  ].join("\n");
}

/** Return the HMAC-SHA256 of the signed text, in lowercase hex. */
export async function sign(
  key: Uint8Array<ArrayBuffer>,
  parts: RequestParts,
  stamp: Stamp,
): Promise<string> {
  const algorithm = { name: "HMAC", hash: "SHA-256" };
  const hmacKey = await crypto.subtle.importKey("raw", key, algorithm, false, ["sign"]);
  const text = new TextEncoder().encode(await signedText(parts, stamp));
  return new Uint8Array(await crypto.subtle.sign("HMAC", hmacKey, text)).toHex();
}

/** Return the four headers that the API checks. */
export async function signedHeaders(
  key: Uint8Array<ArrayBuffer>,
  parts: RequestParts,
  stamp: Stamp,
): Promise<Record<string, string>> {
  return {
    "X-Niyam-Timestamp": String(stamp.timestamp),
    "X-Niyam-Nonce": stamp.nonce,
    "X-Niyam-Client-IP": stamp.clientIp,
    "X-Niyam-Signature": await sign(key, parts, stamp),
  };
}
