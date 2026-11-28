"""Authentication hook.

The demo has no auth: the acting user is whatever name the client sends
(``X-User`` header, or the ``user`` field of a request body). To add real auth,
install an authenticator that maps a request to a verified user name (or raises
``HTTPException(401)``); every endpoint that changes state goes through it:

    from mfgr.api import auth
    auth.set_authenticator(my_oidc_check)   # (request) -> str | None

When an authenticator returns a name, that name wins over anything the client
claims in the body.
"""

from __future__ import annotations

from typing import Callable

from fastapi import Request

Authenticator = Callable[[Request], "str | None"]


def _demo(request: Request) -> str | None:
    name = request.headers.get("x-user", "").strip()
    return name or None


_authenticator: Authenticator = _demo


def set_authenticator(fn: Authenticator | None) -> None:
    global _authenticator
    _authenticator = fn or _demo


def current_user(request: Request) -> str | None:
    """FastAPI dependency: the authenticated user, or None in the no-auth demo."""
    return _authenticator(request)


def actor(authenticated: str | None, claimed: str | None) -> str | None:
    if authenticated:
        return authenticated
    claimed = (claimed or "").strip()
    return claimed or None
