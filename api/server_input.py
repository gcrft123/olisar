"""Request bodies that carry a server and, once, the password of an account on it.

FastAPI answers a body it can't read with what was sent, password included. ``ServerRoute``
answers ``{ok: False, error}`` instead, like any other server the app can't use, and
``ServerIn`` accepts loose types so that a bad port gets its own sentence from
``olisar.runtime.machine.parse_target``.
"""

from __future__ import annotations

from typing import Callable

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, SecretStr


class ServerIn(BaseModel):
    host: str | None = ""  # an address, or user@host:port
    user: str | None = ""
    port: int | str | None = None
    password: SecretStr | None = None  # the account's; used for this request and not kept

    @property
    def where(self) -> dict:
        """The keyword arguments the ``remote`` functions take beside the host and user."""
        return {"port": self.port, "password": self.password.get_secret_value() if self.password else ""}

    def forwarded(self) -> dict:
        """The body as sent, for the gateway to pass on to a bot."""
        return {**self.model_dump(), "password": self.where["password"]}


class ServerRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()
        takes_password = any(
            isinstance(kind, type) and issubclass(kind, ServerIn)
            for kind in (p.field_info.annotation for p in self.dependant.body_params)
        )
        if not takes_password:
            return handler

        async def quiet(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse({
                    "ok": False, "error": "Olisar couldn't read that server's details. Check the address, user and port.",
                    "needs_password": False, "fix": "", "stage": "address", "platform": "",
                })

        return quiet
