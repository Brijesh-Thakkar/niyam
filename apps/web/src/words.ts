/** Our own words for what the API sends. Nothing here repeats a rule. */

import type { EntityType } from "@niyam/edge/meta";
import type { CheckName, Reason, State, Status } from "@niyam/edge/question";

import type { Problem } from "./asking.ts";

export const ENTITY_NAMES: Record<EntityType, string> = {
  commercial_bank: "Commercial bank",
  small_finance_bank: "Small finance bank",
  urban_cooperative_bank: "Urban co-operative bank",
  nbfc: "Non-banking financial company (NBFC)",
};

/** Turn 2026-12-23 into 23 December 2026, whatever the visitor's own time zone is. */
export function longDate(date: string): string {
  const format = new Intl.DateTimeFormat("en-IN", { dateStyle: "long", timeZone: "UTC" });
  return format.format(new Date(`${date}T00:00:00Z`));
}

export const STEPS: { state: State; text: string }[] = [
  { state: "queued", text: "Waiting for its turn" },
  { state: "checking", text: "Checking the question" },
  { state: "searching", text: "Searching the rules in force on this date" },
  { state: "writing", text: "Writing a summary" },
  { state: "verifying", text: "Checking every claim against the exact paragraphs" },
];

export const STATUS_NAMES: Record<Status, string> = {
  in_force: "In force on this date",
  future: "Published, starts later",
  future_undated: "Published, start date not announced",
  superseded: "Replaced by a newer text",
  repealed: "Withdrawn",
  unknown: "Status not confirmed",
};

export const CHECK_NAMES: Record<CheckName, string> = {
  id: "Each paragraph exists",
  scope: "Each paragraph applies to this type of institution on this date",
  quote: "Each quote is in the paragraph, word for word",
  numbers: "Numbers, amounts and dates are the same",
  duty: "“Must”, “may” and “must not” are the same",
  exceptions: "Exceptions are mentioned",
  length: "Each claim is short",
  support: "A second model found that the quotes support each claim",
};

/** Why there is no answer, and what to do about it (UI-06). */
export const REASONS: Record<Reason, { why: string; next: string }> = {
  not_covered: {
    why: "The rules that Niyam holds don’t cover this.",
    next: "Niyam holds only a few Directions. Check that your question is about one of their topics, and use the words of the rules where you can.",
  },
  weak_evidence: {
    why: "Niyam found no paragraph that proves an answer well enough.",
    next: "Ask about one thing at a time, and name the exact duty, limit or document that you mean.",
  },
  case_facts: {
    why: "The answer depends on facts about your case, which Niyam doesn’t know.",
    next: "Ask what the rule says in general. For example, ask which conditions apply, not whether you meet them.",
  },
  legal_advice: {
    why: "This asks for legal advice, which Niyam doesn’t give.",
    next: "Ask what the rule requires, not what you should do.",
  },
  visitor_hour: {
    why: "You have asked 5 questions in the last hour, which is the limit.",
    next: "Your question is still in the box. Try again in a while.",
  },
  questions_day: {
    why: "Today’s 40 questions for all visitors have been used.",
    next: "The count starts again at 5:30 in the morning in India.",
  },
  neurons_day: {
    why: "Today’s free computing time for all visitors has been used.",
    next: "The count starts again at 5:30 in the morning in India.",
  },
  stopped: {
    why: "The service stopped before the answer was ready.",
    next: "Your question is still in the box. Ask it again.",
  },
  models: {
    why: "A language model gave no answer that could be used.",
    next: "This is a fault, and says nothing about the rules. Ask again in a few minutes.",
  },
  switched_off: {
    why: "Questions were switched off while the answer was being written.",
    next: "Try again later.",
  },
  error: {
    why: "Something went wrong.",
    next: "This is a fault, and says nothing about the rules. Ask again in a few minutes.",
  },
};

export const PROBLEMS: Record<Problem, string> = {
  no_connection: "There was no answer from the site. Check your connection, and ask again.",
  still_asleep: "The service didn’t wake up in time. Ask again in a minute.",
  bot_check_failed:
    "The check against bots didn’t pass. Wait until it has finished, and ask again.",
  asking_is_off: "Questions can’t be asked right now.",
  too_many_requests:
    "There were too many requests from your address. Wait a minute, and ask again.",
  lost: "The answer didn’t arrive. Ask again.",
  unexpected: "The service gave an answer that can’t be used. Ask again in a few minutes.",
};
