/** Reads a body from outside: never more than a limit, and only as JSON. */

/** Return the text, or undefined as soon as it is known to be too large. */
export async function readLimited(
  message: Request | Response,
  most: number,
): Promise<string | undefined> {
  const decoder = new TextDecoder();
  let text = "";
  let size = 0;
  const body: ReadableStream<Uint8Array> | null = message.body;
  for await (const chunk of body ?? []) {
    size += chunk.byteLength;
    // Leaving the loop also cancels the rest of the body.
    if (size > most) return undefined;
    text += decoder.decode(chunk, { stream: true });
  }
  return text + decoder.decode();
}

export function isJson(message: Request | Response): boolean {
  return /^application\/json(?:\s*;|$)/i.test(message.headers.get("Content-Type") ?? "");
}

/** Return the value, or undefined if there is no text or it isn't JSON. */
export function parseJson(text: string | undefined): unknown {
  if (text === undefined) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/** Return the value, or undefined if it is too large or isn't JSON. */
export async function readJson(message: Request | Response, most: number): Promise<unknown> {
  return parseJson(await readLimited(message, most));
}
