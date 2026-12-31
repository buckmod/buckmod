"""Run the Rust client against the Buck2 launcher and a loopback registry."""

import fcntl
import json
import os
import pty
import subprocess
import sys
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(CLI.parent), str(CLI.parent / "tests")]

from test_http import BUCK, Workspace
from test_sources import LOCK, local, module, record

from registry import digest, encode
from registry.archive import pack


class CliTest(Workspace):
    def setUp(self):
        super().setUp()
        self.manifest = self.root / "MODULE.bzl"
        self.lock = self.root / LOCK
        self.manifest.write_text(module("app"))
        (self.root / "BUCK").touch()
        (self.root / ".buckconfig").write_text(self.config({}))
        self.env = {
            **os.environ,
            "BUCKMOD_CACHE": str(self.site.parent / "cache"),
            "BUCKMOD_REGISTRY": f"http://127.0.0.1:{self.http.server_port}",
            "BUCK2": str(BUCK),
            "NO_PROXY": "127.0.0.1",
            "no_proxy": "127.0.0.1",
        }
        self.client = os.environ.get("BUCKMOD_CLI", CLI / "target/debug/buckmod")

    def cli(self, *args, error=None):
        p = subprocess.run(
            [self.client, *args],
            check=False,
            cwd=self.root,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if error:
            self.assertNotEqual(p.returncode, 0)
            self.assertIn(error, p.stderr)
        else:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def index(self, entries):
        records = {
            key: {
                "url": "https://example.org/lib.tar",
                "sha256": digest(key.encode()),
                **data,
            }
            for key, data in entries.items()
        }
        return self.snapshot({"index.json": (encode(records), False)})

    def snapshot(self, files):
        archive = pack(files)
        sha = digest(archive)
        path = self.site / "snapshots" / f"{sha}.tar.gz"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(archive)
        (self.site / "latest.json").write_bytes(
            encode({"schema": "buckmod.registry/v1", "sha256": sha})
        )
        return path

    def test_invalid_pointer(self):
        tip = self.site / "latest.json"
        valid = {"schema": "buckmod.registry/v1", "sha256": "0" * 64}
        for payload, error in [
            (encode(valid | {"schema": "unknown"}), "invalid registry pointer"),
            (encode(valid | {"extra": {}}), "unknown field"),
            (encode({"sha256": "0" * 64}), "missing field"),
            (encode(valid | {"sha256": "../invalid"}), "invalid snapshot digest"),
            (b'{"sha256":"a","sha256":"b"}', "duplicate field"),
        ]:
            with self.subTest(payload=payload):
                tip.write_bytes(payload)
                self.cli("sync", error=error)
        self.assertEqual(set(self.requests), {"/latest.json"})
        self.assertFalse(self.lock.exists())

    def test_invalid_archive(self):
        for files, error in [
            ({"other": (b"{}", False)}, "expected a regular index.json"),
            ({"index.json": (b"[]", False)}, "expected a registry object"),
            (
                {"index.json": (b'{"a@1":{}, "a@1":{}}', False)},
                "duplicate registry key",
            ),
            (
                {"index.json": (b"{}", False), "other": (b"", False)},
                "unexpected registry archive member",
            ),
        ]:
            with self.subTest(files=files):
                self.snapshot(files)
                self.cli("sync", error=error)
        self.assertFalse(self.lock.exists())
        self.cli("sync", "--offline", error="no cached registry pointer")

    def test_one_catalog_input_and_reachable_lock(self):
        self.index(
            {
                "org/api@1": {"deps": {"leaf": "org/leaf@1"}, "description": "API"},
                "org/leaf@1": {},
                "org/unused@1": {"homepage": "https://example.org"},
            }
        )
        launcher = self.root / "buck2"
        launcher.write_text(
            "#!/bin/sh\n"
            'if [ "$3" = "--records" ]; then cat "$4" >> received; echo >> received; fi\n'
            'exec "$BUCK2" "$@"\n'
        )
        launcher.chmod(0o755)
        self.cli("add", "org/api", "--yes")
        batches = [
            json.loads(line)
            for line in (self.root / "received").read_text().splitlines()
            if line
        ]
        self.assertEqual(len(batches), 1)
        records = batches[0]
        self.assertEqual(set(records), {"org/api@1", "org/leaf@1", "org/unused@1"})
        self.assertEqual(set(records["org/api@1"]), {"url", "sha256", "deps"})
        self.assertEqual(set(records["org/unused@1"]), {"url", "sha256"})
        self.assertNotIn("org/unused", self.lock.read_text())

    def test_catalog_metadata_stays_out_of_records(self):
        self.manifest.write_text(module("app", deps={"api": "org/api@1"}))
        releases = {
            "org/api@1": {
                "url": "https://example.org/api.tar.gz",
                "sha256": "a" * 64,
                "strip_prefix": "api-1",
                "deps": {"wire": "org/codec@2"},
                "platform": ["prelude"],
            },
            "org/codec@2": {
                "git": "https://example.org/codec.git",
                "commit": "b" * 40,
            },
        }
        self.snapshot({"index.json": (encode(releases), False)})
        first = self.cli("sync")
        expected = self.lock.read_bytes()
        enriched = {
            key: dict(row, homepage="https://example.org", stats={"downloads": 42})
            for key, row in releases.items()
        }
        self.snapshot({"index.json": (encode(enriched), False)})
        self.assertNotEqual(self.cli("sync"), first)
        self.assertEqual(self.lock.read_bytes(), expected)
        self.lock.unlink()
        self.cli("sync", "--offline")
        self.assertEqual(self.lock.read_bytes(), expected)
        self.assertIn("org/codec@2", self.run_mod("graph"))

        # Direct imports have a closed schema even when a catalog adds fields.
        (self.root / "records.json").write_bytes(encode(enriched))
        self.lock.unlink()
        self.run_mod(
            "resolve", "--records", "records.json", error="Unknown module field"
        )

    def test_release_origin_does_not_change_lock(self):
        self.manifest.write_text(
            module(
                "app",
                deps={"api": "org/api@1"},
                dev_deps={"tool": "org/tool@1"},
                overrides={"org/leaf": "2"},
            )
        )
        releases = {
            key: {"url": "https://example.org/lib.tar", "sha256": digest(key.encode())}
            for key in ["org/api@1", "org/leaf@1", "org/leaf@2", "org/tool@1"]
        }
        releases["org/api@1"]["deps"] = {"leaf": "org/leaf@1"}
        index = releases | {"org/unused@1": releases["org/tool@1"]}
        self.snapshot({"index.json": (encode(index), False)})
        self.cli("sync")
        expected = self.lock.read_bytes()
        graph = self.run_mod("graph")
        self.assertIn("org/leaf@2", graph)
        self.assertNotIn("org/unused", expected.decode())
        self.kill()
        self.lock.unlink()
        self.requests.clear()

        records = self.root / "records.json"
        records.write_text(json.dumps(dict(reversed(releases.items()))))
        self.run_mod("resolve", "--records", records.name)
        self.assertEqual(self.lock.read_bytes(), expected)
        records.unlink()
        self.run_mod("resolve")
        self.run_mod("check")
        self.assertEqual(self.lock.read_bytes(), expected)
        self.assertEqual(self.run_mod("graph"), graph)
        self.assertEqual(self.requests, [])

    def test_sync_keeps_concurrent_lock(self):
        self.index({})
        launcher = self.root / "buck2"
        launcher.write_text(
            '#!/bin/sh\ncase "$2" in\nresolve) echo candidate > .buckconfig.d/modules.lock;;\ncheck) echo concurrent > .buckconfig.d/modules.lock; exit 1;;\nesac\n'
        )
        launcher.chmod(0o755)
        for previous in [None, "old"]:
            if previous:
                self.lock.write_text(previous)
            self.cli("sync", error="mod check failed")
            self.assertEqual(self.lock.read_text(), "concurrent\n")

    def test_sync_snapshot(self):
        digest = self.index({}).name.split(".")[0]
        self.cli("sync")
        self.assertEqual(
            self.cli("sync", "--offline", "--snapshot", digest).strip(), digest
        )
        self.cli(
            "sync", "--offline", "--snapshot", "0" * 64, error="missing or corrupt"
        )

    def test_source_identity(self):
        (self.root / "lib").mkdir()
        local(self.root / "lib", "lib", version="1")
        self.cli("add", "org/lib", "--as", "wire", "--path", "lib", "-y")
        self.assertIn(
            '"wire": local("lib", package = "org/lib")', self.manifest.read_text()
        )
        self.assertIn("wire=org.lib", self.lock.read_text())
        [row] = json.loads(self.cli("outdated", "--json"))
        self.assertEqual((row["alias"], row["package"]), ("wire", "org/lib"))
        self.cli("remove", "org/lib", "-y")
        self.assertNotIn("org/lib", self.lock.read_text())

    def test_registry_and_cache(self):
        self.index({"acme/lib@1": {}, "acme/lib@2": {}, "acme/tool@1": {}})
        self.cli("add", "acme/lib@1", "--as", "wire", "-y")
        self.cli("add", "acme/tool", "--dev", "-y")
        text = self.lock.read_text()
        self.assertNotIn("acme/tool", text.splitlines()[1])
        self.assertIn("acme/tool@1", text.splitlines()[2])
        self.assertEqual(
            sum(path.startswith("/snapshots/") for path in self.requests), 1
        )
        count = len(self.requests)
        rows = json.loads(self.cli("outdated", "--offline", "--json"))
        self.assertEqual(
            [r["alias"] for r in rows if r["status"] == "outdated"], ["wire"]
        )
        self.cli("update", "--offline", "--yes")
        self.assertEqual(len(self.requests), count)
        self.assertIn("acme/lib@2", self.manifest.read_text())
        self.cli("update", "wire@1", "-y")
        self.cli("remove", "acme/lib", "tool", "-y")
        self.assertNotIn("acme/lib", self.lock.read_text())
        self.run_mod("check")

    def test_packaging_revisions(self):
        self.index(
            {
                f"org/fmt@{v}": {}
                for v in (
                    "12.1.1.1",
                    "12.1.1.10",
                    "12.1.1.2",
                    "13.0.0.1",
                    "14.0.0-rc.1",
                )
            }
        )
        self.cli("add", "org/fmt", "--as", "format", "-y")
        self.assertIn('"format": "org/fmt@13.0.0.1"', self.manifest.read_text())
        self.cli("update", "format@12.1.1.1", "-y")
        before = self.manifest.read_bytes(), self.lock.read_bytes()
        [row] = json.loads(self.cli("outdated", "--json"))
        self.assertEqual(row["current"], "12.1.1.1")
        self.assertEqual(row["revision"], "12.1.1.10")
        self.assertEqual(row["upstream"], "13.0.0.1")
        self.assertEqual(row["latest"], row["upstream"])
        self.assertEqual(row["status"], "outdated")
        table = self.cli("outdated")
        self.assertIn("REVISION", table)
        self.assertIn("UPSTREAM", table)
        self.assertIn("12.1.1.10", table)
        self.assertIn("13.0.0.1", table)
        patch = self.cli("update", "format", "--dry-run")
        self.assertIn("org/fmt@12.1.1.10", patch)
        self.assertNotIn("13.0.0.1", patch)
        self.assertEqual(before, (self.manifest.read_bytes(), self.lock.read_bytes()))
        self.cli("update", "org/fmt", "--offline", "-y")
        self.assertIn("org/fmt@12.1.1.10", self.lock.read_text())
        self.assertEqual(self.cli("update", "--dry-run"), "")
        [row] = json.loads(self.cli("outdated", "--json"))
        self.assertEqual(row["status"], "upstream")
        self.assertEqual(row["revision"], row["current"])
        self.cli("update", "format", "--upstream", "--offline", "-y")
        self.assertIn("org/fmt@13.0.0.1", self.lock.read_text())
        [row] = json.loads(self.cli("outdated", "--json"))
        self.assertEqual(row["status"], "current")
        self.assertIsNone(row["upstream"])
        self.run_mod("check")

    def test_bulk_calendar_and_native_versions(self):
        self.index(
            {
                "org/re2@2025.11.5.1": {},
                "org/re2@2025.11.5.3": {},
                "org/re2@2026.1.1.1": {},
                "org/lib@1.2.3": {},
                "org/lib@2.0.0": {},
            }
        )
        self.cli("add", "org/re2@2025.11.5.1", "--dev", "-y")
        self.cli("add", "org/lib@1.2.3", "-y")
        self.cli("update", "-y")
        self.assertIn("org/re2@2025.11.5.3", self.manifest.read_text())
        self.assertIn("org/lib@2.0.0", self.manifest.read_text())
        self.cli("update", "--upstream", "-y")
        self.assertIn("org/re2@2026.1.1.1", self.manifest.read_text())
        self.cli("update", "re2@2025.11.5.1", "-y")
        self.assertIn("org/re2@2025.11.5.1", self.lock.read_text())
        self.cli("update", "re2@2025.11.5", "-y", error="unavailable release")
        self.run_mod("check")

    def test_no_matching_revision(self):
        self.index({"org/lib@1.2.4.1": {}})
        self.manifest.write_text(module("app", deps={"lib": "org/lib@1.2.3.1"}))
        [row] = json.loads(self.cli("outdated", "--json"))
        self.assertIsNone(row["revision"])
        self.assertEqual(row["status"], "unlisted")
        self.assertEqual(row["upstream"], "1.2.4.1")
        self.assertEqual(self.cli("update", "lib", "--dry-run"), "")
        self.assertIn("1.2.4.1", self.cli("update", "lib", "--upstream", "--dry-run"))
        for option in ("--rev", "--sha256"):
            self.cli(
                "update",
                "lib",
                "--upstream",
                option,
                "a" * 64,
                error="cannot be used with",
            )

    def test_explicit_versions(self):
        self.index({f"org/lib@{v}": {} for v in ("1", "2", "3.0.0-rc.1")})
        self.cli("add", "org/lib@1", "-y")
        self.assertIn('"lib": "org/lib@1"', self.manifest.read_text())
        self.cli("update", "org/lib", "-y")
        self.assertIn('"lib": "org/lib@2"', self.manifest.read_text())
        self.cli("update", "lib@3.0.0-rc.1", "-y")
        self.assertIn('"lib": "org/lib@3.0.0-rc.1"', self.manifest.read_text())
        self.assertEqual(self.cli("update", "--dry-run"), "")
        self.cli("--owner", "org", "outdated", error="unexpected argument")

    def test_diamond(self):
        idx = {
            f"org/{k}@{v}": ({"deps": {"base": "org/base@" + v}} if k != "base" else {})
            for k in ("left", "right", "base")
            for v in ("1", "2")
        }
        self.index(idx)
        for key in ("left", "right"):
            self.cli("add", f"org/{key}@1", "-y")
        before = (self.manifest.read_bytes(), self.lock.read_bytes())
        self.cli("update", "left", "-y", error="Version conflict")
        self.assertEqual(before, (self.manifest.read_bytes(), self.lock.read_bytes()))
        self.cli("update", "left", "right", "-y")
        self.assertIn("org/base@2", self.run_mod("graph"))
        self.cli("add", "org/base", "-y")
        self.cli("remove", "base", "-y")
        self.assertIn("org/base@2", self.run_mod("graph"))
        self.assertNotIn("base", self.manifest.read_text())

    def test_unify_revisions_and_replay(self):
        self.index(
            {
                "org/left@1": {"deps": {"old": "org/codec@1.2.3.2"}},
                "org/right@1": {"deps": {"api": "org/codec@1.2.3.10"}},
                "org/codec@1.2.3.2": {"deps": {"old": "org/obsolete@1"}},
                "org/codec@1.2.3.10": {"deps": {"new": "org/leaf@1"}},
                "org/codec@1.2.3.11": {},
                "org/obsolete@1": {"deps": {"old": "org/leaf@2"}},
                "org/leaf@1": {},
                "org/leaf@2": {},
                "other/codec@2": {},
                "org/unrelated@1": {"deps": {"api": "org/codec@1.2.3.11"}},
            }
        )
        original = module(
            "app",
            deps={"left": "org/left@1", "right": "org/right@1", "alt": "other/codec@2"},
        )
        self.manifest.write_text(original)
        self.cli("sync", error="Version conflict")
        self.requests.clear()
        patch = self.cli("unify", "--offline", "--dry-run")
        self.assertIn('overrides = {"org/codec": "1.2.3.10"}', patch)
        self.assertEqual(self.manifest.read_text(), original)
        self.assertFalse(self.lock.exists())
        self.cli("unify", "--offline", "-y")
        self.assertEqual(self.cli("unify", "--offline", "--dry-run"), "")
        self.assertEqual(self.cli("update", "--offline", "--dry-run"), "")
        graph = self.run_mod("graph")
        self.assertIn("org/codec@1.2.3.10", graph)
        self.assertIn("other/codec@2", graph)
        self.assertIn("org/leaf@1", graph)
        self.assertNotIn("org/obsolete", graph)
        self.assertNotIn("1.2.3.11", graph)
        self.assertIn("1.2.3.2", self.run_mod("explain", "org/codec"))
        locked = self.lock.read_bytes()
        self.assertIn(b"org/codec@1.2.3.2", locked.splitlines()[1])
        self.run_mod("resolve")
        self.run_mod("check")
        self.assertEqual(self.lock.read_bytes(), locked)
        self.assertEqual(self.requests, [])

    def test_add_unifies_dev_and_public_requests_together(self):
        self.index(
            {
                "org/log@1.2.3.1": {},
                "org/log@1.2.3.2": {},
                "org/log@1.2.3.9": {},
                "org/tools@1": {"deps": {"tracing": "org/log@1.2.3.2"}},
            }
        )
        self.cli("add", "org/log@1.2.3.1", "--as", "logger", "-y")
        public = self.lock.read_bytes().splitlines()[1]
        args = ["add", "org/tools", "--dev"]
        self.requests.clear()
        patch = self.cli(*args, "--dry-run")
        self.assertEqual(self.requests, ["/latest.json"])
        self.assertIn('dev_deps = {"tools": "org/tools@1"}', patch)
        self.assertIn('overrides = {"org/log": "1.2.3.2"}', patch)
        self.assertNotIn("tools", self.manifest.read_text())
        self.cli(*args, "-y")
        self.assertIn('"logger": "org/log@1.2.3.1"', self.manifest.read_text())
        self.assertEqual(self.lock.read_bytes().splitlines()[1], public)
        self.assertIn("org/log@1.2.3.2", self.run_mod("graph"))
        self.cli("remove", "tools", "-y")
        self.assertIn('"org/log": "1.2.3.2"', self.manifest.read_text())

    def test_upstream_conflicts_require_opt_in(self):
        self.index(
            {
                "org/left@1": {"deps": {"api": "org/codec@1.2.3.4"}},
                "org/right@1": {"deps": {"api": "org/codec@1.2.3.4"}},
                "org/right@2": {"deps": {"api": "org/codec@2.0.0.1"}},
                "org/codec@1.2.3.4": {},
                "org/codec@2.0.0.1": {},
                "org/codec@3.0.0.1": {},
            }
        )
        self.cli("add", "org/left", "-y")
        self.cli("add", "org/right", "--dry-run", error="--upstream")
        wanted = 'overrides = {"org/codec": "2.0.0.1"}'
        self.assertIn(wanted, self.cli("add", "org/right", "--upstream", "--dry-run"))
        self.cli("add", "org/right@1", "-y")
        before = self.manifest.read_bytes(), self.lock.read_bytes()
        self.cli("update", "right", "-y", error="--upstream")
        self.assertEqual(before, (self.manifest.read_bytes(), self.lock.read_bytes()))
        updated = before[0].decode().replace("org/right@1", "org/right@2")
        self.manifest.write_text(updated)
        self.cli("unify", "-y", error="--upstream")
        self.assertIn(wanted, self.cli("unify", "--upstream", "--dry-run"))
        self.assertIn(wanted, self.cli("update", "--upstream", "--dry-run"))
        self.manifest.write_bytes(before[0])
        self.cli("update", "right", "--upstream", "-y")
        self.assertIn(wanted, self.manifest.read_text())
        self.assertIn("org/right@2", self.manifest.read_text())
        self.assertIn("org/codec@2.0.0.1", self.run_mod("graph"))

    def test_update_keeps_root_policy_and_follows_its_dependencies(self):
        self.index(
            {
                "org/lib@1": {"deps": {"api": "org/api@2"}},
                "org/lib@2": {"deps": {"api": "org/api@2", "log": "org/log@1.0.0.2"}},
                "org/api@1": {"deps": {"log": "org/log@1.0.0.1"}},
                "org/api@2": {},
                "org/log@1.0.0.1": {},
                "org/log@1.0.0.2": {},
            }
        )
        self.manifest.write_text(
            'module(\n    "app",\n    deps = {"lib": "org/lib@1"},\n'
            '    overrides = {\n        "org/api": "1"  # keep\n    },\n)\n'
        )
        self.cli("sync")
        self.cli("update", "-y")
        self.assertIn(
            '        "org/api": "1",  # keep\n        "org/log": "1.0.0.2",\n',
            self.manifest.read_text(),
        )
        self.assertIn("org/api@1", self.run_mod("graph"))
        self.assertIn("org/log@1.0.0.2", self.run_mod("graph"))
        self.assertEqual(self.cli("unify", "--upstream", "--dry-run"), "")

    def test_unify_rejects_non_numeric_requests_and_opaque_policy(self):
        self.index({"org/api@nightly": {}, "org/api@1.2.3.1": {}})
        src = 'module("app", deps={"a": "org/api@nightly", "b": "org/api@1.2.3.1"})\n'
        self.manifest.write_text(src)
        self.cli("unify", "--upstream", "-y", error="non-numeric")
        self.assertEqual(self.manifest.read_text(), src)
        self.assertFalse(self.lock.exists())
        policy = 'policy = {"org/api": "nightly"}\n'
        self.manifest.write_text(policy + src.replace(")", ", overrides=policy)"))
        self.cli("unify", "--dry-run", error="literal")
        self.cli("sync")
        self.assertIn("org/api@nightly", self.run_mod("graph"))

    def test_unify_respects_sources_and_checkout(self):
        self.index(
            {
                "org/a@1": {"deps": {"api": "org/api@1.0.0.1"}},
                "org/b@1": {"deps": {"api": "org/api@1.0.0.2"}},
                "org/api@1.0.0.1": {},
                "org/api@1.0.0.2": {},
            }
        )
        (self.root / "vendor").mkdir()
        local(self.root / "vendor", "api", version="1.0.0.1")
        src = (
            'module("app", deps={"a": "org/a@1", "b": "org/b@1"}, '
            'overrides={"org/api": local("vendor")})\n'
        )
        self.manifest.write_text(src)
        self.cli("sync")
        self.assertEqual(self.cli("unify", "--dry-run"), "")
        self.manifest.write_text(src.replace("local(", "checkout("))
        self.cli("unify", "--upstream", "-y", error="checkout")
        self.assertIn('checkout("vendor")', self.manifest.read_text())
        self.manifest.write_text(
            'module("app", deps={"a": "org/a@1", "b": "org/b@1", '
            '"lib": local("vendor", package="org/api")})\n'
        )
        self.assertEqual(self.cli("unify", "--dry-run"), "")

    def test_unify_cycles_and_failed_resolution(self):
        self.index(
            {
                "org/api@1.0.0.1": {"deps": {"api": "org/api@1.0.0.2"}},
                "org/api@1.0.0.2": {},
            }
        )
        self.manifest.write_text(module("app", deps={"api": "org/api@1.0.0.1"}))
        self.cli("unify", "--dry-run", error="cycles")
        self.assertFalse(self.lock.exists())

        # The proposed revision unifies, but the new release creates a cycle.
        self.index(
            {
                "org/left@1": {"deps": {"api": "org/api@1.0.0.1"}},
                "org/right@1": {"deps": {"api": "org/api@1.0.0.2"}},
                "org/api@1.0.0.1": {},
                "org/api@1.0.0.2": {"deps": {"left": "org/left@1"}},
            }
        )
        self.manifest.write_text(module("app", deps={"left": "org/left@1"}))
        self.cli("sync")
        before = self.manifest.read_bytes(), self.lock.read_bytes()
        self.assertIn("overrides", self.cli("add", "org/right", "--dry-run"))
        self.cli("add", "org/right", "-y", error="mod resolve failed")
        self.assertEqual(before, (self.manifest.read_bytes(), self.lock.read_bytes()))
        self.run_mod("check")

    def test_sources(self):
        lib = self.root / "vendor/lib"
        lib.mkdir(parents=True)
        local(lib, "lib")
        self.cli("add", "lib", "--path", "vendor/lib", "-y")
        self.assertEqual(self.cli("unify", "--dry-run"), "")
        self.cli("remove", "lib", "-y")
        archive = self.archive("lib", {LOCK: record("lib")})
        self.cli(
            "add",
            "lib",
            "--archive",
            archive["url"],
            "--strip-prefix",
            archive["strip_prefix"],
            "--sha256",
            archive["sha256"],
            "-y",
        )
        updated = self.archive("lib", {LOCK: record("lib", version="2")})
        self.cli("update", "lib", "--sha256", updated["sha256"], "-y")
        self.assertIn(updated["sha256"], self.lock.read_text())
        self.cli("remove", "lib", "-y")

        def git(*args):
            return subprocess.check_output(
                [
                    "git",
                    "-c",
                    "user.name=Cli",
                    "-c",
                    "user.email=cli@example.org",
                    *args,
                ],
                cwd=lib,
                text=True,
            ).strip()

        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "Initial")
        self.cli(
            "add", "lib", "--git", lib.as_uri(), "--rev", git("rev-parse", "HEAD"), "-y"
        )
        git("commit", "--allow-empty", "-qm", "Next")
        new = git("rev-parse", "HEAD")
        self.cli("update", "lib", "--rev", new, "-y")
        self.assertIn(new, self.lock.read_text())
        self.assertIn("pinned", self.cli("outdated"))
        self.assertNotIn("/latest.json", self.requests)

    def test_preview_and_confirmation(self):
        lib = self.root / "lib"
        lib.mkdir()
        local(lib, "lib")
        args = ["add", "lib", "--path", "lib"]
        before = self.manifest.read_bytes()
        self.assertIn("+++ b/MODULE.bzl", self.cli(*args, "--dry-run"))
        self.cli("--dry-run", *args, "--yes", error="--yes")
        self.cli(*args, error="--dry-run")
        self.assertFalse(self.lock.exists())
        self.assertEqual(before, self.manifest.read_bytes())
        for answer in (b"n\n", b"y\n"):
            master, slave = pty.openpty()
            try:
                with subprocess.Popen(
                    [self.client, *args],
                    env=self.env,
                    cwd=self.root,
                    stdin=slave,
                    stdout=slave,
                    stderr=subprocess.PIPE,
                ) as proc:
                    os.write(master, answer)
                    _, err = proc.communicate(timeout=60)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertIn(b"[y/N]", err)
                    self.assertIn(b"+++ b/MODULE.bzl", os.read(master, 4096))
            finally:
                os.close(slave)
                os.close(master)
            self.assertEqual(self.lock.exists(), answer == b"y\n")
        self.run_mod("check")

    def test_computed_pins_and_policy(self):
        original = (
            'module("app",\n'
            '    deps = {"log": versions["log"], "fmt": "org/fmt@1"},\n'
            '    overrides = {"fmt": "1"},\n'
            ")\n"
        )
        self.manifest.write_text(original)
        self.index({"org/fmt@2": {}})
        rows = json.loads(self.cli("outdated", "--json"))
        self.assertEqual(
            {r["alias"]: r["status"] for r in rows},
            {"log": "manual", "fmt": "outdated"},
        )
        patch = self.cli("update", "--dry-run")
        added = [s for s in patch.splitlines() if s.startswith("+ ")]
        self.assertEqual(
            added, ['+    deps = {"log": versions["log"], "fmt": "org/fmt@2"},']
        )
        self.cli("remove", "log", "-y", error="computed")
        self.cli("unify", "--dry-run", error="literal")
        self.cli("update", "cxx", "-y", error="unknown direct dependency")
        self.assertEqual(self.manifest.read_text(), original)
        self.assertFalse(self.lock.exists())

    def test_concurrent_editor(self):
        config = self.root / ".buckconfig.d"
        config.mkdir(exist_ok=True)
        fd = os.open(config, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.cli(
                "add", "lib", "--path", "lib", "-y", error="another workspace edit"
            )
            self.assertFalse(self.lock.exists())
            self.assertEqual(self.manifest.read_text(), module("app"))
        finally:
            os.close(fd)

    def test_restore_after_failed_check(self):
        self.run_mod("resolve")
        previous = self.lock.read_bytes()
        text = self.manifest.read_bytes()
        stub = self.root / "buck2"
        stub.write_text(
            '#!/bin/sh\ncase "$2" in\nresolve) echo changed > .buckconfig.d/modules.lock;;\ncheck) exit 1;;\nesac\n'
        )
        stub.chmod(0o755)
        self.cli("add", "lib", "--path", "lib", "--yes", error="mod check failed")
        self.assertEqual(previous, self.lock.read_bytes())
        self.assertEqual(text, self.manifest.read_bytes())

    def test_sync_interrupted_before_check(self):
        self.index({})
        stub = self.root / "buck2"
        stub.write_text(
            "#!/bin/sh\n"
            'test "$2" = resolve || exit 1\n'
            "echo candidate > .buckconfig.d/modules.lock\n"
            'kill -TERM "$PPID"\n'
        )
        stub.chmod(0o755)
        self.cli("sync", error="interrupted")
        self.assertFalse(self.lock.exists())
        self.lock.write_text("original")
        self.cli("sync", error="interrupted")
        self.assertEqual(self.lock.read_text(), "original")

    def test_bad_archive(self):
        path = self.index({"org/test@1": {}})
        path.write_bytes(b"corrupt")
        self.cli("add", "org/test", "-y", error="digest mismatch")
        self.assertFalse(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
