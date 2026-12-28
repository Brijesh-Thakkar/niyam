"""The states of an answer, and which may follow which (PRD 12.2)."""

from enum import StrEnum


class State(StrEnum):
    """Where an answer is."""

    QUEUED = "queued"
    CHECKING = "checking"
    SEARCHING = "searching"
    WRITING = "writing"
    VERIFYING = "verifying"
    ANSWERED = "answered"
    REFUSED = "refused"
    FAILED = "failed"
    LIMIT_REACHED = "limit_reached"


FINAL = frozenset({State.ANSWERED, State.REFUSED, State.FAILED, State.LIMIT_REACHED})
_ANY_TIME = frozenset({State.FAILED, State.LIMIT_REACHED})
_NEXT = {
    State.QUEUED: {State.CHECKING},
    State.CHECKING: {State.SEARCHING},
    State.SEARCHING: {State.WRITING, State.REFUSED},
    State.WRITING: {State.VERIFYING},
    State.VERIFYING: {State.ANSWERED, State.REFUSED},
}


def before(state: State) -> list[str]:
    """Return the states that this one may follow. A final state is never left."""
    return [one.value for one, after in _NEXT.items() if state in after | _ANY_TIME]
