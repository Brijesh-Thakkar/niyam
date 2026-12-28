import type { Answer, Claim, Paragraph, Piece } from "@niyam/edge/question";
import { type ReactNode, type Ref, useId } from "react";

import { RBI_HOME } from "./layout.tsx";
import { BOX, LINK, QUIET } from "./styles.ts";
import { CHECK_NAMES, ENTITY_NAMES, longDate, REASONS, STATUS_NAMES } from "./words.ts";

/** A finished answer: claims on the left and paragraphs on the right, or one below the other. */
export function AnswerView({
  answer,
  isDemo,
  heading,
}: {
  answer: Answer;
  isDemo: boolean;
  /** Gets the focus when the answer arrives. */
  heading: Ref<HTMLHeadingElement>;
}) {
  const id = useId();
  const isAnswered = answer.state === "answered";
  return (
    <section aria-labelledby={`${id}-title`} className="space-y-6">
      <div>
        <h2 id={`${id}-title`} ref={heading} tabIndex={-1} className="text-2xl font-bold">
          {TITLES[answer.state] ?? "Answer"}
        </h2>
        <p className={`mt-1 ${QUIET}`}>
          {ENTITY_NAMES[answer.entity_type]}, on {longDate(answer.as_of)}. Release{" "}
          {answer.release_id} of the rules.
        </p>
      </div>

      {answer.reason && (
        <div className={BOX}>
          <p className="font-semibold">{REASONS[answer.reason].why}</p>
          <p className="mt-2">{REASONS[answer.reason].next}</p>
        </div>
      )}
      {!answer.has_rule_text && (
        <p className={BOX}>
          The text of the rules is switched off right now, and so are the summaries of it.
        </p>
      )}

      <div className="grid items-start gap-8 lg:grid-cols-2">
        {answer.claims.length > 0 && <Claims answer={answer} id={id} />}
        {answer.paragraphs.length > 0 && (
          <section aria-labelledby={`${id}-paragraphs`} className="min-w-0 space-y-4">
            <h3 id={`${id}-paragraphs`} className="text-lg font-semibold">
              {isAnswered ? "Exact paragraphs" : "The closest paragraphs"}
            </h3>
            {!isAnswered && <p>They are the nearest that the search found, and not an answer.</p>}
            <ol className="space-y-4">
              {answer.paragraphs.map((paragraph, at) => (
                <li key={`${paragraph.paragraph_id}@${paragraph.version}`}>
                  <ParagraphCard paragraph={paragraph} isDemo={isDemo} id={`${id}-p${at}`} />
                </li>
              ))}
            </ol>
          </section>
        )}
      </div>
    </section>
  );
}

const TITLES: Partial<Record<Answer["state"], string>> = {
  answered: "Answer",
  refused: "No answer",
  failed: "The answer failed",
  limit_reached: "A limit was reached",
};

