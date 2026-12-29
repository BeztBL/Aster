"""Exercise rejected loopback requests without touching application data."""
from http.client import HTTPMessage
from io import BytesIO
import unittest
from unittest.mock import Mock, patch

import desktop_app as app


class RejectedBodyTests(unittest.TestCase):
    def handler(self, *lengths):
        handler = object.__new__(app.Handler)
        handler.connection = Mock()
        handler.headers = HTTPMessage()
        for length in lengths:
            handler.headers["Content-Length"] = length
        handler.rfile = BytesIO(b"dataextra")
        return handler

    def test_discard_only_declared_bytes(self):
        handler = self.handler("4")
        handler._discard_rejected_body()
        self.assertEqual(handler.rfile.read(), b"extra")

    def test_skip_large_invalid_ambiguous_or_already_read_bodies(self):
        for lengths in [(), ("-1",), ("65537",), ("4", "4"), ("9" * 5000,)]:
            handler = self.handler(*lengths)
            handler._discard_rejected_body()
            self.assertEqual(handler.rfile.tell(), 0)
        handler = self.handler("4")
        handler.headers["Transfer-Encoding"] = "chunked"
        handler._discard_rejected_body()
        self.assertEqual(handler.rfile.tell(), 0)
        handler = self.handler("4")
        handler.body(4, lambda _: None)
        handler._discard_rejected_body()
        self.assertEqual(handler.rfile.tell(), 4)

    def test_slow_client_has_a_single_deadline(self):
        handler = self.handler("4")
        handler.rfile = Mock()
        handler.rfile.read1.return_value = b"d"
        with patch.object(app.time, "monotonic", side_effect=[0, 0.01, 0.3]):
            handler._discard_rejected_body()
        handler.rfile.read1.assert_called_once_with(4)
