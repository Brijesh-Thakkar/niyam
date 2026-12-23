"""Reads robots.txt as RFC 9309 describes it (COR-01).

Python's own ``urllib.robotparser`` takes the first rule that matches, where the standard takes the
longest one.
"""

import re
from dataclasses import dataclass
from typing import Self
from urllib.parse import quote

OUR_NAME = "niyambot"
_ESCAPE = re.compile(r"%([0-9A-Fa-f]{2})")
_UNRESERVED = re.compile(r"[A-Za-z0-9._~-]")
_SECONDS = re.compile(r"\d{1,6}(?:\.\d{1,6})?")


@dataclass(frozen=True)
class RobotsRules:
    """The rules that apply to this program."""

    rules: tuple[tuple[str, bool], ...] = ()
    """Each pattern, and whether it allows."""
    crawl_delay: float = 0
    """Seconds between requests, or 0 if the file doesn't ask for any."""

    @classmethod
    def parse(cls, text: str) -> Self:
        """Take the groups that name us, or else the groups for everyone."""
        groups: dict[str, list[tuple[str, str]]] = {}
        names: list[str] = []
        in_names = False
        for line in text.removeprefix("\ufeff").splitlines():
            field, colon, value = line.partition("#")[0].partition(":")
            if not colon:
                continue
            field, value = field.strip().lower(), value.strip()
            if field == "user-agent":
                # A name after a rule starts a new group.
                names = [*names, _name(value)] if in_names else [_name(value)]
                groups.setdefault(names[-1], [])
                in_names = True
            elif field in {"allow", "disallow", "crawl-delay"}:
                in_names = False
                for name in names:
                    groups[name].append((field, value))
        ours = groups.get(OUR_NAME, groups.get("*", []))
        delays = [float(value) for field, value in ours if _is_delay(field, value)]
        return cls(
            rules=tuple(
                (_normalise(value), field == "allow")
                for field, value in ours
                if field != "crawl-delay" and value
            ),
            crawl_delay=max(delays, default=0),
        )

    def allows(self, path: str) -> bool:
        """Say whether we may ask for this path, which includes the query string."""
        path = _normalise(path)
        if path == "/robots.txt":
            return True
        matching = [(len(pattern), allow) for pattern, allow in self.rules if _match(pattern, path)]
        # The longest pattern wins. True sorts after False, so "allow" wins a tie.
        return max(matching, default=(0, True))[1]


def _name(value: str) -> str:
    return value.partition("/")[0].strip().lower()


def _is_delay(field: str, value: str) -> bool:
    return field == "crawl-delay" and _SECONDS.fullmatch(value) is not None


def _normalise(path: str) -> str:
    """Write an address in one way, so that two spellings of it are equal."""

    def decode(match: re.Match[str]) -> str:
        character = chr(int(match[1], 16))
        return character if _UNRESERVED.fullmatch(character) else match[0].upper()

    return _ESCAPE.sub(decode, quote(path, safe="%/:?#[]@!$&'()*+,;=~"))


def _match(pattern: str, path: str) -> bool:
    """Match * and a final $ without a regular expression, which a hostile file could make slow."""
    to_the_end = pattern.endswith("$")
    first, *others = pattern.removesuffix("$").split("*")
    if not path.startswith(first):
        return False
    at = len(first)
    last = others.pop() if others else None
    for part in others:
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    if not to_the_end:
        return last is None or path.find(last, at) >= 0
    if last is None:
        return at == len(path)
    return len(path) - len(last) >= at and path.endswith(last)