function Claims({ answer, id }: { answer: Answer; id: string }) {
  return (
    <section aria-labelledby={`${id}-claims`} className="min-w-0 space-y-4">
      <h3 id={`${id}-claims`} className="text-lg font-semibold">
        AI-written summary
      </h3>
      <p className={`text-sm ${QUIET}`}>
        A language model wrote these sentences. Only the exact paragraphs are the words of the
        rules.
      </p>
      {answer.is_partial && (
        <p className={BOX}>This answers only a part of your question. The rest wasn’t found.</p>
      )}
      <ol className="space-y-4">
        {answer.claims.map((claim, at) => (
          <li key={at} className={BOX}>
            <p>{claim.text}</p>
            <ClaimNotes claim={claim} paragraphs={answer.paragraphs} id={id} />
          </li>
        ))}
      </ol>
      {answer.conditions.length > 0 && (
        <div className={BOX}>
          <h4 className="font-semibold">Conditions and exceptions</h4>
          <ul className="mt-2 list-disc space-y-2 pl-5">
            {answer.conditions.map((condition, at) => (
              <li key={at}>{condition}</li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <h4 className="font-semibold">Checks that passed</h4>
        <ul className="mt-2 space-y-1 text-sm">
          {answer.checks_passed.map((check) => (
            <li key={check} className="flex items-start gap-2">
              <Icon shape="tick" />
              {CHECK_NAMES[check]}
            </li>
          ))}
        </ul>
        <p className={`mt-2 text-sm ${QUIET}`}>
          The checks can miss mistakes, so read the paragraphs too.
        </p>
      </div>
    </section>
  );
}

function ClaimNotes({
  claim,
  paragraphs,
  id,
}: {
  claim: Claim;
  paragraphs: Paragraph[];
  id: string;
}) {
  return (
    <>
      <p className="mt-2 text-sm">
        From{" "}
        {claim.paragraphs.map((at, place) => (
          <span key={at}>
            {place > 0 && ", "}
            <a href={`#${id}-p${at}`} className={LINK}>
              paragraph {paragraphs[at]?.number}
            </a>
          </span>
        ))}
      </p>
      {claim.changes_on && (
        <p className="mt-2 flex items-start gap-2 text-sm font-medium">
          <Icon shape="clock" />
          This rule changes on {longDate(claim.changes_on)}.
        </p>
      )}
    </>
  );
}

function ParagraphCard({
  paragraph,
  isDemo,
  id,
}: {
  paragraph: Paragraph;
  isDemo: boolean;
  id: string;
}) {
  const isInForce = paragraph.status === "in_force";
  return (
    <article id={id} aria-labelledby={`${id}-number`} className={`scroll-mt-4 ${BOX}`}>
      <h4 id={`${id}-number`} className="font-semibold">
        Paragraph {paragraph.number}
      </h4>
      <p className="text-sm">
        {isDemo ? `An invented Direction (${paragraph.paragraph_id})` : paragraph.direction}
        {!isDemo && paragraph.reference && `, ${paragraph.reference}`}
      </p>
      {paragraph.headings.length > 0 && (
        <p className={`mt-1 text-sm ${QUIET}`}>{paragraph.headings.join(" › ")}</p>
      )}
      <p
        className={`mt-2 flex items-start gap-2 text-sm font-medium ${isInForce ? "text-green-800 dark:text-green-300" : "text-amber-800 dark:text-amber-300"}`}
      >
        <Icon shape={isInForce ? "tick" : "clock"} />
        {STATUS_NAMES[paragraph.status]}
      </p>
      <p className="mt-1 text-sm">
        {paragraph.starts_on
          ? `Started on ${longDate(paragraph.starts_on)}.`
          : "Its start date isn’t known."}
        {paragraph.ends_on && ` Ends on ${longDate(paragraph.ends_on)}.`}
      </p>
      {paragraph.pieces && (
        <blockquote className="mt-3 border-l-4 border-stone-400 pl-3 whitespace-pre-line dark:border-stone-500">
          {paragraph.pieces.map((piece, at) => (
            <PieceOfText key={at} piece={piece} />
          ))}
        </blockquote>
      )}
      <p className="mt-3 text-sm">
        {isDemo ? (
          "Source: invented for this demo"
        ) : (
          <>
            Source:{" "}
            <a href={RBI_HOME} rel="noreferrer" className={LINK}>
              Reserve Bank of India
            </a>
          </>
        )}
      </p>
    </article>
  );
}

function PieceOfText({ piece }: { piece: Piece }): ReactNode {
  switch (piece.kind) {
    case "rule":
      return piece.text;
    case "quote":
      return (
        <mark className="bg-amber-200 text-stone-900 underline decoration-amber-800 decoration-2 underline-offset-2">
          {piece.text}
        </mark>
      );
    case "left_out":
      return <em className={QUIET}> [A part that doesn’t apply on this date is left out.] </em>;
  }
}

const SHAPES = {
  tick: <path d="m8 12 3 3 5-6M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z" />,
  clock: <path d="M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z" />,
};

function Icon({ shape }: { shape: keyof typeof SHAPES }) {
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden="true"
      className="mt-0.5 size-5 shrink-0 fill-none stroke-current stroke-2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {SHAPES[shape]}
    </svg>
  );
}
