import type { EntityType } from "@niyam/edge/meta";
import { useCallback, useEffect, useRef, useState } from "react";

import { AnswerView } from "./answer-view.tsx";
import { type Asking, type Draft, useAsking } from "./asking.ts";
import { Layout } from "./layout.tsx";
import { QuestionForm, type Typed } from "./question-form.tsx";
import { useServiceStatus } from "./service-status.ts";
import { BOX, BUTTON } from "./styles.ts";
import { useBotCheck } from "./turnstile.ts";
import { ENTITY_NAMES, PROBLEMS, STEPS } from "./words.ts";

export function AskPage() {
  const [status, tryAgain] = useServiceStatus();
  const meta = status.kind === "working" ? status.meta : undefined;
  const [typed, setTyped] = useState<Typed>({
    entity: undefined,
    day: undefined,
    question: "",
  });
  const isClosed = meta !== undefined && !meta.takes_questions;
  const [botCheckPlace, botCheck] = useBotCheck(
    isClosed ? null : (meta?.turnstile_site_key ?? null),
  );
  const [asking, ask] = useAsking();
  const heading = useRef<HTMLHeadingElement>(null);
  const isBusy = asking.kind === "sending" || asking.kind === "progress";

  useEffect(() => {
    if (asking.kind === "answer" || asking.kind === "stopped") heading.current?.focus();
  }, [asking]);

  const { token, reset } = botCheck;
  const submit = useCallback(
    (draft: Draft) => {
      if (token === undefined) return;
      // The token is used now, whatever happens next. The question stays in the box.
      void ask(draft, token).finally(reset);
    },
    [ask, token, reset],
  );

  return (
    <Layout current="Ask" status={status} tryAgain={tryAgain}>
      <div>
        <h1 className="text-3xl font-bold">Ask about RBI rules</h1>
        <p className="mt-2 max-w-3xl text-lg">
          Niyam looks for the exact paragraph that applies to one type of bank on one date. If it
          finds none that proves an answer, it says so.
        </p>
      </div>
      {isClosed ? (
        <p className={BOX}>Questions can’t be asked right now. The rest of the site works.</p>
      ) : (
        <QuestionForm
          typed={typed}
          change={setTyped}
          meta={meta}
          botCheck={botCheck}
          botCheckPlace={botCheckPlace}
          isBusy={isBusy}
          submit={submit}
        />
      )}
      {/* Always on the page, so that screen readers announce every change of its text. */}
      <p role="status" aria-label="Your question" className={isBusy ? BOX : undefined}>
        {progress(asking)}
      </p>
      {asking.kind === "problem" && (
        <p role="alert" className={BOX}>
          {PROBLEMS[asking.problem]} Your question is still in the box.
        </p>
      )}
      {asking.kind === "stopped" && (
        <Stop
          stop={asking.stop}
          chosen={asking.draft.entity_type}
          heading={heading}
          isReady={token !== undefined}
          choose={(entity) => {
            setTyped({ ...typed, entity });
            submit({ ...asking.draft, entity_type: entity, is_confirmed: true });
          }}
        />
      )}
      {asking.kind === "answer" && (
        <AnswerView answer={asking.answer} isDemo={meta?.is_demo ?? false} heading={heading} />
      )}
    </Layout>
  );
}

function progress(asking: Asking): string {
  if (asking.kind === "sending") {
    return asking.isWaking
      ? "The service is waking up. This can take about a minute. Your question stays in the box, and is sent when it answers."
      : "Sending your question.";
  }
  if (asking.kind !== "progress") return "";
  const at = STEPS.findIndex(({ state }) => state === asking.state);
  return `Step ${at + 1} of ${STEPS.length}: ${STEPS[at]?.text ?? ""}.`;
}

/** Why a question goes no further, and the choice between two types of institution. */
function Stop({
  stop,
  chosen,
  heading,
  isReady,
  choose,
}: {
  stop: Extract<Asking, { kind: "stopped" }>["stop"];
  chosen: EntityType;
  heading: React.Ref<HTMLHeadingElement>;
  /** Every try needs a new check against bots. */
  isReady: boolean;
  choose: (entity: EntityType) => void;
}) {
  const entities = stop.problem === "other_entity" ? [...new Set([chosen, ...stop.named])] : [];
  return (
    <section aria-labelledby="stop-heading" className={BOX}>
      <h2 id="stop-heading" ref={heading} tabIndex={-1} className="text-lg font-semibold">
        Your question wasn’t sent on
      </h2>
      <p className="mt-2">{stop.message}</p>
      {entities.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-3">
          {entities.map((entity) => (
            <button
              key={entity}
              type="button"
              disabled={!isReady}
              className={BUTTON}
              onClick={() => {
                choose(entity);
              }}
            >
              {ENTITY_NAMES[entity]}
            </button>
          ))}
        </div>
      )}
      {entities.length > 0 && !isReady && (
        <p className="mt-2 text-sm">The buttons work after the check against bots.</p>
      )}
    </section>
  );
}
