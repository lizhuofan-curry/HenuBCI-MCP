"""Structured error helpers for MCP bridge and runtime responses."""

from __future__ import annotations

from typing import Any


def make_error(
    message: str,
    *,
    code: str,
    retryable: bool = False,
    next_action: str | None = None,
) -> dict[str, Any]:
    """Build a structured error dict backwards-compatible with `"error" in reply`."""
    payload: dict[str, Any] = {
        "error": str(message),
        "code": str(code),
        "retryable": bool(retryable),
    }
    if next_action is not None:
        payload["next_action"] = str(next_action)
    return payload
