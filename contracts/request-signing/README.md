# Request signing

The edge Worker signs every request it sends to the API. The API refuses everything else, except `GET /healthz` (SEC-05). Both sides test against [vectors.json](vectors.json), so a change here must change both.

## Headers

Each one must appear exactly once.

| Header | Format |
|---|---|
| `X-Niyam-Timestamp` | Unix time in whole seconds, digits only, no leading zero |
| `X-Niyam-Nonce` | 32 lowercase hex characters, new and random for every request |
| `X-Niyam-Client-IP` | The visitor's IPv4 or IPv6 address, without a zone or port |
| `X-Niyam-Signature` | 64 lowercase hex characters |

## Signed text

Join these seven values with a single line feed (`\n`), with none at the end:

1. Method, in capitals
2. Path, exactly as sent: still percent-encoded
3. Query string, exactly as sent, without the `?`. Empty if there is none.
4. SHA-256 of the body, in lowercase hex. An empty body has a hash too.
5. Client IP, exactly as in the header
6. Timestamp, exactly as in the header
7. Nonce

The signature is the HMAC-SHA256 of that text, in lowercase hex. Never decode, sort or tidy the path or query before signing.

## Keys

`EDGE_SIGNING_KEY` is hex, and decodes to at least 32 random bytes. The HMAC uses the decoded bytes. During a rotation the API also accepts `EDGE_SIGNING_KEY_PREVIOUS`. The Worker always signs with the current key.

## What the API checks, in order

1. Every header is present once and has the right format.
2. The timestamp is at most 60 seconds old and at most 5 seconds ahead.
3. The signature matches, compared in constant time.
4. The nonce hasn't been used before. This is the only check that uses the database.

Every failure returns the same 401 response. Only the API's log says which check failed.

## Test vectors

Each case has the API's keys (`keys_hex`), the time on its clock (`now`), and the request. `body` is UTF-8 text. `expected` is `accepted` or the reason for refusal.

- A signer should use the cases that have `signed_text`: check that it builds the same text and the same signature with the key in `signed_with_hex`.
- A verifier should use every case.

The keys are deliberately simple patterns. Never use them outside tests. Replays aren't listed, because refusing them needs stored state.
