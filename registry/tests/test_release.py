"""Exercise the HTTP requests made by the release action."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from registry.protocol import digest
from registry.release import Client
from registry.transport import USER_AGENT


class Release(unittest.TestCase):
    def test_publish(self):
        archive = b"module"
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def handle_request(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                calls.append(
                    (
                        self.command,
                        self.headers["User-Agent"],
                        self.headers["Authorization"],
                    )
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(archive if self.command == "GET" else b"{}")

            do_GET = do_PUT = do_POST = handle_request

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                client = Client(
                    f"http://127.0.0.1:{server.server_port}", lambda: "workflow"
                )
                client.publish("owner/lib", "1", archive, {"sha256": digest(archive)})
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(
            calls,
            [
                ("PUT", USER_AGENT, "Bearer workflow"),
                ("GET", USER_AGENT, None),
                ("POST", USER_AGENT, "Bearer workflow"),
            ],
        )
