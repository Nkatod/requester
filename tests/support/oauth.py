"""OAuth2 mock endpoints (docs/TESTING.md section 3).

Stub: the endpoints answer ``501`` until the full mock (authorize with auto-approve, token with
PKCE verification, refresh) is implemented in T-056.
"""

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


async def _not_implemented(request: Request) -> Response:
    return JSONResponse(
        {"error": "not_implemented", "error_description": "OAuth2 mock is added in T-056"},
        status_code=501,
    )


def routes() -> list[Route]:
    """Routes of the OAuth2 mock, to be merged into the test application."""
    return [
        Route(path, _not_implemented, methods=ALL_METHODS)
        for path in ("/oauth2/authorize", "/oauth2/token", "/oauth2/refresh")
    ]
