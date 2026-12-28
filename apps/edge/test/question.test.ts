import { expect, it } from "vitest";

import { isAnswer, isQuestion } from "../src/question.ts";

const QUESTION = {
  question: "What is the fee?",
  entity_type: "nbfc",
  as_of: "2026-12-23",
  is_confirmed: false,
  turnstile_token: "0.token_-",
  idempotency_key: crypto.randomUUID(),
};
const PARAGRAPH = {
  paragraph_id: "nbfc-kyc-2025/2",
  version: 1,
  number: "2",
  direction: "An invented Direction",
  reference: "INV/2025/1",
  headings: [],
  status: "in_force",
  starts_on: "2025-11-28",
  ends_on: null,
  pieces: [{ kind: "quote", text: "The fee is one coin." }],
};
const ANSWER = {
  answer_id: `ans_${"0".repeat(32)}`,
  state: "answered",
  reason: null,
  release_id: "2026.12",
  entity_type: "nbfc",
  as_of: "2026-12-23",
  is_partial: false,
  claims: [{ text: "The fee is one coin.", paragraphs: [0], changes_on: null }],
  conditions: [],
  checks_passed: ["quote", "support"],
  paragraphs: [PARAGRAPH],
  has_rule_text: true,
};

it("accepts a question with exactly the expected fields", () => {
  expect(isQuestion(QUESTION)).toBe(true);
});

it.each([
  ["no token", { turnstile_token: undefined }],
  ["an empty token", { turnstile_token: "" }],
  ["a token with other characters", { turnstile_token: "a b" }],
  ["a token that is too long", { turnstile_token: "a".repeat(2_049) }],
  ["a key that isn't a UUID", { idempotency_key: "1" }],
  ["no type of institution", { entity_type: "" }],
  ["a day that doesn't exist", { as_of: "2026-02-30" }],
  ["a question that isn't text", { question: ["x"] }],
  ["an unknown field", { extra: 1 }],
])("refuses a question with %s", (_, change) => {
  expect(isQuestion({ ...QUESTION, ...change })).toBe(false);
});

it("accepts an answer, a refusal and progress", () => {
  expect(isAnswer(ANSWER)).toBe(true);
  const none = { claims: [], checks_passed: [] };
  expect(isAnswer({ ...ANSWER, ...none, state: "refused", reason: "not_covered" })).toBe(true);
  expect(isAnswer({ ...ANSWER, ...none, state: "writing", paragraphs: [] })).toBe(true);
  const hidden = { has_rule_text: false, paragraphs: [{ ...PARAGRAPH, pieces: null }] };
  expect(isAnswer({ ...ANSWER, ...none, ...hidden })).toBe(true);
});

it.each([
  ["a claim without a paragraph", { claims: [{ ...ANSWER.claims[0], paragraphs: [] }] }],
  ["a claim about a missing paragraph", { claims: [{ ...ANSWER.claims[0], paragraphs: [1] }] }],
  ["a claim whose paragraph is hidden", { paragraphs: [{ ...PARAGRAPH, pieces: null }] }],
  ["claims in a refusal", { state: "refused", reason: "not_covered" }],
  ["claims while the rule text is off", { has_rule_text: false }],
  ["a reason that isn't ours", { reason: "because" }],
  ["a check that isn't ours", { checks_passed: ["confidence"] }],
  ["an unknown field", { confidence: 0.97 }],
  ["an unknown field in a paragraph", { paragraphs: [{ ...PARAGRAPH, html: "<b>" }] }],
])("refuses an answer with %s", (_, change) => {
  expect(isAnswer({ ...ANSWER, ...change })).toBe(false);
});
