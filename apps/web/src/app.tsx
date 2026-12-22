import { StatusPanel } from "./status-panel.tsx";

export function App() {
  return (
    <div className="min-h-dvh bg-stone-50 text-stone-900 dark:bg-stone-900 dark:text-stone-100">
      <main className="mx-auto max-w-2xl space-y-8 px-4 py-10 leading-relaxed wrap-break-word">
        <header>
          <p className="inline-block rounded-full border border-current px-3 py-0.5 text-sm font-medium">
            In development
          </p>
          <h1 className="mt-4 text-4xl font-bold">Niyam</h1>
          <p className="mt-3 text-lg">
            Niyam will answer questions about Reserve Bank of India (RBI) rules with the exact
            paragraph that applies, for the right type of bank, on the right date.
          </p>
        </header>

        <section
          aria-labelledby="notice-heading"
          className="rounded-md border-2 border-current p-4"
        >
          <h2 id="notice-heading" className="text-lg font-semibold">
            Please note
          </h2>
          <p className="mt-2">
            This is a student project. It is not affiliated with RBI, and it is not legal advice.
          </p>
        </section>

        <section aria-labelledby="rules-heading">
          <h2 id="rules-heading" className="text-lg font-semibold">
            Rules
          </h2>
          <p className="mt-2">
            No rules are loaded yet, so you can’t ask a question. Once there are some, this page
            will show their date and their source, the Reserve Bank of India.
          </p>
        </section>

        <StatusPanel />
      </main>
    </div>
  );
}
