"""A careful upper limit for the tokens of a text, without a tokenizer (RET-02).

The reranker, ``bge-reranker-base``, cuts its input at 512 tokens without saying so. Its tokenizer
isn't in this repository, so we count too many on purpose:

- One token for every 3 letters of a word, rounded up. English words have about 4 to 5 letters to a
  token in this kind of tokenizer.
- One for every letter of a word in capitals, such as KYC, and for every digit.
- One for every other sign, and one more if it follows a space, because the space can become a
  token of its own.

This is no proof for each single word: a rare word can need more. Over a whole piece, the common
words leave far more room than rare ones use. And a piece may have 349 tokens by this count, so 163
are left for the question and for what we didn't expect.
"""

import re

PIECE_LIMIT = 350
"""A piece with its header stays under this."""
QUESTION_LIMIT = 120
CONTEXT_LIMIT = 4_000
"""The evidence for one question, all together (PRD 7.3)."""

_UNIT = re.compile(r"(?P<capitals>[A-Z]{2,})|(?P<word>[A-Z]?[a-z]+|[A-Z])|\d|(?P<sign>\S)")


def at_most_tokens(text: str) -> int:
    """Return a number that the real count should never pass."""
    total = 0
    for unit in _UNIT.finditer(text):
        if unit["capitals"]:
            total += len(unit[0])
        elif unit["word"]:
            total += -(-len(unit[0]) // 3)
        elif unit["sign"]:
            follows_space = unit.start() == 0 or text[unit.start() - 1].isspace()
            total += 1 + follows_space
        else:
            total += 1
    return total
