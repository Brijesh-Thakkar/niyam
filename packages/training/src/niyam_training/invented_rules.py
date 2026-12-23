"""Invented rules of made-up libraries, for one test of the training route.

Fixed templates and a fixed seed make every word. Nothing here comes from RBI, and no model writes
an example (TRN-01). The examples are thrown away after the test. The real ones come in Phase 7.
"""

import hashlib
import json
import random
from collections.abc import Sequence
from dataclasses import dataclass

SEED = 20261223
# The data that Kaggle builds must be the data that was tested here.
TRAINING_SHA256 = "dc61918c6238780fe94808448d854a5dcbdf3afef3de063e980fb6f649bf5b61"

SYSTEM_PROMPT = """\
Answer the question only from the paragraphs given. Reply with one JSON object and nothing else:
- "quotes": a list of {"paragraph_id", "text"}. "text" is copied from that paragraph, word for word.
- "claims": a list of {"text", "quote_indexes", "essential"}: at most 5 plain sentences of at most \
40 words. "quote_indexes" lists the positions in "quotes" that support the claim, starting at 0.
- "conditions": a list of exceptions or limits that apply.
- "missing": what the paragraphs don't cover, or null.
Use only paragraphs about the library in the question. If they don't answer it, leave "quotes", \
"claims" and "conditions" empty, and say in "missing" what is missing."""


@dataclass(frozen=True)
class Kind:
    """One kind of rule. Every template can name {library} and {value}."""

    rule: str
    extra: str
    question: str
    claim: str
    topic: str
    values: tuple[int, ...]
    exception: str = ""
    """Added to the rule, and repeated in the answer's conditions."""


@dataclass(frozen=True)
class Example:
    """A question, the paragraphs that go with it, and the right answer."""

    example_id: str
    library: str
    question: str
    paragraphs: dict[str, str]
    must_refuse: bool
    answer: str

    def messages(self) -> list[dict[str, str]]:
        """Return the prompt. Training and checking use the same one."""
        listed = "\n".join(f"[{key}] {text}" for key, text in self.paragraphs.items())
        question = f"PARAGRAPHS\n{listed}\n\nQUESTION\n{self.question}"
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ]


TRAINING_LIBRARIES = (
    "Banyan Lane Library",
    "Copper Kettle Library",
    "Driftwood Library",
    "Harbour Steps Library",
    "Indigo Mill Library",
    "Juniper Court Library",
    "Lantern Street Library",
    "Marigold Library",
    "Old Ferry Library",
    "Quarry Hill Library",
)
CHECK_LIBRARIES = (
    "Almond Tree Library",
    "Bluebell Yard Library",
    "Cedar Gate Library",
    "Falcon Bridge Library",
    "Glasshouse Library",
    "Pebble Beach Library",
)

TRAINING_KINDS = (
    Kind(
        "A member of {library} may keep a borrowed book for {value} days",
        "The desk stamps the date inside the cover.",
        "For how many days may a member of {library} keep a borrowed book?",
        "A member may keep a borrowed book for {value} days.",
        "how long a member may keep a borrowed book",
        (7, 10, 14, 21, 28),
        "unless another member has reserved it",
    ),
    Kind(
        "{library} lends at most {value} books to one member at a time",
        "Magazines are counted separately.",
        "How many books can one member borrow from {library} at the same time?",
        "One member can have at most {value} books at a time.",
        "how many books one member can borrow at a time",
        (2, 3, 4, 5, 6),
    ),
    Kind(
        "{library} shall charge {value} rupees for each day that a book is late",
        "The money pays for new shelves.",
        "What does {library} charge for each day that a book is late?",
        "The charge is {value} rupees for each late day.",
        "the charge for a late book",
        (1, 2, 5, 8, 12),
        "except on days when the library is closed",
    ),
    Kind(
        "{library} shall hold a reserved book at the desk for {value} days",
        "A card with the member's number is put inside it.",
        "For how many days does {library} hold a reserved book at the desk?",
        "A reserved book is held at the desk for {value} days.",
        "how long a reserved book is held",
        (2, 3, 4, 6, 9),
    ),
    Kind(
        "A member of {library} may renew the same loan {value} times",
        "Renewals can be made at the desk or by letter.",
        "How many times may a member of {library} renew the same loan?",
        "The same loan may be renewed {value} times.",
        "how often a loan may be renewed",
        (2, 3, 4, 5, 7),
        "provided that nobody else is waiting for the book",
    ),
    Kind(
        "A new membership card from {library} shall cost {value} rupees",
        "The old card must be handed in if it is found.",
        "What does a new membership card from {library} cost?",
        "A new membership card costs {value} rupees.",
        "the cost of a new membership card",
        (15, 20, 25, 40, 60),
    ),
    Kind(
        "Children under {value} years must visit {library} with an adult",
        "The adult can wait in the reading corner.",
        "Under what age must a child visit {library} with an adult?",
        "Children under {value} years must come with an adult.",
        "the age under which a child needs an adult",
        (6, 8, 9, 10, 12),
    ),
)
CHECK_KINDS = (
    Kind(
        "A visitor to {library} may use a locker for {value} hours",
        "Keys are kept in a tin near the entrance.",
        "For how many hours may a visitor to {library} use a locker?",
        "A visitor may use a locker for {value} hours.",
        "how long a visitor may use a locker",
        (2, 3, 5, 6, 11),
    ),
    Kind(
        "{library} shall print at most {value} pages a week for one person",
        "Both sides of the paper are used.",
        "How many pages a week does {library} print for one person?",
        "At most {value} pages a week are printed for one person.",
        "how many pages can be printed",
        (18, 24, 30, 45, 70),
        "except for schoolwork",
    ),
    Kind(
        "The music room of {library} must be booked {value} days ahead",
        "Bookings are written in the green notebook.",
        "How many days ahead must the music room of {library} be booked?",
        "The music room must be booked {value} days ahead.",
        "how early the music room must be booked",
        (3, 4, 8, 13, 16),
    ),
)


