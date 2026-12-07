"""Offline tests for the local Safari socket transport."""

import errno
import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core"))
import safari_socket


class FakeSocket:
    def __init__(self, *, response=b'{"ok":true,"cookie_jar":""}\n', chunks=None, errors=None):
        self.chunks = list(chunks) if chunks is not None else [response]
        self.errors = errors or {}
        self.timeouts = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def settimeout(self, value):
        self.timeouts.append(value)

    def _fail(self, step):
        error = self.errors.get(step)
        if error:
            raise error

    def connect(self, _path):
        self._fail("connect")

    def sendall(self, _data):
        self._fail("send")

    def recv(self, _size):
        self._fail("read")
        return self.chunks.pop(0) if self.chunks else b""


class SafariSocketTests(TestCase):
    def fetch_with(self, fake):
        with patch.object(safari_socket.socket, "socket", return_value=fake):
            return safari_socket.fetch_cookie_jar("https://www.finn.no/messages")

    def test_returns_cookie_jar_without_transforming_it(self):
        jar = "# Netscape HTTP Cookie File\n"
        fake = FakeSocket(response=json.dumps({"ok": True, "cookie_jar": jar}).encode() + b"\n")
        self.assertEqual(self.fetch_with(fake), jar)

    def test_connect_errors_are_categorized_without_os_error_details(self):
        cases = (
            (OSError(errno.EPERM, "private detail"), "safari_socket_access_denied"),
            (FileNotFoundError(errno.ENOENT, "private detail"), "safari_socket_service_unavailable"),
        )
        for error, code in cases:
            with self.subTest(code=code):
                fake = FakeSocket(errors={"connect": error})
                with patch.object(safari_socket.socket, "socket", return_value=fake):
                    with self.assertRaises(safari_socket.SafariSocketError) as caught:
                        safari_socket.fetch_cookie_jar("https://www.finn.no/messages")
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(caught.exception.step, "connect")
                self.assertNotIn("private detail", str(caught.exception))

    def test_send_and_read_failures_identify_safe_step(self):
        for step, error, code in (
            ("send", OSError(errno.EIO, "private detail"), "safari_socket_io_error"),
            ("read", TimeoutError("private detail"), "safari_socket_timeout"),
        ):
            with self.subTest(step=step):
                fake = FakeSocket(errors={step: error})
                with patch.object(safari_socket.socket, "socket", return_value=fake):
                    with self.assertRaises(safari_socket.SafariSocketError) as caught:
                        safari_socket.fetch_cookie_jar("https://www.finn.no/messages")
                self.assertEqual((caught.exception.code, caught.exception.step), (code, step))
                self.assertNotIn("private detail", str(caught.exception))

    def test_invalid_and_oversized_service_responses_are_sanitized(self):
        for response in (b"private service error\n", b"x" * (safari_socket.MAX_RESPONSE_BYTES + 1)):
            with self.subTest(size=len(response)):
                fake = FakeSocket(response=response)
                with patch.object(safari_socket.socket, "socket", return_value=fake):
                    with self.assertRaises(safari_socket.SafariSocketError) as caught:
                        safari_socket.fetch_cookie_jar("https://www.finn.no/messages")
                self.assertEqual(caught.exception.code, "safari_socket_invalid_response")
                self.assertEqual(caught.exception.step, "decode")
                self.assertNotIn("private service error", str(caught.exception))

    def test_expired_absolute_deadline_stops_before_connect(self):
        fake = FakeSocket()
        with patch.object(safari_socket.socket, "socket", return_value=fake), patch.object(
            safari_socket.time, "monotonic", return_value=20.0
        ):
            with self.assertRaises(safari_socket.SafariSocketError) as caught:
                safari_socket.fetch_cookie_jar("https://www.finn.no/messages", deadline=19.0)
        self.assertEqual((caught.exception.code, caught.exception.step), ("safari_socket_timeout", "connect"))

    def test_absolute_deadline_is_enforced_while_response_arrives_in_small_chunks(self):
        now = [0.0]

        class DribblingSocket(FakeSocket):
            def recv(self, size):
                chunk = super().recv(size)
                now[0] += 2.0
                return chunk

        fake = DribblingSocket(chunks=[b'{"ok":true,', b'"cookie_jar":""}', b"\n"])
        with patch.object(safari_socket.socket, "socket", return_value=fake), patch.object(
            safari_socket.time, "monotonic", side_effect=lambda: now[0]
        ):
            with self.assertRaises(safari_socket.SafariSocketError) as caught:
                safari_socket.fetch_cookie_jar("https://www.finn.no/messages", deadline=3.5)
        self.assertEqual((caught.exception.code, caught.exception.step), ("safari_socket_timeout", "read"))
        self.assertEqual(len(fake.chunks), 1)
