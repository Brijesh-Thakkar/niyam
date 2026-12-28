"""Error responses. They carry a request ID and nothing about the cause (SEC-18)."""

from starlette.responses import JSONResponse

MESSAGES = {
    400: ("bad_request", "The request is not valid."),
    401: ("unauthorized", "The request is not authorized."),
    404: ("not_found", "Nothing was found at this address."),
    405: ("method_not_allowed", "This address does not accept this method."),
    413: ("too_large", "The request body is too large."),
    422: ("invalid_request", "The request does not match what this address accepts."),
    500: ("internal_error", "Something went wrong."),
    503: ("unavailable", "The service is not available right now."),
}


REFUSED = {
    "asking_is_off": (503, "Questions can't be asked right now."),
    "bot_check_failed": (403, "The check against bots must be done again."),
    "key_reused": (409, "This key belongs to another question."),
}


class Refused(Exception):
    """A question that isn't taken. The page explains each code in its own words."""

    def __init__(self, code: str) -> None:
        """Take a code from ``REFUSED``, so nothing that was sent can be in it."""
        super().__init__(code)
        self.code = code
        self.status, self.message = REFUSED[code]


def error_response(status: int, request_id: str, refused: Refused | None = None) -> JSONResponse:
    """Build the response for a status. The text is fixed, so it can't leak anything."""
    code, message = MESSAGES.get(status, MESSAGES[500] if status >= 500 else MESSAGES[400])
    if refused:
        code, message = refused.code, refused.message
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request_id}}, status_code=status
    )
