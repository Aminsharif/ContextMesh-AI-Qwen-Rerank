from typing import Any, Optional


def success_response(
    data: Optional[Any] = None,
    message: str = "Success",
    meta: Optional[Any] = None,
) -> dict:
    return {
        "success": True,
        "message": message,
        "data": data,
        "meta": meta or {},
        "errors": None,
    }


def error_response(
    message: str,
    code: Optional[str] = None,
    errors: Optional[Any] = None,
) -> dict:
    payload = {
        "success": False,
        "message": message,
        "data": None,
        "meta": {},
        "errors": errors,
    }
    if code:
        payload["errors"] = {"code": code, **(errors or {})}
    return payload