def _rule(kind: Kind, library: str, value: int) -> str:
    exception = f", {kind.exception}" if kind.exception else ""
    return kind.rule.format(library=library, value=value) + exception + "."


def _paragraph_id(library: str, number: int) -> str:
    return f"{library.removesuffix(' Library').lower().replace(' ', '-')}/{number}@v1"


def _example(
    example_id: str,
    kinds: Sequence[Kind],
    libraries: Sequence[str],
    at: int,
    *,
    must_refuse: bool,
    chance: random.Random,
) -> Example:
    """Build one question. The twin rule of another library is always there to mislead."""
    kind, filler = kinds[at % len(kinds)], kinds[(at + 1) % len(kinds)]
    # Each check library is asked about once. The training libraries are asked about in turn.
    library = libraries[at % len(libraries)]
    other = chance.choice([name for name in libraries if name != library])
    value, twin_value = chance.sample(kind.values, 2)
    right_id, filler_id, twin_id = (
        _paragraph_id(name, number)
        for name, number in zip(
            (library, library, other), chance.sample(range(1, 60), 3), strict=True
        )
    )
    paragraphs = [
        (filler_id, f"{_rule(filler, library, chance.choice(filler.values))} {filler.extra}"),
        (twin_id, f"{_rule(kind, other, twin_value)} {kind.extra}"),
    ]
    quote = _rule(kind, library, value)
    answer: dict[str, object]
    if must_refuse:
        missing = f"The paragraphs don't say {kind.topic} at {library}."
        answer = {"quotes": [], "claims": [], "conditions": [], "missing": missing}
    else:
        paragraphs.append((right_id, f"{quote} {kind.extra}"))
        claim = kind.claim.format(value=value)
        answer = {
            "quotes": [{"paragraph_id": right_id, "text": quote}],
            "claims": [{"text": claim, "quote_indexes": [0], "essential": True}],
            "conditions": [kind.exception] if kind.exception else [],
            "missing": None,
        }
    chance.shuffle(paragraphs)
    return Example(
        example_id=example_id,
        library=library,
        question=kind.question.format(library=library),
        paragraphs=dict(paragraphs),
        must_refuse=must_refuse,
        answer=json.dumps(answer, ensure_ascii=False),
    )


def _examples(
    name: str,
    kinds: Sequence[Kind],
    libraries: Sequence[str],
    *,
    answerable: int,
    missing: int,
    seed: int,
) -> list[Example]:
    chance = random.Random(seed)  # noqa: S311 - repeatable on purpose, and not a secret
    examples = [
        _example(
            f"{name}-{at + 1:02}",
            kinds,
            libraries,
            at,
            must_refuse=at >= answerable,
            chance=chance,
        )
        for at in range(answerable + missing)
    ]
    chance.shuffle(examples)
    return examples


def training_examples(seed: int = SEED) -> list[Example]:
    """Return 14 questions with an answer, and 6 where the model must refuse (TRN-05)."""
    return _examples(
        "train", TRAINING_KINDS, TRAINING_LIBRARIES, answerable=14, missing=6, seed=seed
    )


def check_questions(seed: int = SEED + 1) -> list[Example]:
    """Return 4 questions with an answer and 2 without. They share nothing with the training."""
    return _examples("check", CHECK_KINDS, CHECK_LIBRARIES, answerable=4, missing=2, seed=seed)


def as_bytes(examples: Sequence[Example]) -> bytes:
    """Write the examples as JSON lines, always in the same way."""
    lines = (
        json.dumps(
            {
                "id": example.example_id,
                "must_refuse": example.must_refuse,
                "messages": [*example.messages(), {"role": "assistant", "content": example.answer}],
            },
            ensure_ascii=False,
        )
        for example in examples
    )
    return "".join(f"{line}\n" for line in lines).encode()


def sha256_of(examples: Sequence[Example]) -> str:
    """Return the hash that goes with a trained adapter (TRN-10)."""
    return hashlib.sha256(as_bytes(examples)).hexdigest()
