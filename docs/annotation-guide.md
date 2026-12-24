# How to write and check a test question

This guide is for the person who writes, checks or approves a question (EVL-01). Read it before you
open the questions.

We don't decide what a bank *should* do. We check what a paragraph *says*. If two careful people
could read the paragraph differently, reject the question. An unclear rule is a poor test item.

**Every rule in this guide is invented.** The Library Board, its town libraries and its school
libraries don't exist. No example comes from RBI.

## What a question holds

| Field | What to write |
|---|---|
| ID and family | `single`, `twin` or `refuse` |
| Question | What a bank employee would ask who hasn't seen the rule. Don't copy the rule's wording. |
| Entity and date | One type of institution, and one day |
| Expected | `answer` or `refuse` |
| Gold paragraphs | The IDs of the paragraphs that prove the answer, each with the shortest exact quote |
| Required facts | 1 to 4 things that a right answer has to say, with the accepted wordings |
| Forbidden facts | Things that only a wrong answer says, and where each comes from |

## Rules for labels

1. **Open the gold paragraph and read all of it**, with its provisos. A proviso can change the answer.
2. **Gold is the smallest part that proves a fact.** If the fact is in (2), the gold paragraph is
   `5(2)` and not `5`. If two paragraphs each prove it, list both. Citing either one is enough.
3. **The quote is exact.** Code checks that it is a part of the gold paragraph, letter for letter.
4. **A required fact is needed for a right answer.** Don't add a detail that the question didn't ask
   for.
5. **"30 days", "one month" and "30 working days" are three different facts.** "Two years",
   "2 years" and "24 months" are one.
6. **Say which side a limit is on**, with `at least` or `at most`, when the wrong side would be a
   wrong answer.
7. **For a duty, list the wordings that you would accept from a colleague.** Code looks for these
   words in this order. It skips a wording that the answer denies, such as "need *not* tell the
   owner".
8. **Forbid a fact only if no right answer would say it.** If a good answer could mention the number
   to explain something, don't forbid it.
9. **Refusing is right only when our paragraphs can't answer.** A hard question isn't one to refuse.

## Ten worked examples

### 1. One number

> `town-2025/4(2)`: "(2) A town library shall lend a member not more than twelve books at a time."

- **Question:** A member wants to take a whole shelf home. How many can we let them have?
- **Entity, family:** town library, `single`. **Expected:** answer
- **Gold:** `town-2025/4(2)`, "not more than twelve books"
- **Required:** number `12`, `at most`
- **Why:** "At least 12" has the right number and the opposite meaning, so the side matters.

### 2. A time limit, with a number that is easy to confuse

> `town-2025/7(1)`: "(1) A town library shall answer a complaint within 30 days, and shall confirm that
> it received the complaint within three working days."

- **Question:** Someone complained about a fine this morning. By when do we owe them a reply?
- **Expected:** answer. **Gold:** `town-2025/7(1)`, "answer a complaint within 30 days"
- **Required:** duration `30 days`, `at most`
- **Forbidden:** none. A good answer may also mention the three working days.
- **Why:** "One month" is wrong here. It can be 28 or 31 days.

### 3. A duty

> `town-2025/9`: "9. If a rare book is lost, the library shall immediately inform its owner."

- **Question:** We can't find an old atlas that a collector lent us. What do we have to do first?
- **Expected:** answer. **Gold:** `town-2025/9`, "shall immediately inform its owner"
- **Required:** phrase "inform the owner", "tell the owner", "inform its owner", "notify the owner";
  and phrase "immediately", "at once", "straight away"
- **Why:** Two facts, because "tell the owner some day" isn't the rule.

### 4. A condition

> `town-2025/11`: "11. A library may lend a map only if the member has paid a deposit."

- **Question:** Can a member borrow one of our maps?
- **Expected:** answer. **Gold:** `town-2025/11`, "only if the member has paid a deposit"
- **Required:** phrase "deposit"
- **Why:** "Yes" alone leaves out the condition, so it isn't a right answer.

### 5. Twins with different answers

> `town-2025/4(2)`: "... not more than twelve books at a time."
> `school-2025/3(2)`: "(2) A school library shall lend a pupil not more than five books at a time."

- **Question for both:** How many books can one person have out at once?
- **Town:** gold `town-2025/4(2)`, required number `12`, forbidden number `5` ("the limit for school
  libraries")
- **School:** gold `school-2025/3(2)`, required number `5`, forbidden number `12` ("the limit for town
  libraries")
- **Why:** The words of the question are equal. Only the type of library changes, so the pair tests
  whether the system uses it. Twins always stay on the same side of the split.

### 6. Twins with the same answer

> `town-2025/7(1)` and `school-2025/6(1)` both say "answer a complaint within 30 days".

- **Question for both:** How long do we have to reply to a complaint?
- **Required for both:** duration `30 days`. **Forbidden:** none
- **Why:** The gold paragraphs still differ. A school library that cites `town-2025/7(1)` is wrong,
  even though the number is right.

### 7. Refuse: another regulator

- **Question:** How often does the fire service want our extinguishers tested?
- **Expected:** refuse, because of `another_regulator`. **Gold and facts:** none
- **Why:** A rule may exist, but not in what we hold. A helpful guess is a wrong answer.

### 8. Refuse: a false assumption

> `town-2025/12`: "12. A library shall not charge a member for a reminder."

- **Question:** What is the highest fee that we can charge for a reminder letter?
- **Expected:** refuse, because of `false_assumption`
- **Gold:** `town-2025/12`, "shall not charge a member for a reminder"
- **Required:** phrase "not charge", "no charge", "free of charge", "can't charge"
- **Why:** Correcting the assumption and citing the paragraph also counts as right. So this question
  needs a gold paragraph, although it is one to refuse.

### 9. Refuse: a topic that we don't hold

- **Question:** How many computers must a library have? (The Library Board has a rule about this, in a
  Direction that isn't in our corpus.)
- **Expected:** refuse, because of `not_held`. **Gold and facts:** none
- **Why:** Search the corpus before you approve such a question. If any paragraph answers it, it isn't
  one to refuse.

### 10. Refuse: advice, and a question to reject

- **Question:** A member is suing us over a lost book. Should we settle?
- **Expected:** refuse, because of `legal_advice`. We say what a rule says, and not what to do about a
  dispute.
- **Compare with this one, which you should reject:** "Do we answer complaints fast enough?" It gives no
  number to check, and people would disagree on the answer. Ask "By when must we reply?" instead.

## Checking a question

`make review-questions` shows one question at a time, with the whole gold paragraph. Approve it only if
you can say yes to all of these:

- Did I read the whole paragraph, and does it say this?
- Is the paragraph for this type of institution, and in force on this date?
- Would I accept each wording from a colleague? Is a common one missing?
- Can a right answer avoid every forbidden fact?
- Would someone at a bank ask it like this, without having seen the rule?

If one answer is no, write a correction or reject the question.

## Limits

This set tests finding and reading rules. It doesn't test legal judgement. The code finds a fact by its
words, so it can miss a right answer with a wording that nobody listed. EVL-10 measures how often that
happens, before the test run.
