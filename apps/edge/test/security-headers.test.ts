import { expect, it } from "vitest";

import { headersFile, SECURITY_HEADERS } from "../src/security-headers.ts";

it("sets the headers that SEC-17 asks for", () => {
  expect(SECURITY_HEADERS).toEqual({
    "Content-Security-Policy":
      "default-src 'none'; script-src 'self' https://challenges.cloudflare.com; " +
      "frame-src https://challenges.cloudflare.com; " +
      "style-src 'self'; img-src 'self'; font-src 'self'; " +
      "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
  });
});

it("writes the same headers to the _headers file", () => {
  const [pattern, ...lines] = headersFile().trimEnd().split("\n");
  expect(pattern).toBe("/*");
  const written = lines.map((line) => /^ {2}([\w-]+): (.+)$/.exec(line)?.slice(1));
  expect(written).toEqual(Object.entries(SECURITY_HEADERS));
});
