"""Exercise native cell discovery against isolated HTTP, Git and local sources."""

import subprocess

from test_http import NATIVE, Workspace


def module(name, **fields):
    args = "".join(f", {k}={v!r}" for k, v in fields.items())
    return f'load("@buckmod//:defs.bzl", "module")\nmanifest = module("{name}"{args})\n'


class Sources(Workspace):
    def project(self, registry=None):
        self.lock = self.root / ".buckconfig.d/modules.lock"
        self.manifest = self.root / "MODULE.bzl"
        (self.root / "BUCK").touch()
        config = self.config(self.resolver(), registry or {})
        if registry is None:
            config = config.partition("[external_cell_registry]")[0]
            config = (
                config.replace("registry = registry\n", "")
                .replace("registry = archive\n", "")
                .replace("root,registry", "root")
            )
        (self.root / ".buckconfig").write_text(config)

    def declare(self, deps, overrides, **fields):
        args = "".join(f", {k}={v!r}" for k, v in fields.items())
        pins = ", ".join(f"{name!r}: {expr}" for name, expr in overrides.items())
        self.manifest.write_text(
            'load("@buckmod//:defs.bzl", "module", "git_override", "archive_override", "local_path_override")\n'
            f'manifest = module("app", deps={deps!r}, overrides={{{pins}}}{args})\n'
        )

    def test_local(self):
        self.project()
        lib = self.root / "libs/local"
        lib.mkdir(parents=True)
        (lib / "MODULE.bzl").write_text(module("lib", dev_deps={"private_cli": "1"}))
        self.declare({"lib": "1"}, {"lib": 'local_path_override("libs/local")'})
        if NATIVE:
            (lib / ".buckconfig").write_text(
                "[commands]\nmod.resolve = lib//broken.bxl:bad\n"
                "dev.private = private_cli//never.bxl:bad\n"
            )
            self.assertIn("resolve", self.buck("mod", "--help"))
            self.assertNotIn("dev ", self.buck("--help"))
            self.assertEqual(self.requests, [])
        self.run_mod("resolve")
        if NATIVE:
            self.assertEqual(self.requests, ["/buckmod.tar.gz"])
            self.assertNotIn("private_cli", self.lock.read_text())
            self.buck("dev", "private", error="unrecognized subcommand")
            before = self.lock.stat().st_ino
            files = list((self.root / ".buck2-commands").iterdir())
            self.run_mod("resolve")
            self.assertEqual(self.lock.stat().st_ino, before)
            self.assertEqual(list((self.root / ".buck2-commands").iterdir()), files)
            details = self.run_mod("explain", "lib")
            self.assertIn("lib@local", details)
            self.assertEqual(details, self.run_mod("explain", "--name", "lib"))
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
            (repo / rel).write_text(text)
        git("add", ".")
        git("commit", "-qm", "Test module")
        oid = git("rev-parse", "HEAD")
        return f'git_override(remote="{repo.as_uri()}", commit="{oid}")'

    def http_pin(self, name, files):
        return "archive_override(**" + repr(self.archive(name, files)) + ")"

    def test_diamond_with_workspace_package(self):
        (self.root / "PACKAGE").write_text("# Inherit the build configuration.\n")
        self.diamond()

    def test_diamond(self):
        self.diamond()

    def diamond(self):
        self.project()
        common = self.root / "local"
        common.mkdir()
        (common / "MODULE.bzl").write_text(module("common", dev_deps={"private": "1"}))
        (common / "api.bzl").write_text('value = "shared"\n')
        left = self.git(
            "left",
            {
                "MODULE.bzl": 'load(":edges.bzl", "edges")\n'
                + module("left", rename={"common": "api"}).replace(
                    '"left"', '"left", deps=edges()'
                ),
                "edges.bzl": 'def edges():\n    return {"common":"1"}\n',
                "BUCK": 'load("@api//:api.bzl", "value")\nfilegroup(name=value, srcs=[], visibility=["PUBLIC"])',
            },
        )
        right = self.http_pin(
            "right",
            {
                "MODULE.bzl": module(
                    "right", deps={"common": "2"}, overrides={"common": "3"}
                ),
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
            "common": 'local_path_override("local")',
        }
        deps = {"left": "1", "right": "1"}
        self.declare(deps, overrides)
        self.run_mod("resolve")
        lock = self.lock.read_text()
        self.assertIn("right = archive", lock)
        self.assertIn("left = git", lock)
        self.assertIn("left = api=common", lock)
        self.assertNotIn("private", lock)
        self.assertNotIn("_bm_", lock)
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
        self.declare(deps, overrides | {"unused": self.http_pin("unused", {})})
        self.run_mod("resolve", error="Unused root override: unused")
        self.assertNotIn("/unused.tar.gz", self.requests)
        self.assertEqual(self.lock.read_text(), lock)

    def test_mixed_registry(self):
        self.project(
            {"api@1": dict(self.archive("api", {"BUCK": ""}), deps={"common": "1"})}
        )
        location = self.root / "local"
        location.mkdir()
        (location / "MODULE.bzl").write_text(
            'load(":deps.bzl", "version")\n'
            + module("common", deps={"leaf": "1"}).replace("'1'", "version")
        )
        helper = location / "deps.bzl"
        helper.write_text('version = "1"\n')
        pins = {
            "common": 'local_path_override("local")',
            "leaf": self.http_pin("leaf", {"MODULE.bzl": module("leaf")}),
        }
        self.declare({"api": "1"}, pins)
        self.run_mod("resolve")
        old = self.lock.read_text()
        self.assertNotIn("/api.tar.gz", self.requests)
        self.run_mod("check")
        helper.write_text('version = "2"\n')
        self.run_mod("check", error="[buckmod] inputs")
        self.run_mod("resolve")
        new = self.lock.read_text()
        self.assertNotEqual(old, new)
        self.assertEqual(old.split("toolchains = ")[1:], new.split("toolchains = ")[1:])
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
            "MODULE.bzl": module("codec"),
            "BUCK": 'filegroup(name="codec", srcs=[], visibility=["PUBLIC"])',
        }
        for name, text in source.items():
            (local / name).write_text(text)
        git = self.git("codec", source)
        http = self.http_pin("codec", source)
        local_pin = 'local_path_override("dev")'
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
                self.http_pin("mismatch", {"MODULE.bzl": module("other")}),
                "Expected MODULE.bzl",
            ),
            (
                self.http_pin(
                    "cyclic", {"MODULE.bzl": module("codec", deps={"codec": "1"})}
                ),
                "Dependency cycle",
            ),
            (self.http_pin("missing", {"BUCK": ""}), "MODULE.bzl"),
            (
                self.http_pin("dev", {"MODULE.bzl": module("codec", dev_only=True)}),
                "restricted to root dev_deps",
            ),
        ]:
            self.declare(deps, {"codec": bad})
            self.run_mod("resolve", error=reason)
            self.assertEqual(self.lock.read_text(), lock)
        self.declare({}, {})
        self.run_mod("resolve")
        self.run_mod("check")
        self.assertNotIn("codec", self.lock.read_text())
