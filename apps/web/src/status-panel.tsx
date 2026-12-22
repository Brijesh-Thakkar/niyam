import { type ReactNode, useRef } from "react";

import { type ServiceStatus, useServiceStatus } from "./service-status.ts";

export function StatusPanel() {
  const [status, tryAgain] = useServiceStatus();
  const heading = useRef<HTMLHeadingElement>(null);

  return (
    <section aria-labelledby="status-heading">
      <h2 id="status-heading" ref={heading} tabIndex={-1} className="text-lg font-semibold">
        Service status
      </h2>
      {/* Always on the page, so that screen readers announce every change of its text. */}
      <p role="status" className="mt-2 flex items-start gap-2">
        <StatusIcon kind={status.kind} />
        <span>{describe(status)}</span>
      </p>
      {status.kind === "unavailable" && (
        <button
          type="button"
          className="mt-3 min-h-11 cursor-pointer rounded-md bg-violet-700 px-4 py-2 font-medium text-white hover:bg-violet-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-700 dark:focus-visible:outline-violet-300"
          onClick={() => {
            // The button is about to disappear, and keyboard users would lose their place.
            heading.current?.focus();
            tryAgain();
          }}
        >
          Try again
        </button>
      )}
    </section>
  );
}

function describe(status: ServiceStatus): string {
  switch (status.kind) {
    case "checking":
      return "Checking the service.";
    case "waking":
      return "The service is waking up. This can take about a minute.";
    case "working":
      return `The service is working. Today’s date in India is ${longDate(status.todayIst)}.`;
    case "unavailable":
      return "The service is unavailable right now.";
  }
}

/** Turn 2026-12-23 into 23 December 2026, whatever the visitor's own time zone is. */
function longDate(date: string): string {
  const format = new Intl.DateTimeFormat("en-IN", { dateStyle: "long", timeZone: "UTC" });
  return format.format(new Date(`${date}T00:00:00Z`));
}

const ICONS: Record<ServiceStatus["kind"], { color: string; shape: ReactNode }> = {
  checking: {
    color: "text-stone-600 dark:text-stone-300",
    shape: <path d="M12 3a9 9 0 1 0 9 9" className="origin-center motion-safe:animate-spin" />,
  },
  waking: {
    color: "text-amber-800 dark:text-amber-300",
    shape: <path d="M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z" />,
  },
  working: {
    color: "text-green-800 dark:text-green-300",
    shape: <path d="m8 12 3 3 5-6M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z" />,
  },
  unavailable: {
    color: "text-red-800 dark:text-red-300",
    shape: <path d="m9 9 6 6m0-6-6 6M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z" />,
  },
};

function StatusIcon({ kind }: { kind: ServiceStatus["kind"] }) {
  const { color, shape } = ICONS[kind];
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden="true"
      data-icon={kind}
      className={`size-6 shrink-0 fill-none stroke-current stroke-2 ${color}`}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {shape}
    </svg>
  );
}
