# 0006: A small version first, v0.1

**Status:** accepted, 24 December 2026. **Requirements:** the order of the phases in PRD 16.

## Context

The PRD plans about 16 weeks. Before that, the builder wants a small version that works from end to end, to learn early where the difficulties are.

## Decision

Build **v0.1** first.

| In v0.1 | Later |
|---|---|
| 8 Directions: Know Your Customer and Managing Risks in Outsourcing, each for Commercial Banks, Small Finance Banks, Urban Co-operative Banks and Non-Banking Financial Companies | The other topics |
| Filters for the type of institution and the date | Change alerts |
| Search, answers with quotes, the verifier, and refusals | The small model |
| A public Ask page | The list of withdrawn circulars |
| About 40 questions, checked by the builder | The evaluation with 300 questions and a second labeller |

**No accuracy is claimed until that evaluation is done.** The 40 questions find mistakes. One person checked them, and they are too few to measure anything.

**Nothing in the ten non-negotiables changes.** So the 40 questions and the code that scores them come before the answering pipeline (number 7), and a person approves the corpus before it is public (number 5).

## Alternatives rejected

- **The phases in the PRD's order.** Nothing could answer a question for about 10 weeks.
- **A demo without the verifier or the filters.** Those are the point of the project.

## Consequences

- The PRD stays the source of truth. "Later" moves a requirement, and drops none.
- Any page or text about v0.1 must say how few Directions it covers.
- Code for v0.1 is kept, so it follows the same rules and checks as the rest.
