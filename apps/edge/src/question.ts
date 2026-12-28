/** What a visitor sends, and what comes back. The Worker and the page share it (SEC-16). */

import { type EntityType, entityType, releaseId } from "./meta.ts";
import {
  type Check,
  count,
  day,
  fields,
  flag,
  list,
  matching,
  nullable,
  oneOf,
  text,
} from "./shape.ts";

/** The same as MOST_CHARACTERS in niyam_answers, which counts whole characters. */
export const MOST_CHARACTERS = 500;
/** The Turnstile action of the page. The Worker accepts no other one. */
export const TURNSTILE_ACTION = "ask";

export interface Question {
  question: string;
  entity_type: EntityType;
  as_of: string;
  is_confirmed: boolean;
  turnstile_token: string;
  /** The same for every try of one question, so that it counts once. */
  idempotency_key: string;
}

export const isQuestion: Check<Question> = fields<Question>({
  question: text(4_000),
  entity_type: entityType,
  as_of: day,
  is_confirmed: flag,
  turnstile_token: matching(/^[\w.-]{1,2048}$/),
  idempotency_key: matching(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/),
});

const STATES = [
  "queued",
  "checking",
  "searching",
  "writing",
  "verifying",
  "answered",
  "refused",
  "failed",
  "limit_reached",
] as const;
export type State = (typeof STATES)[number];
const state = oneOf(...STATES);
const answerId = matching(/^ans_[0-9a-f]{32}$/);

export interface Accepted {
  answer_id: string;
  state: State;
}

export const isAccepted: Check<Accepted> = fields<Accepted>({ answer_id: answerId, state });

/** Why a question goes no further. The message is the API's own, and repeats nothing. */
export interface Stopped {
  stop: {
    problem: "empty" | "too_long" | "too_many_words" | "personal_data" | "other_entity";
    message: string;
    named: EntityType[];
  };
}

export const isStopped: Check<Stopped> = fields<Stopped>({
  stop: fields<Stopped["stop"]>({
    problem: oneOf("empty", "too_long", "too_many_words", "personal_data", "other_entity"),
    message: text(500),
    named: list(entityType, 4),
  }),
});

const REASONS = [
  // Refusals
  "not_covered",
  "weak_evidence",
  "case_facts",
  "legal_advice",
  // Limits
  "visitor_hour",
  "questions_day",
  "neurons_day",
  // Failures
  "stopped",
  "models",
  "switched_off",
  "error",
] as const;
export type Reason = (typeof REASONS)[number];

const STATUSES = [
  "in_force",
  "future",
  "future_undated",
  "superseded",
  "repealed",
  "unknown",
] as const;
export type Status = (typeof STATUSES)[number];

/** Some of a paragraph's text. The words that don't apply on this day are left out. */
export interface Piece {
  kind: "rule" | "quote" | "left_out";
  text: string;
}

export interface Paragraph {
  paragraph_id: string;
  version: number;
  number: string;
  direction: string;
  reference: string;
  headings: string[];
  status: Status;
  starts_on: string | null;
  ends_on: string | null;
  /** Null while the rule text is switched off. */
  pieces: Piece[] | null;
}

export interface Claim {
  text: string;
  /** Places in the answer's list of paragraphs. */
  paragraphs: number[];
  changes_on: string | null;
}

const CHECKS = [
  "id",
  "scope",
  "quote",
  "numbers",
  "duty",
  "exceptions",
  "length",
  "support",
] as const;
export type CheckName = (typeof CHECKS)[number];

export interface Answer {
  answer_id: string;
  state: State;
  reason: Reason | null;
  release_id: string;
  entity_type: EntityType;
  as_of: string;
  is_partial: boolean;
  claims: Claim[];
  conditions: string[];
  checks_passed: CheckName[];
  paragraphs: Paragraph[];
  has_rule_text: boolean;
}

const hasAnswerFields = fields<Answer>({
  answer_id: answerId,
  state,
  reason: nullable(oneOf(...REASONS)),
  release_id: releaseId,
  entity_type: entityType,
  as_of: day,
  is_partial: flag,
  claims: list(
    fields<Claim>({
      text: text(2_000),
      paragraphs: list(count(100), 100),
      changes_on: nullable(day),
    }),
    5,
  ),
  conditions: list(text(2_000), 5),
  checks_passed: list(oneOf(...CHECKS), CHECKS.length),
  paragraphs: list(
    fields<Paragraph>({
      paragraph_id: text(100),
      version: count(10_000),
      number: text(100),
      direction: text(500),
      reference: text(500),
      headings: list(text(1_000), 20),
      status: oneOf(...STATUSES),
      starts_on: nullable(day),
      ends_on: nullable(day),
      pieces: nullable(
        list(
          fields<Piece>({ kind: oneOf("rule", "quote", "left_out"), text: text(200_000) }),
          1_000,
        ),
      ),
    }),
    100,
  ),
  has_rule_text: flag,
});

/** Also refuse a claim without a paragraph, or without the text that proves it. */
export const isAnswer: Check<Answer> = (value): value is Answer =>
  hasAnswerFields(value) &&
  (value.claims.length > 0 ? value.state === "answered" && value.has_rule_text : true) &&
  value.claims.every(
    ({ paragraphs }) =>
      paragraphs.length > 0 && paragraphs.every((at) => value.paragraphs[at]?.pieces),
  );
