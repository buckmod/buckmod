"""Exercise the HTTP requests made by the release action."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from registry import digest
from registry.metadata import read_package, verify_snapshots
from registry.release import USER_AGENT, Client, prepare_files


class Release(unittest.TestCase):
    def test_lock_is_data(self):
        record = b'{"schema":"buckmod.package/v1","name":"lib","public":{"version":"1"},"registry":{},"sources":[]}'

        def files(doc):
            return {
                "MODULE.bzl": (b'fail("never execute")', False),
                ".buckconfig.d/modules.lock": (
                    b"# generated\n# buckmod.package " + doc + b"\n",
                    False,
                ),
            }

        self.assertEqual(read_package("owner/lib@1", files(record)), ({}, {}))
        data, entry = prepare_files(files(record), "owner/lib", "1")
        self.assertEqual(entry, {"sha256": digest(data)})
        with self.assertRaisesRegex(ValueError, "missing MODULE.bzl"):
            read_package("owner/lib@1", {})
        for invalid in (
            record.replace(b'"version":"1"', b'"version":"1","deps":{"leaf":"1"}'),
            record.replace(b'"version":"1"', b'"version":"1","tags":{}'),
            record.replace(b'"lib"', b'"other"'),
            record.replace(b'"version":"1"', b'"version":"1","version":"1"'),
            record.replace(b'"sources":[]', b'"sources":[{}]'),
        ):
            with self.assertRaises(ValueError):
                read_package("owner/lib@1", files(invalid))

    def test_registry_closure(self):
        leaf = {"sha256": "a" * 64, "url": "https://example.org/leaf"}
        index = {"app@1": {"deps": {"leaf": "1"}}, "leaf@1": leaf}
        verify_snapshots(index, {"app@1": {"leaf@1": leaf}})
        for snapshot in (
            {},
            {"leaf@1": dict(leaf, sha256="b" * 64)},
            {"app@1": {}, "leaf@1": leaf},
        ):
            with self.assertRaises(ValueError):
                verify_snapshots(index, {"app@1": snapshot})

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
