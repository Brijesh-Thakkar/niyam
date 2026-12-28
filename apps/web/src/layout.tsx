import type { ReactNode } from "react";

import type { ServiceStatus } from "./service-status.ts";
import { StatusPanel } from "./status-panel.tsx";
import { LINK, QUIET } from "./styles.ts";
import { longDate } from "./words.ts";

const PAGES = [
  { name: "Ask", address: "/" },
  { name: "How it works and its limits", address: "/how-it-works" },
] as const;

/** RBI's home page only: there is no permission yet to link to its inner pages (LAW-01). */
export const RBI_HOME = "https://www.rbi.org.in/";

/** What every page has: the disclaimer, the source and the date of the rules (UI-07). */
export function Layout({
  current,
  status,
  tryAgain,
  children,
}: {
  current: (typeof PAGES)[number]["name"];
  status: ServiceStatus;
  tryAgain: () => void;
  children: ReactNode;
}) {
  const isDemo = status.kind === "working" && status.meta.is_demo;
  return (
    <div className="min-h-dvh bg-stone-50 leading-relaxed wrap-break-word text-stone-900 dark:bg-stone-900 dark:text-stone-100">
      <div className="mx-auto max-w-6xl space-y-8 px-4 py-8">
        <header className="space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-2xl font-bold">Niyam</p>
            <p className="rounded-full border border-current px-3 py-0.5 text-sm font-medium">
              In development
            </p>
          </div>
          <nav aria-label="Pages">
            <ul className="flex flex-wrap gap-x-6">
              {PAGES.map(({ name, address }) => (
                <li key={name}>
                  <a
                    href={address}
                    aria-current={name === current ? "page" : undefined}
                    className={`inline-block py-2 aria-[current=page]:font-bold ${LINK}`}
                  >
                    {name}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          <p className="rounded-md border-2 border-current p-3">
            This is a student project. It is not affiliated with the Reserve Bank of India (RBI),
            and it is not legal advice.
          </p>
          {isDemo && (
            <p className="rounded-md border-2 border-dashed border-current p-3 font-bold">
              Demo: these rules are invented, and no real model is used. Nothing here is a rule of
              RBI.
            </p>
          )}
        </header>

        <main className="space-y-8">{children}</main>

        <footer className="space-y-6 border-t border-stone-400 pt-6 dark:border-stone-500">
          <section aria-labelledby="source-heading">
            <h2 id="source-heading" className="text-lg font-semibold">
              Source of the rules
            </h2>
            {isDemo ? (
              <p className="mt-2">Invented for this demo. None of them is from RBI.</p>
            ) : (
              <>
                <p className="mt-2">
                  Source:{" "}
                  <a href={RBI_HOME} rel="noreferrer" className={LINK}>
                    Reserve Bank of India
                  </a>
                  . {corpusDate(status)}
                </p>
                <p className={`mt-2 text-sm ${QUIET}`}>
                  Rules can change after that date. Always check the original at RBI.
                </p>
              </>
            )}
          </section>
          <StatusPanel status={status} tryAgain={tryAgain} />
        </footer>
      </div>
    </div>
  );
}

function corpusDate(status: ServiceStatus): string {
  if (status.kind !== "working") return "The date of the rules appears when the service answers.";
  const { release } = status.meta;
  return release
    ? `The rules here were read from its site on ${longDate(release.corpus_date)}.`
    : "No rules are loaded yet.";
}
