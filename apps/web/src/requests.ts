/** Sends one request to our own Worker, and never waits forever. */

const TIMEOUT_SECONDS = 15;
/** For a question, the Worker waits up to 10 seconds for Cloudflare, and then 10 for the API. */
const QUESTION_TIMEOUT_SECONDS = 25;

export interface Reply {
  status: number;
  /** Undefined if there was no answer, or if it isn't JSON. */
  body: unknown;
  /** The word for an error, if there is one. */
  code: string | undefined;
}

/** Return status 0 if there was no usable answer. */
export async function send(path: string, stop: AbortSignal, question?: object): Promise<Reply> {
  const timeout = new AbortController();
  const seconds = question ? QUESTION_TIMEOUT_SECONDS : TIMEOUT_SECONDS;
  const timer = setTimeout(() => {
    timeout.abort();
  }, seconds * 1000);
  try {
    stop.throwIfAborted();
    const response = await fetch(path, {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.any([stop, timeout.signal]),
      ...(question && {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(question),
      }),
    });
    const body: unknown = await response.json();
    return { status: response.status, body, code: codeOf(body) };
  } catch {
    return { status: 0, body: undefined, code: undefined };
  } finally {
    clearTimeout(timer);
  }
}

function codeOf(body: unknown): string | undefined {
  const { error } = (body ?? {}) as { error?: { code?: unknown } | null };
  return typeof error?.code === "string" ? error.code : undefined;
}

export function sleep(seconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, seconds * 1000));
}
