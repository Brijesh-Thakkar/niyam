import type { ReactNode } from "react";

import { Layout } from "./layout.tsx";
import { type ServiceStatus, useServiceStatus } from "./service-status.ts";
import { CHECK_NAMES, ENTITY_NAMES } from "./words.ts";

export function HowPage() {
  const [status, tryAgain] = useServiceStatus();
  return (
    <Layout current="How it works and its limits" status={status} tryAgain={tryAgain}>
      <div className="max-w-3xl space-y-8">
        <h1 className="text-3xl font-bold">How it works and its limits</h1>

        <Part title="Limits">
          <ul className="list-disc space-y-2 pl-5">
            <li>
              <strong>Only 8 Directions.</strong> Niyam holds two topics for four types of
              institution. RBI has many more rules, and Niyam doesn’t know them.
            </li>
            <li>
              <strong>No annexes.</strong> Tables and forms at the end of a Direction aren’t
              included.
            </li>
            <li>
              <strong>No older texts.</strong> Niyam can’t say what a rule was before the current
              Directions.
            </li>
            <li>
              <strong>No measured accuracy yet.</strong> Nobody has measured how often the answers
              are right. The results will be on this site when they exist.
            </li>
            <li>
              <strong>Rules can change.</strong> Every page shows the date on which the rules were
              read. Always check the original at RBI.
            </li>
          </ul>
        </Part>

        <Part title="What Niyam holds">{holdings(status)}</Part>

        <Part title="What happens to a question">
          <ol className="list-decimal space-y-2 pl-5">
            <li>The question is checked for personal data and for another type of institution.</li>
            <li>
              The rules are filtered by type of institution and date. Only then are they searched.
            </li>
            <li>
              If nothing is close enough, the answer is a refusal. A refusal is a normal result.
            </li>
            <li>A language model writes a short summary, and names a quote for each sentence.</li>
            <li>
              A program compares every quote with the stored paragraph. A second model then checks
              that the quotes support the sentence. A sentence that fails isn’t shown.
            </li>
            <li>
              The page shows the paragraphs from Niyam’s own copy of the rules, never from a model.
            </li>
          </ol>
        </Part>

        <Part title="The checks">
          <p>An answer is shown only if all of these passed. They can still miss a mistake.</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {Object.values(CHECK_NAMES).map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </Part>

        <Part title="Privacy" id="privacy">
          <ul className="list-disc space-y-2 pl-5">
            <li>
              Your question goes through Cloudflare to this project’s own server, which runs at
              Render, and from there to language models that run at Cloudflare. Don’t type personal,
              customer or confidential information.
            </li>
            <li>
              Niyam doesn’t store the text of your question. It keeps a code made from it, to notice
              when the same question is sent twice. Nobody can match it to a question without a
              secret key.
            </li>
            <li>
              It keeps the answer, the type of institution, the date and technical numbers for 30
              days.
            </li>
            <li>
              To count questions, it keeps a code made from your internet address. Nobody can read
              the address from it without a secret key. The code is deleted after about a day.
            </li>
            <li>
              Cloudflare Turnstile checks that you aren’t a bot, and gets your internet address and
              facts about your browser.
            </li>
            <li>There are no accounts, no advertisements and no tracking by Niyam.</li>
          </ul>
        </Part>

        <Part title="Fair use">
          <p>
            Each visitor can ask 5 questions in an hour, and all visitors together 40 in a day. The
            project uses free computing time, and can stop earlier when that is used.
          </p>
        </Part>
      </div>
    </Layout>
  );
}

function Part({ title, id, children }: { title: string; id?: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-4">
      <h2 className="text-xl font-semibold">{title}</h2>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function holdings(status: ServiceStatus): ReactNode {
  if (status.kind !== "working") return <p>The list appears when the service answers.</p>;
  const { release } = status.meta;
  if (!release) return <p>No rules are loaded yet.</p>;
  return (
    <>
      <p>Topics:</p>
      <ul className="list-disc pl-5">
        {release.topics.map((topic) => (
          <li key={topic}>{topic}</li>
        ))}
      </ul>
      <p className="mt-2">Types of institution:</p>
      <ul className="list-disc pl-5">
        {release.entity_types.map((entity) => (
          <li key={entity}>{ENTITY_NAMES[entity]}</li>
        ))}
      </ul>
    </>
  );
}
