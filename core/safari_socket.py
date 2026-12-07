"""Safe, dependency-free client for the local CurlSafariServer socket."""

from __future__ import annotations

import errno
import json
import os
import socket
import time
from urllib.parse import urlparse


DEFAULT_SOCKET_PATH = "/private/tmp/curl-safari.sock"
MAX_RESPONSE_BYTES = 1_048_576
DEFAULT_TIMEOUT_SECONDS = 10.0


class SafariSocketError(RuntimeError):
    """Sanitized local transport failure with a stable code and safe step."""

    _MESSAGES = {
        "safari_socket_access_denied": "macOS denied access to the local Safari cookie service",
        "safari_socket_service_unavailable": "The local Safari cookie service is not running",
        "safari_socket_timeout": "Timed out waiting for the local Safari cookie service",
        "safari_socket_io_error": "Could not communicate with the local Safari cookie service",
        "safari_socket_invalid_response": "The local Safari cookie service returned an invalid response",
    }

    def __init__(self, code: str, step: str):
        if code not in self._MESSAGES:
            code = "safari_socket_io_error"
        if step not in {"connect", "send", "read", "decode"}:
            step = "read"
        self.code = code
        self.step = step
        super().__init__(f"{self._MESSAGES[code]} (step: {step})")


def _remaining_timeout(deadline: float | None, step: str) -> float:
    if deadline is None:
        return DEFAULT_TIMEOUT_SECONDS
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SafariSocketError("safari_socket_timeout", step)
    return min(DEFAULT_TIMEOUT_SECONDS, remaining)


def _error_code(exc: OSError, step: str) -> str:
    if isinstance(exc, (socket.timeout, TimeoutError)) or exc.errno == errno.ETIMEDOUT:
        return "safari_socket_timeout"
    if exc.errno in (errno.EPERM, errno.EACCES):
        return "safari_socket_access_denied"
    if step == "connect" and exc.errno in (errno.ENOENT, errno.ECONNREFUSED):
        return "safari_socket_service_unavailable"
    return "safari_socket_io_error"


def _read_response(client: socket.socket, deadline: float | None) -> bytes:
    response = bytearray()
    while len(response) <= MAX_RESPONSE_BYTES:
        try:
            client.settimeout(_remaining_timeout(deadline, "read"))
            chunk = client.recv(min(65_536, MAX_RESPONSE_BYTES + 1 - len(response)))
        except (OSError, TimeoutError) as exc:
            raise SafariSocketError(_error_code(exc, "read"), "read") from None
        if deadline is not None and time.monotonic() >= deadline:
            raise SafariSocketError("safari_socket_timeout", "read")
        if not chunk:
            break
        newline = chunk.find(b"\n")
        if newline >= 0:
            if len(response) + newline + 1 > MAX_RESPONSE_BYTES:
                raise SafariSocketError("safari_socket_invalid_response", "decode")
            response.extend(chunk[:newline + 1])
            return bytes(response)
        response.extend(chunk)
        if len(response) > MAX_RESPONSE_BYTES:
            raise SafariSocketError("safari_socket_invalid_response", "decode")
    return bytes(response)


def fetch_cookie_jar(url: str, *, deadline: float | None = None) -> str:
    """Fetch a domain-scoped cookie jar in memory; never logs or persists it.

    ``deadline`` is an optional absolute value from ``time.monotonic()``.
    Without it, each socket operation retains the historical 10-second limit.
    """
    host = urlparse(url).hostname
    if not host:
        raise SafariSocketError("safari_socket_invalid_response", "decode")
    socket_path = os.environ.get("CURL_SAFARI_SOCKET_PATH", DEFAULT_SOCKET_PATH)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            try:
                client.settimeout(_remaining_timeout(deadline, "connect"))
                client.connect(socket_path)
            except (OSError, TimeoutError) as exc:
                raise SafariSocketError(_error_code(exc, "connect"), "connect") from None

            request = json.dumps({"op": "fetch", "domain": host, "url": url}).encode() + b"\n"
            try:
                client.settimeout(_remaining_timeout(deadline, "send"))
                client.sendall(request)
            except (OSError, TimeoutError) as exc:
                raise SafariSocketError(_error_code(exc, "send"), "send") from None

            response = _read_response(client, deadline)
    except SafariSocketError:
        raise
    except OSError as exc:
        # Also sanitize failures from socket creation or socket cleanup.
        step = "connect"
        raise SafariSocketError(_error_code(exc, step), step) from None

    if len(response) > MAX_RESPONSE_BYTES:
        raise SafariSocketError("safari_socket_invalid_response", "decode")
    try:
        payload = json.loads(response)
    except (ValueError, UnicodeError, TypeError):
        raise SafariSocketError("safari_socket_invalid_response", "decode") from None
    if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("cookie_jar"), str):
        raise SafariSocketError("safari_socket_invalid_response", "decode")
    return payload["cookie_jar"]
