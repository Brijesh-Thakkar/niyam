import { ENTITY_TYPES, type EntityType, type SiteMeta } from "@niyam/edge/meta";
import { MOST_CHARACTERS } from "@niyam/edge/question";
import { type RefObject, type SyntheticEvent, useRef, useState } from "react";

import type { Draft } from "./asking.ts";
import { BUTTON, FIELD, LINK, QUIET } from "./styles.ts";
import type { BotCheck } from "./turnstile.ts";
import { ENTITY_NAMES } from "./words.ts";

/** What is in the form. Nobody chose a type of institution for the visitor. */
export interface Typed {
  entity: EntityType | undefined;
  /** Undefined until the visitor picks one. Then today's date in India is used. */
  day: string | undefined;
  question: string;
}

type Fault = "entity" | "day" | "question" | "waiting";

export function QuestionForm({
  typed,
  change,
  meta,
  botCheck,
  botCheckPlace,
  isBusy,
  submit,
}: {
  typed: Typed;
  change: (typed: Typed) => void;
  /** Undefined while the service wakes up. The visitor can type in the meantime. */
  meta: SiteMeta | undefined;
  botCheck: BotCheck;
  botCheckPlace: RefObject<HTMLDivElement | null>;
  isBusy: boolean;
  submit: (draft: Draft) => void;
}) {
  const [fault, setFault] = useState<{ about: Fault; text: string }>();
  const firstEntity = useRef<HTMLInputElement>(null);
  const dayField = useRef<HTMLInputElement>(null);
  const questionField = useRef<HTMLTextAreaElement>(null);
  const day = typed.day ?? meta?.today_ist ?? "";
  const length = Array.from(typed.question).length; // whole characters, as the API counts them

  const refuse = (about: Fault, text: string, field?: RefObject<HTMLElement | null>) => {
    setFault({ about, text });
    field?.current?.focus();
  };

  const check = (event: SyntheticEvent) => {
    event.preventDefault();
    if (isBusy) return;
    if (!typed.entity) {
      refuse("entity", "Choose a type of institution.", firstEntity);
    } else if (typed.question.trim() === "") {
      refuse("question", "Write a question first.", questionField);
    } else if (length > MOST_CHARACTERS) {
      refuse("question", `Use at most ${MOST_CHARACTERS} characters.`, questionField);
    } else if (!meta) {
      refuse("waiting", "The service is still waking up. Your question stays in the box.");
    } else if (day === "") {
      refuse("day", "Choose a date.", dayField);
    } else if (botCheck.token === undefined) {
      refuse(
        "waiting",
        botCheck.hasFailed
          ? "The check against bots didn’t load. Check your connection or your content blocker, and load this page again."
          : "The check against bots isn’t finished yet. Your question stays in the box.",
      );
    } else {
      setFault(undefined);
      submit({
        question: typed.question,
        entity_type: typed.entity,
        as_of: day,
        is_confirmed: false,
      });
    }
  };
  const faultOf = (about: Fault) =>
    fault?.about === about ? (
      <p
        id={`${about}-fault`}
        role="alert"
        className="mt-2 font-medium text-red-800 dark:text-red-300"
      >
        {fault.text}
      </p>
    ) : null;

  return (
    <form noValidate onSubmit={check} className="max-w-3xl space-y-6">
      <fieldset aria-describedby={fault?.about === "entity" ? "entity-fault" : undefined}>
        <legend className="font-semibold">Type of institution</legend>
        <p className={`text-sm ${QUIET}`}>Each type has its own rules, so you must choose one.</p>
        <div className="mt-2 grid gap-x-6 sm:grid-cols-2">
          {ENTITY_TYPES.map((entity, at) => (
            <label key={entity} className="flex min-h-11 cursor-pointer items-center gap-3">
              <input
                ref={at === 0 ? firstEntity : undefined}
                type="radio"
                name="entity"
                value={entity}
                checked={typed.entity === entity}
                onChange={() => {
                  change({ ...typed, entity });
                }}
                className="size-5 shrink-0 accent-violet-700 dark:accent-violet-400"
              />
              {ENTITY_NAMES[entity]}
            </label>
          ))}
        </div>
        {faultOf("entity")}
      </fieldset>

      <div>
        <label htmlFor="day" className="block font-semibold">
          Date
        </label>
        <p id="day-hint" className={`text-sm ${QUIET}`}>
          The answer uses the rules in force on this date in India.
        </p>
        <input
          ref={dayField}
          id="day"
          type="date"
          min="2000-01-01"
          max="2100-01-01"
          value={day}
          aria-describedby={fault?.about === "day" ? "day-hint day-fault" : "day-hint"}
          onChange={(event) => {
            change({ ...typed, day: event.target.value });
          }}
          className={`mt-2 min-h-11 ${FIELD}`}
        />
        {faultOf("day")}
      </div>

      <div>
        <label htmlFor="question" className="block font-semibold">
          Question
        </label>
        <p id="question-hint" className="mt-1">
          <strong>Don’t type personal, customer or confidential information.</strong> Your question
          is processed by language models at Cloudflare. Niyam doesn’t store it.{" "}
          <a href="/how-it-works#privacy" className={LINK}>
            What is kept
          </a>
        </p>
        <textarea
          ref={questionField}
          id="question"
          rows={4}
          value={typed.question}
          aria-describedby={`question-hint question-count${fault?.about === "question" ? " question-fault" : ""}`}
          aria-invalid={length > MOST_CHARACTERS}
          onChange={(event) => {
            change({ ...typed, question: event.target.value });
          }}
          className={`mt-2 block w-full ${FIELD}`}
        />
        <p id="question-count" className={`mt-1 text-sm ${QUIET}`}>
          {length} of {MOST_CHARACTERS} characters
          {length > MOST_CHARACTERS && ": too long"}
        </p>
        {faultOf("question")}
      </div>

      {/* Cloudflare's own check draws itself in here. */}
      <div ref={botCheckPlace} />

      <div>
        <button type="submit" aria-disabled={isBusy} className={BUTTON}>
          {isBusy ? "Working on it" : "Ask"}
        </button>
        {meta && (
          <p className={`mt-2 text-sm ${QUIET}`}>
            When this page loaded, {meta.questions_left_today} questions were left today for all
            visitors. Each visitor can ask 5 in an hour.
          </p>
        )}
        {faultOf("waiting")}
      </div>
    </form>
  );
}
