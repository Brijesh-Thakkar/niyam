"""Turn model calls or rule text on or off in production: `make switch` (SEC-28, LAW-05).

Only the builder runs this, in their own terminal. The API's role can't change a switch, so it asks
for the owner's address, as `make production-database` does. The API reads the switches from the
database every time, so a change works at once.
"""

import os
import sys
from collections.abc import Mapping

from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from niyam_api.answer_store import Switch
from niyam_core.clock import Clock, SystemClock
from private_errors import PrivateErrors, SafeError
from private_input import require_terminal
from production_database import ask_for_owner_address

VALUES = {"on": True, "off": False}
MEANING = {
    Switch.MODEL_CALLS: "questions are sent to the models",
    Switch.RULE_TEXT: "the page shows the text of the rules, and answers",
}


def wanted(environment: Mapping[str, str]) -> dict[Switch, bool]:
    """Read which switches to change. An empty result only shows them."""
    found = {}
    for switch in Switch:
        name = switch.value.upper()
        if given := environment.get(name):
            if given not in VALUES:
                raise SafeError(f"{name} must be on or off.")
            found[switch] = VALUES[given]
    return found


def change(owner: URL, changes: Mapping[Switch, bool], clock: Clock) -> dict[Switch, bool]:
    """Change them in one transaction, and return what both are afterwards."""
    engine = create_engine(owner, poolclass=NullPool, hide_parameters=True)
    try:
        with engine.begin() as connection:
            if connection.scalar(text("SELECT to_regclass('public.switches')")) is None:
                raise SafeError("This database has no switches yet. Run its migrations first.")
            for switch, is_on in changes.items():
                connection.execute(
                    text(
                        "INSERT INTO switches (name, is_on, changed_at) VALUES (:name, :on, :now)"
                        " ON CONFLICT (name) DO UPDATE SET is_on = :on, changed_at = :now"
                    ),
                    {"name": switch.value, "on": is_on, "now": clock.now()},
                )
            rows = connection.execute(text("SELECT name, is_on FROM switches")).all()
    except OperationalError:
        raise SafeError("The database didn't answer. Nothing was changed.") from None
    return {switch: (switch.value, True) in [tuple(row) for row in rows] for switch in Switch}


def main(environment: Mapping[str, str]) -> int:
    """Run in a terminal, or refuse."""
    with PrivateErrors():
        changes = wanted(environment)
        require_terminal()
        after = change(ask_for_owner_address(), changes, SystemClock())
    for switch, is_on in after.items():
        mark = " (changed now)" if switch in changes else ""
        print(f"{switch.value.upper()}={'on' if is_on else 'off'}{mark}: {MEANING[switch]}")
    if not all(after.values()):
        print("While one of them is off, the page takes no questions.")
    if not changes:
        print("Nothing was changed. To change one: make switch MODEL_CALLS=off")
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
