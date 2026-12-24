"""Compares sentences by the words that carry their meaning. It is rough on purpose, and in code."""

import re

from niyam_core.values import plain

_WORD = re.compile(r"\d[\d,.]*\d|\w+")
_SMALL = frozenset(
    """
    a an the and or but if when while of in on at to for from by with without within into as is
    are be been being was were it its itself this that these those they them their there he she
    his her we our you your who whom whose which what where not no nor any all each every some
    such than then so also only one other another same more most less least do does did has have
    had having can could may might must shall should will would need ought provided except
    unless however further case
    """.split()  # noqa: SIM905 - as a list it would be 100 lines long
)
_IRREGULAR = {"children": "child", "men": "man", "women": "woman", "paid": "pay", "kept": "keep"}
_IRREGULAR |= {"sent": "send", "given": "give", "held": "hold", "made": "make", "lent": "lend"}
_ENDINGS = ("ations", "ation", "ingly", "ings", "ing", "edly", "ies", "ied", "ed", "es", "s", "ly")


def stem(word: str) -> str:
    """Cut the usual endings, so that "repairs" and "repaired" are one word."""
    word = _IRREGULAR.get(word, word)
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not word.endswith("ss"):
            word = word.removesuffix(ending) + ("y" if ending in ("ies", "ied") else "")
            break
    if len(word) > 4 and word[-1] == word[-2] and word[-1] not in "aeiou":  # cancelled, cancels
        return word[:-1]
    return word.removesuffix("e") if len(word) > 3 else word


def content(text: str) -> frozenset[str]:
    """Return the stems of the words that carry meaning."""
    words = (word.replace(",", "") for word in _WORD.findall(plain(text)))
    return frozenset(stem(word) for word in words if word not in _SMALL)
