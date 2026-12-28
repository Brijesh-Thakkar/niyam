/**
 * Shows Cloudflare's check against bots, and keeps its token (SEC-27).
 *
 * https://developers.cloudflare.com/turnstile/get-started/client-side-rendering/
 */

import { TURNSTILE_ACTION } from "@niyam/edge/question";
import { type RefObject, useCallback, useEffect, useRef, useState } from "react";

const SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

interface TurnstileApi {
  render(container: HTMLElement, options: Record<string, unknown>): string | undefined;
  reset(widget: string): void;
  remove(widget: string): void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

export interface BotCheck {
  /** Undefined until the check has passed. Each token works for one question. */
  token: string | undefined;
  hasFailed: boolean;
  /** Get a new token, because the last one was used. */
  reset: () => void;
}

/** Return the place where Cloudflare draws its check, and the check. */
export function useBotCheck(siteKey: string | null): [RefObject<HTMLDivElement | null>, BotCheck] {
  const container = useRef<HTMLDivElement>(null);
  const widget = useRef<string>(undefined);
  const [token, setToken] = useState<string>();
  const [hasFailed, setHasFailed] = useState(false);

  useEffect(() => {
    if (siteKey === null) return;
    let isGone = false;
    const forget = () => {
      setToken(undefined);
    };
    const fail = () => {
      forget();
      setHasFailed(true);
    };
    loadScript().then(
      (turnstile) => {
        if (isGone || !container.current) return;
        widget.current = turnstile.render(container.current, {
          sitekey: siteKey,
          action: TURNSTILE_ACTION,
          size: "flexible",
          callback: (given: string) => {
            setToken(given);
            setHasFailed(false);
          },
          "expired-callback": forget,
          "error-callback": fail,
        });
      },
      () => {
        if (!isGone) fail();
      },
    );
    return () => {
      isGone = true;
      if (widget.current !== undefined) window.turnstile?.remove(widget.current);
      widget.current = undefined;
    };
  }, [siteKey]);

  const reset = useCallback(() => {
    setToken(undefined);
    if (widget.current !== undefined) window.turnstile?.reset(widget.current);
  }, []);
  return [container, { token, hasFailed, reset }];
}

/** The only script that isn't ours. The Content Security Policy allows no other address. */
async function loadScript(): Promise<TurnstileApi> {
  if (!window.turnstile) {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.async = true;
    await new Promise((resolve, reject) => {
      script.addEventListener("load", resolve);
      script.addEventListener("error", () => {
        script.remove();
        reject(new Error("the check against bots didn't load"));
      });
      document.head.append(script);
    });
  }
  if (!window.turnstile) throw new Error("the check against bots didn't start");
  return window.turnstile;
}
