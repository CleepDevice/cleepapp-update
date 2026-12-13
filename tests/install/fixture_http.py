# -*- coding: utf-8 -*-
"""Serve TF fixture archives over localhost (Download uses requests, not file://)."""

from __future__ import annotations

import logging
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

_RESOURCES = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "resources"))


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # pylint: disable=redefined-builtin
        logging.getLogger("fixture_http").debug("%s - %s", self.address_string(), format % args)


class FixtureHttpServer:
    """Tiny static HTTP server rooted on a fixtures directory."""

    def __init__(self, subdirectory):
        directory = os.path.join(_RESOURCES, subdirectory)
        if not os.path.isdir(directory):
            raise FileNotFoundError('Missing fixtures directory "%s"' % directory)
        handler = partial(_QuietHandler, directory=directory)
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        self.base_url = "http://127.0.0.1:%d" % self.port
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self):
        self._thread.start()
        return self.base_url

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()
