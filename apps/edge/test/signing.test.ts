import { describe, expect, it } from "vitest";

import contract from "../../../contracts/request-signing/vectors.json";
import { newNonce, sign, signedHeaders, signedText } from "../src/signing.ts";

const cases = contract.cases.flatMap((vector) =>
  vector.signed_text === undefined ? [] : [{ ...vector, signed_text: vector.signed_text }],
);

function header(vector: { headers: string[][] }, name: string): string {
  const value = vector.headers.find(([key]) => key === name)?.[1];
  if (value === undefined) throw new Error(`the vector has no ${name}`);
  return value;
}

describe("the shared test vectors", () => {
  it("include cases for a signer", () => {
    expect(cases.length).toBeGreaterThanOrEqual(9);
  });

  it.each(cases)("$name", async (vector) => {
    const parts = { ...vector.request, body: new TextEncoder().encode(vector.request.body) };
    const stamp = {
      clientIp: header(vector, "X-Niyam-Client-IP"),
      timestamp: Number(header(vector, "X-Niyam-Timestamp")),
      nonce: header(vector, "X-Niyam-Nonce"),
    };
    const key = Uint8Array.fromHex(vector.signed_with_hex);

    expect(await signedText(parts, stamp)).toBe(vector.signed_text);
    expect(await sign(key, parts, stamp)).toBe(header(vector, "X-Niyam-Signature"));
    expect(Object.entries(await signedHeaders(key, parts, stamp))).toEqual(vector.headers);
  });
});

describe("newNonce", () => {
  it("is 32 lowercase hex characters, and new each time", () => {
    const nonces = Array.from({ length: 100 }, newNonce);
    for (const nonce of nonces) expect(nonce).toMatch(/^[0-9a-f]{32}$/);
    expect(new Set(nonces).size).toBe(nonces.length);
  });
});
