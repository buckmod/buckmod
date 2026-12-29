"""Exercise module evaluation and lock installation across real daemon boundaries."""

import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_http import Workspace
from test_sources import LOCK, local, module, record


class Contract(Workspace):
    def setUp(self):
        super().setUp()
        (self.root / ".buckconfig").write_text(self.config({}))
        self.manifest = self.root / "MODULE.bzl"
        self.manifest.write_text(module("app"))
        self.lock = self.root / LOCK

    def test_manifest_scope(self):
        library = self.root / "lib"
        library.mkdir()
        local(library, "lib")
        (library / "values.bzl").write_text('name = "app"\n')
        self.manifest.write_text(
            'name = "ap" + "p"\nmodule(name, deps={"lib":local("lib")})\n'
        )
        self.run_mod("resolve")
        self.run_mod("check")
        original = self.lock.read_bytes()
        for text, diagnostic in [
            ('load("@lib//:values.bzl", "name")\nmodule(name)', "load"),
            ('load("//:values.bzl", "name")\nmodule(name)', "load"),
            ('module(read_root_config("buckmod","modules"))', "read_root_config"),
            ('module(read_config("buckmod","inputs"))', "read_config"),
            ('module("one")\nmodule("two")', "one module("),
            ('module = git\nmodule("one")', "one module("),
            ('def f():\n    return "app"\nmodule(f())', "def"),
            ('name = lambda: "app"\nmodule(name())', "lambda"),
            ('manifest = module("one")', "one module("),
        ]:
            with self.subTest(text=text):
                self.manifest.write_text(text + "\n")
                self.run_mod("resolve", error=diagnostic)
                self.run_mod("check", error=diagnostic)
                self.assertEqual(original, self.lock.read_bytes())
        self.lock.unlink()
        self.manifest.write_text('load("@lib//:values.bzl", "name")\nmodule(name)\n')
        self.run_mod("resolve", error="load")
        self.assertFalse(self.lock.exists())

    def test_first_registry_import_offline(self):
        pin = self.archive("lib", {"BUCK": ""})
        self.http.shutdown()
        self.http.server_close()
        self.manifest.write_text(module("app", deps={"wire": "org/lib@1"}))
        (self.root / ".buckconfig").write_text(self.config({"org/lib@1": pin}))
        self.run_mod("resolve", "--records", "records.json")
        (self.root / "records.json").unlink()
        self.kill()
        self.run_mod("check")
        self.assertIn("app -> org/lib@1", self.run_mod("graph"))
        self.assertIn(pin["sha256"], self.run_mod("explain", "wire"))

    def test_cold_inspection(self):
        self.run_mod("graph", error="Missing .buckconfig.d/modules.lock")
        pin = self.archive("lib", {LOCK: record("lib")})
        self.manifest.write_text(
            module("app", deps={"wire": dict(pin, package="org/lib")})
        )
        self.run_mod("resolve")
        original = self.lock.read_bytes()
        self.assertEqual(self.requests, ["/lib.tar.gz"])
        self.requests.clear()
        (self.site / "lib.tar.gz").unlink()
        self.kill()
        # No prior daemon, source materialization or BXL outputs in this checkout.
        previous = self.root
        self.root = previous.parent / "fresh"
        self.root.mkdir()
        (self.root / ".buckconfig").write_bytes((previous / ".buckconfig").read_bytes())
        lock = self.root / LOCK
        lock.parent.mkdir()
        lock.write_bytes(original)
        for declaration in (None, self.manifest.read_text(), module("app"), "invalid("):
            if declaration is not None:
                (self.root / "MODULE.bzl").write_text(declaration)
            self.assertIn("app -> org/lib@archive.", self.run_mod("graph"))
            explain = self.run_mod("explain", "wire")
            self.assertIn(pin["sha256"], explain)
            self.assertIn("app requires org/lib@", explain)
            self.assertEqual(explain, self.run_mod("explain", "org/lib"))
            self.assertEqual(self.requests, [])
            self.assertEqual(original, lock.read_bytes())
        (self.root / "MODULE.bzl").write_text(module("app"))
        self.run_mod("check", error="stale")
        self.run_mod("resolve")
        self.assertNotIn("lib", self.run_mod("graph"))

    def test_input_changed(self):
        self.run_mod("resolve")
        for filename in ("MODULE.bzl", "records.json", LOCK):
            with self.subTest(filename=filename):
                records = self.root / "records.json"
                records.write_text("{}")
                pin = self.archive(
                    "lib", {LOCK: record("lib", version=str(len(self.requests)))}
                )
                self.manifest.write_text(module("app", deps={"lib": pin}))
                source = self.root / filename
                before = self.lock.read_bytes()
                entered, resume = threading.Event(), threading.Event()
                handler = self.http.RequestHandlerClass.func
                original = handler.do_GET

                def block(request, entered=entered, resume=resume, original=original):
                    entered.set()
                    resume.wait(20)
                    original(request)

                with (
                    patch.object(handler, "do_GET", block),
                    ThreadPoolExecutor(1) as pool,
                ):
                    job = pool.submit(
                        self.run_mod,
                        "resolve",
                        "--records",
                        "records.json",
                        error="changed during resolution",
                    )
                    try:
                        self.assertTrue(entered.wait(15))
                        source.write_bytes(source.read_bytes() + b"\n")
                    finally:
                        resume.set()
                    job.result(timeout=30)
                self.assertEqual(
                    self.lock.read_bytes(),
                    before + (b"\n" if filename == LOCK else b""),
                )

    def test_permissions_and_recovery(self):
        self.run_mod("resolve")
        self.lock.chmod(0o640)
        self.manifest.write_text(module("changed"))
        self.run_mod("resolve")
        self.assertEqual(self.lock.stat().st_mode & 0o777, 0o640)
        data = b"[broken\n"
        backup = self.root / "modules.lock.bak"
        self.lock.write_bytes(data)
        self.kill()
        self.run_mod("recover")
        self.assertFalse(self.lock.exists())
        self.assertEqual(backup.read_bytes(), data)
        self.run_mod("resolve")
        self.run_mod("check")
        current = self.lock.read_bytes()
        self.run_mod("recover", error="Cannot back up")
        self.assertEqual(current, self.lock.read_bytes())
        self.assertEqual(backup.read_bytes(), data)
