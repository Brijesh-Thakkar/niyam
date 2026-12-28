"""Prints what `make site-demo` and `make smoke` check, and whether it was right."""

from http_client import Reply

META = "/api/v1/meta"


class Checks:
    """Prints each check, and remembers whether all of them passed."""

    def __init__(self) -> None:
        """Start with no checks."""
        self.all_passed = True

    def title(self, text: str) -> None:
        """Start a new group."""
        print(f"\n{text}")

    def reply(self, request: str, reply: Reply, expected: int) -> None:
        """Check a status, and print the body unless it is a page."""
        self.that(f"{request} -> {reply.status}, expected {expected}", reply.status == expected)
        if "text/html" not in reply.headers.get("content-type", ""):
            print(f"         {reply.body}")

    def that(self, claim: str, passed: bool) -> None:
        """Check anything else."""
        print(f"  {'ok   ' if passed else 'WRONG'}  {claim}")
        self.all_passed &= passed
