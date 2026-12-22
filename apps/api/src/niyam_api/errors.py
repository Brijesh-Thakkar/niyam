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


def error_response(status: int, request_id: str) -> JSONResponse:
    """Build the response for a status. The text is fixed, so it can't leak anything."""
    code, message = MESSAGES.get(status, MESSAGES[500] if status >= 500 else MESSAGES[400])
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request_id}}, status_code=status
    )
