"""Who may call each route (SEC-04). A route with no rule here stops the app from starting."""

from collections.abc import Iterable
from enum import StrEnum

from starlette.routing import BaseRoute, Route


class Access(StrEnum):
    """Who may call a route."""

    UNSIGNED = "unsigned"  # anyone who can reach the API
    SIGNED = "signed"  # only the edge Worker


ACCESS_RULES: dict[tuple[str, str], Access] = {
    ("GET", "/healthz"): Access.UNSIGNED,
    ("GET", "/readyz"): Access.SIGNED,
    ("GET", "/api/v1/meta"): Access.SIGNED,
    ("POST", "/api/v1/questions"): Access.SIGNED,
    ("GET", "/api/v1/answers/{answer_id}"): Access.SIGNED,
}


def needs_signature(method: str, path: str) -> bool:
    """Everything needs a signature unless a rule says otherwise, even an unknown path."""
    return ACCESS_RULES.get((method, path)) is not Access.UNSIGNED


def undeclared_routes(routes: Iterable[BaseRoute]) -> list[str]:
    """List every route and method that has no access rule."""
    undeclared = []
    for route in routes:
        if not isinstance(route, Route):
            # A mount or a websocket can't be declared, so it is never allowed.
            undeclared.append(repr(route))
            continue
        undeclared += [
            f"{method} {route.path}"
            for method in sorted(route.methods or {"any method"})
            if (method, route.path) not in ACCESS_RULES
        ]
    return undeclared
