"""Exercise native cell discovery against isolated HTTP, Git and local sources."""

import json
import subprocess

from test_http import Workspace


def module(name, **fields):
    args = "".join(f", {k}={v!r}" for k, v in fields.items())
    return f'module("{name}"{args})\n'


LOCK = ".buckconfig.d/modules.lock"


def record(name, *, sources=(), **fields):
    return (
        "# generated\n# buckmod.package "
        + json.dumps(
            {
                "schema": "buckmod.package/v1",
                "name": name,
                "public": fields,
                "sources": sources,
                "registry": {},
            }
        )
        + "\n"
    )


def local(root, name, **fields):
    file = root / LOCK
    file.parent.mkdir(exist_ok=True)
    file.write_text(record(name, **fields))
    return file


class Sources(Workspace):
    def project(self, registry=None):
        self.lock = self.root / ".buckconfig.d/modules.lock"
        self.manifest = self.root / "MODULE.bzl"
        (self.root / "BUCK").touch()
        config = self.config(registry or {})
        (self.root / ".buckconfig").write_text(config)

    def declare(self, deps, overrides, **fields):
        args = "".join(f", {k}={v!r}" for k, v in fields.items())
        pins = ", ".join(f"{name!r}: {expr}" for name, expr in overrides.items())
        self.manifest.write_text(
            f'module("app", deps={deps!r}, overrides={{{pins}}}{args})\n'
        )

    def test_qualified_source_replay(self):
        self.project()
        pin = self.archive("fmt", {LOCK: record("fmt", version="1")})
        self.manifest.write_text(
            module("api", deps={"fmt": dict(pin, package="org/fmt")})
        )
        self.run_mod("resolve")
        api = self.archive("api", {LOCK: self.lock.read_text()})
        self.manifest.write_text(module("consumer", deps={"api": api}))
        self.run_mod("resolve")
        self.run_mod("check")
        self.assertIn("api = fmt=_bmr_org__fmt", self.lock.read_text())

    def test_producer_exports_declared_releases(self):
        releases = {
            "org/leaf@1": {"url": "https://example.org/leaf.tar", "sha256": "a" * 64},
            "org/leaf@2": {"url": "https://example.org/leaf.tar", "sha256": "b" * 64},
        }
        self.project(releases)
        self.manifest.write_text(
            module("api", deps={"leaf": "org/leaf@1"}, overrides={"org/leaf": "2"})
        )
        producer = self.resolve()
        self.assertIn("org/leaf@2", self.run_mod("graph"))
        api = self.archive("api", {LOCK: producer})
        self.lock.unlink()
        self.manifest.write_text(module("app", deps={"api": api}))

        self.run_mod("resolve")
        inherited = self.lock.read_bytes()
        self.assertIn("org/leaf@1", self.run_mod("graph"))
        self.assertNotIn(b"org/leaf@2", inherited)
        self.lock.unlink()
        self.assertEqual(self.resolve().encode(), inherited)

    def test_local_cell_replacement(self):
        self.project()
        for path in ["one", "two"]:
            (self.root / path).mkdir()
        for name, path in [
            ("lib", "one"),
            ("other", "one"),
            ("lib", "one"),
            ("lib", "two"),
            ("new", "two"),
        ]:
            local(self.root / path, name)
            self.manifest.write_text(module("app", deps={name: {"path": path}}))
            self.run_mod("resolve")
            self.run_mod("check")
            updated = self.lock.read_bytes()
            self.lock.unlink()
            self.run_mod("resolve")
            self.assertEqual(updated, self.lock.read_bytes())
        self.manifest.write_text(module("app", deps={"invalid": {"path": "two"}}))
        self.run_mod("resolve", error="Expected lock")
        self.assertEqual(updated, self.lock.read_bytes())
        self.manifest.write_text(module("app"))
        self.run_mod("resolve")
        self.assertNotIn("new = two", self.lock.read_text())

    def test_no_ambient_records(self):
        self.project({"x@1": {}})
        self.manifest.write_text(
            module("app", deps={"x": "1"}, overrides={"x": {"checkout": "src"}})
        )
        self.run_mod("resolve", error="requires x@1")
        self.assertFalse(self.lock.exists())
        self.run_mod("resolve", "--records", "records.json")
        (self.root / "records.json").unlink()
        self.run_mod("check")
        self.run_mod("resolve")

    def test_local(self):
        self.project()
        lib = self.root / "libs/local"
        lib.mkdir(parents=True)
        local(lib, "lib")
        self.declare({"lib": "1"}, {"lib": 'local("libs/local")'})
        (lib / ".buckconfig").write_text(
            "[bxl_aliases]\nprivate = private_cli//never.bxl:bad\n"
        )
        self.assertEqual(self.requests, [])
        self.assertIn("resolve", self.buck("mod", "--help"))
        self.run_mod("resolve")
        self.assertEqual(self.requests, [])
        self.assertNotIn("private_cli", self.lock.read_text())
        self.buck("bxl", "private", error="Unknown BXL alias")
        before = self.lock.stat().st_ino
        self.run_mod("resolve")
        self.assertEqual(self.lock.stat().st_ino, before)
        self.assertFalse((self.root / ".buck2-commands").exists())
        details = self.run_mod("explain", "lib")
        self.assertIn("lib@local", details)
        self.assertIn("lib = libs/local", self.lock.read_text())
        self.run_mod("check")
        override = self.root / ".buckconfig.local"
        override.write_text("[cells]\nlib = other\n")
        self.run_mod("check", error="[cells] lib")
        override.unlink()
        self.run_mod(
            "check", "-c", "cell_mappings.lib=prelude", error="[cell_mappings] lib"
        )

    def git(self, name, files):
        repo = self.root.parent / name
        repo.mkdir(exist_ok=True)

        def git(*args):
            return subprocess.check_output(
                [
                    "git",
                    "-C",
                    repo,
                    "-c",
                    "user.name=Buckmod",
                    "-c",
                    "user.email=test@example.org",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ],
                text=True,
            ).strip()

        git("init", "-q")
        for rel, text in files.items():
            (repo / rel).parent.mkdir(exist_ok=True)
            (repo / rel).write_text(text)
        git("add", ".")
        git("commit", "-qm", "Test module")
        oid = git("rev-parse", "HEAD")
        return f'git(remote="{repo.as_uri()}", commit="{oid}")'

    def http_pin(self, name, files):
        return "archive(**" + repr(self.archive(name, files)) + ")"

    def test_diamond_with_workspace_package(self):
        (self.root / "PACKAGE").write_text("# Inherit the build configuration.\n")
        self.diamond()

    def test_diamond(self):
        self.diamond()

    def diamond(self):
        self.project()
        common = self.root / "local"
        common.mkdir()
        local(common, "common")
        (common / "api.bzl").write_text('value = "shared"\n')
        left = self.git(
            "left",
            {
                LOCK: record("left", deps={"api": "common@1"}),
                "BUCK": 'load("@api//:api.bzl", "value")\nfilegroup(name=value, srcs=[], visibility=["PUBLIC"])',
            },
        )
        right = self.http_pin(
            "right",
            {
                LOCK: record("right", deps={"common": "2"}),
                "BUCK": 'load("@common//:api.bzl", "value")\nfilegroup(name=value, srcs=[], visibility=["PUBLIC"])',
                "hidden/BUCK": 'load("@buckmod//:defs.bzl", "module")',
            },
        )
        (self.root / "BUCK").write_text(
            'filegroup(name="all", srcs={"a": "left//:shared", "b": "right//:shared"})'
        )
        overrides = {
            "left": left,
            "right": right,
            "common": 'local("local")',
        }
        deps = {"left": "1", "right": "1"}
        self.declare(deps, overrides)
        self.run_mod("resolve")
        lock = self.lock.read_text()
        self.assertIn("right = archive", lock)
        self.assertIn("left = git", lock)
        self.assertIn("left = api=common", lock)
        self.assertNotIn("private", lock)
        self.assertNotIn(".buckmod-", lock)
        self.assertEqual(self.requests.count("/right.tar.gz"), 1)
        self.run_mod("check")
        self.buck("build", "//:all")
        self.buck("targets", "right//hidden:", error="unknown cell alias")
        self.assertIn("common@local", self.run_mod("graph"))
        out = self.run_mod("explain", "common")
        self.assertIn("requires common@1", out)
        self.assertIn("requires common@2", out)
        (self.root / "PACKAGE").touch()
        self.run_mod("resolve")
        self.assertEqual(self.lock.read_text(), lock)
        self.assertEqual(self.requests.count("/right.tar.gz"), 1)
        self.run_mod(
            "check",
            "-c",
            "external_cell_left.commit_hash=" + "a" * 40,
            error="[external_cell_left] commit_hash",
        )
        self.declare(
            deps,
            overrides | {"unused": self.http_pin("unused", {LOCK: record("unused")})},
        )
        self.run_mod("resolve", error="Unused root override: unused")

        self.assertEqual(self.lock.read_text(), lock)

    def test_mixed_registry(self):
        self.project(
            {"api@1": dict(self.archive("api", {"BUCK": ""}), deps={"common": "1"})}
        )
        location = self.root / "local"
        location.mkdir()
        helper = local(location, "common", deps={"leaf": "1"})
        pins = {
            "common": 'local("local")',
            "leaf": self.http_pin("leaf", {LOCK: record("leaf")}),
        }
        self.declare({"api": "1"}, pins)
        self.run_mod("resolve", "--records", "records.json")
        old = self.lock.read_text()
        self.assertNotIn("/api.tar.gz", self.requests)
        self.run_mod("check")
        helper.write_text(record("common", deps={"leaf": "2"}))
        self.run_mod("check", error="[buckmod] inputs")
        self.run_mod("resolve")
        new = self.lock.read_text()
        self.assertNotEqual(old, new)
        self.assertIn("[cell_mappings]", new)
        self.assertEqual(
            old.split("[cell_mappings]", 1)[1], new.split("[cell_mappings]", 1)[1]
        )
        self.lock.write_text(new + "# changed\n")
        self.run_mod("check", error="differs from :resolve")
        self.run_mod("resolve")
        self.run_mod("check")
        self.declare({}, {})
        self.run_mod("check", error="[buckmod] inputs")
        self.run_mod("resolve")
        self.assertNotIn("common", self.lock.read_text())
        self.run_mod("check")

    def test_switch_and_rollback(self):
        self.project()
        local = self.root / "dev"
        local.mkdir()
        source = {
            LOCK: record("codec"),
            "BUCK": 'filegroup(name="codec", srcs=[], visibility=["PUBLIC"])',
        }
        for name, text in source.items():
            (local / name).parent.mkdir(exist_ok=True)
            (local / name).write_text(text)
        git = self.git("codec", source)
        http = self.http_pin("codec", source)
        local_pin = 'local("dev")'
        deps = {"codec": "1"}
        for pin in [http, local_pin, git, http]:
            self.declare(deps, {"codec": pin})
            self.run_mod("resolve")
            self.run_mod("check")
            self.buck(
                "build",
                "codec//:codec",
                "--target-platforms=prelude//platforms:default",
            )
        lock = self.lock.read_text()
        for bad, reason in [
            (
                self.http_pin("mismatch", {LOCK: record("other")}),
                "Expected lock",
            ),
            (
                self.http_pin("cyclic", {LOCK: record("codec", deps={"codec": "1"})}),
                "Dependency cycle",
            ),
            (self.http_pin("missing", {"BUCK": ""}), "modules.lock"),
            (
                self.http_pin("dev", {LOCK: record("codec", dev_deps={"runner": "1"})}),
                "Invalid public metadata",
            ),
        ]:
            self.declare(deps, {"codec": bad})
            self.run_mod("resolve", error=reason)
            self.assertEqual(self.lock.read_text(), lock)
        self.declare({}, {})
        self.run_mod("resolve")
        self.run_mod("check")
        self.assertNotIn("codec", self.lock.read_text())

    def test_incomplete_registry_branch(self):
        self.project()
        payload = self.archive(
            "branch", {LOCK: record("branch", deps={"lib": "org/lib@1"})}
        )
        self.manifest.write_text(
            module("app", deps={"branch": payload, "lib": "org/lib@1"})
        )
        (self.root / "records.json").write_text(
            json.dumps({"org/lib@1": self.archive("lib", {"BUCK": ""})})
        )
        self.run_mod(
            "resolve", "--records", "records.json", error="Incomplete public closure"
        )
        self.assertFalse(self.lock.exists())

    def test_closed_diamond(self):
        self.project()
        base = self.archive("base", {LOCK: record("base", version="1")})
        other = self.archive("other", {"BUCK": ""})
        left = {"name": "base", "pin": base, "public": {"version": "1"}}
        right = dict(left, pin=other)

        def branch(name, row, rows):
            return self.archive(
                name,
                {
                    LOCK: record(name, deps={"base": row["pin"]}, sources=rows),
                    "MODULE.bzl": 'fail("consumer must read only the lock")',
                },
            )

        deps = {n: branch(n, left, [left]) for n in ["a", "b"]}
        self.manifest.write_text(module("app", deps=deps))
        self.run_mod("resolve")
        self.run_mod("check")
        good = self.lock.read_bytes()
        self.assertEqual(good.count(b"[external_cell_base]"), 1)
        self.assertNotIn("/base.tar.gz", self.requests)
        for rows, error in [
            ([], "Incomplete public closure"),
            ([dict(left, public={})], "Contradictory public records"),
            ([left, right], "Unreachable lock record"),
        ]:
            bad = branch("b", left, rows)
            self.manifest.write_text(module("app", deps=dict(deps, b=bad)))
            self.run_mod("resolve", error=error)
            self.assertEqual(self.lock.read_bytes(), good)
        deps["b"] = branch("b", right, [right])
        self.manifest.write_text(module("app", deps=deps))
        self.run_mod("resolve", error="Version conflict")
        self.manifest.write_text(module("app", deps=deps, overrides={"base": base}))
        self.run_mod("resolve")
        self.run_mod("check")
        doc = json.loads(
            self.lock.read_text().splitlines()[1].removeprefix("# buckmod.package ")
        )
        self.assertEqual(len(doc["sources"]), 4)
        self.assertNotIn("/other.tar.gz", self.requests)

    def test_direct_local_ignores_registry(self):
        self.project({})
        lib = self.root / "lib"
        lib.mkdir()
        nested = local(lib, "lib")
        nested.write_text(record("lib", version="1"))
        self.manifest.write_text('module("app", deps={"lib": local("lib")})\n')
        self.run_mod("resolve")
        self.run_mod("check")
        old = self.lock.read_bytes()
        self.assertNotIn("override", self.run_mod("explain", "lib"))
        nested.write_text(record("lib", version="2"))
        self.run_mod("check", error="[buckmod] inputs")
        for source in [
            {"path": "private"},
            {"git": "file:///private", "commit": "a" * 40},
        ]:
            nested.write_text(record("lib", deps={"hidden": source}))
            self.run_mod("resolve", error="requests a local source")
        self.assertNotIn("/registry.tar.gz", self.requests)
        self.assertEqual(self.lock.read_bytes(), old)
