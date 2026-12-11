"""One error shape for every error: {"error": {"code": "...", "message": "...", "details": {}}}."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException


class ErrorFields(BaseModel):
    code: str
    message: str
    details: dict[str, Any]


class ErrorReply(BaseModel):
    """The one error shape, as `/openapi.json` shows it. `error_response` writes it."""

    error: ErrorFields


def documented(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """A route's `responses`: the error shape under each error status that the route can answer."""
    return {status: {"model": ErrorReply, "description": HTTPStatus(status).phrase} for status in statuses}


class ApiError(Exception):
    """An error that a route raises on purpose, such as 409 for a period that is not synced."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers


def error_response(
    status: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details or {}}}
    return JSONResponse(body, status_code=status, headers=headers)


async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
    return error_response(exc.status, exc.code, exc.message, exc.details, exc.headers)


async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
    code = HTTPStatus(exc.status_code).phrase.lower().replace(" ", "_")
    return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)


async def _invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Only the place and the reason: the rejected input is not echoed back.
    errors = [{"field": ".".join(str(part) for part in error["loc"]), "reason": error["msg"]} for error in exc.errors()]
    return error_response(422, "invalid_request", "The request is not valid.", {"errors": errors})


async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    # The exception text stays in the server log, where secrets are hidden, and never reaches the caller.
    return error_response(500, "internal_error", "The server failed to handle the request.")


HANDLERS: dict[int | type[Exception], Any] = {
    ApiError: _api_error,
    HTTPException: _http_error,
    RequestValidationError: _invalid_request,
    Exception: _unexpected,
}
