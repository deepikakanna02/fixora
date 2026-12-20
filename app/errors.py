"""
errors.py
---------
One error shape for every endpoint:

    {"detail": ..., "code": "not_found", "request_id": "3f2c..."}

`detail` stays where FastAPI puts it (a message, or the list of validation
errors), so existing clients keep working; `code` is stable for programs and
`request_id` matches the X-Request-ID header and the server's log lines.
Unexpected exceptions become a 500 that says nothing about the internals;
RequestContextMiddleware renders that one, so it still carries the id.
"""
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logging_setup import request_id_var

CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 409: "conflict", 413: "payload_too_large",
    415: "unsupported_media_type", 422: "validation_error", 429: "rate_limited",
    500: "internal_error", 502: "bad_gateway", 503: "unavailable",
}


def error_body(status: int, detail, code: str | None = None, **extra) -> dict:
    return {"detail": detail, "code": code or CODES.get(status, "error"),
            "request_id": request_id_var.get(), **extra}


def _field(loc) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path", "form")]
    return ".".join(parts) or "request"


async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(error_body(exc.status_code, exc.detail), status_code=exc.status_code,
                        headers=getattr(exc, "headers", None))


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Echoing "input" back would return whole multi-megabyte logs; ctx.error
    # is the raw exception object, which serialises to {}.
    errors = []
    for e in exc.errors():
        item = {k: v for k, v in e.items() if k not in ("input", "url")}
        if isinstance(item.get("ctx"), dict):
            item["ctx"] = {k: v for k, v in item["ctx"].items() if k != "error"} or None
            if item["ctx"] is None:
                del item["ctx"]
        errors.append(item)
    first = errors[0] if errors else {}
    message = f"{_field(first.get('loc', ()))}: {first.get('msg', 'invalid')}" if first else "Invalid request"
    return JSONResponse(error_body(422, jsonable_encoder(errors), message=message), status_code=422)


def install(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
