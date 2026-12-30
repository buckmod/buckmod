"""Exercise the HTTP requests made by the release action."""

import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import call, patch
from urllib.error import HTTPError

from registry import digest, encode
from registry.metadata import read_package, verify_snapshots
from registry.release import USER_AGENT, Client, main, prepare_files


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


class ReleaseSet(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "release.json"
        self.client = Client("https://example.org", lambda: "workflow")
        self.items = []
        self.data = {}
        for name in ("suite.z", "suite.a"):
            pkg = "owner/" + name
            body = name.encode()
            sha = digest(body)
            path = self.root / f"modules/{pkg}/{sha}.tar.gz"
            path.parent.mkdir(parents=True)
            path.write_bytes(body)
            self.data[pkg] = path
            self.items.append({"package": pkg, "sha256": sha})
        self.doc = {
            "origin": self.client.origin,
            "version": "1",
            "packages": self.items,
        }
        self.path.write_bytes(encode(self.doc))

    def test_publishes_in_dependency_order(self):
        with (
            patch.object(self.client, "upload") as upload,
            patch.object(self.client, "request") as request,
            patch("registry.release.time.sleep"),
        ):
            self.client.publish_set("owner/suite", "1", self.path)
        self.assertEqual(
            upload.call_args_list,
            [call("owner/suite.z", b"suite.z"), call("owner/suite.a", b"suite.a")],
        )
        request.assert_called_once()
        path, body = request.call_args.args
        self.assertEqual(path, "publish-set")
        self.assertEqual(json.loads(body), {"packages": self.items})

    def test_preflight_prevents_partial_uploads(self):
        with patch.object(self.client, "upload") as upload:
            for changes in (
                {"origin": "https://other.org"},
                {"version": "2"},
                {"packages": []},
                {"packages": [self.items[0]] * 257},
                {"packages": self.items + self.items},
                {"packages": [dict(self.items[0], package="owner/suite2.extra")]},
                {"packages": [dict(self.items[0], package="another/suite.z")]},
                {"packages": [dict(self.items[0], sha256="../bad")]},
            ):
                self.path.write_bytes(encode(self.doc | changes))
                with self.assertRaises(ValueError):
                    self.client.publish_set("owner/suite", "1", self.path)
            self.path.write_bytes(encode(self.doc))
            self.data["owner/suite.a"].write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "digest"):
                self.client.publish_set("owner/suite", "1", self.path)
            upload.assert_not_called()

    def test_retry_after(self):
        with (
            patch("registry.release.http.open") as http_open,
            patch("registry.release.time.sleep") as sleep,
        ):
            http_open.side_effect = [
                HTTPError(
                    "https://example.org",
                    429,
                    "rate",
                    {"Retry-After": "10"},
                    io.BytesIO(),
                ),
                io.BytesIO(b"{}"),
            ]
            self.client.request("publish-set", b"{}")
            sleep.assert_called_once_with(10)

    def test_manual_component(self):
        with (
            patch.dict("os.environ", {"GITHUB_REPOSITORY": "Owner/Suite"}),
            patch(
                "sys.argv",
                [
                    "release",
                    "withdraw",
                    "--package",
                    "owner/suite.z",
                    "--version",
                    "1",
                    "--reason",
                    "broken",
                ],
            ),
            patch.object(Client, "request", return_value={}) as request,
            patch("builtins.print"),
        ):
            main()
            request.assert_called_once_with(
                "withdraw/owner/suite.z/1", encode({"reason": "broken"})
            )
