"""Import exact releases, update pins and rebuild an independent workspace."""

import configparser
import json
import os
import shutil
import subprocess

import test_registry
from test_registry import sync

from registry.release import prepare


class Sync(test_registry.Workspace):
    def git_workspace(self, project):
        self.copy_project(project, catalog=False)
        try:
            for action in ("resolve", "check"):
                subprocess.run(["./buck2", "mod", action], cwd=project, check=True)
        finally:
            subprocess.run(
                ["./buck2", "kill"], cwd=project, capture_output=True, check=False
            )

    def registry_workspace(self, project):
        self.copy_project(project)
        return sync(project, self.origin)

    def test_git_cells(self):
        self.project = self.work / "git-consumer"
        self.git_workspace(self.project)
        self.addCleanup(self.buck, "kill")
        cfg = self.project / ".buckconfig.d"
        self.assertEqual(
            {p.name for p in cfg.iterdir()},
            {"modules.lock"},
        )
        lock = (cfg / "modules.lock").read_text()
        settings = configparser.ConfigParser(interpolation=None)
        settings.read([self.project / ".buckconfig", cfg / "modules.lock"])
        self.assertEqual(
            dict(settings["external_cells"]),
            {
                "prelude": "bundled",
                "buckmod": "bundled",
                "_bmr_buckmod__rules_cpp_toolchain": "git",
                "_bmr_buckmod__cpp_devtools": "git",
            },
        )
        self.buck("run", "//app:app")
        if os.getenv("BUCKMOD_TEST_GCC"):
            self.buck("run", "//app:app", "-c", "cxx.compiler=gcc")
        self.buck("mod", "check")
        self.buck("mod", "resolve")
        self.assertEqual((cfg / "modules.lock").read_text(), lock)
        graph = self.buck("mod", "graph")
        self.assertIn("buckmod/rules_cpp_toolchain@git.", graph)
        self.assertTrue(self.buck("bxl", "compdb", "--", "--target", "root//app:app"))
        self.assertEqual((cfg / "modules.lock").read_text(), lock)

    def test_git_alias_lifecycle(self):
        self.project = self.work / "consumer"
        self.git_workspace(self.project)
        self.addCleanup(self.buck, "kill")
        self.buck("bxl", "compdb", "--", "--help")
        manifest = self.project / "MODULE.bzl"
        original = manifest.read_text()
        manifest.write_text("invalid(")
        self.assertIn("resolve", self.buck("mod", "--help"))
        manifest.write_text(
            original[: original.index('        "cpp_devtools": git(')]
            + original[original.index('        "cxx_rules": git(') :]
        )
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        with self.assertRaisesRegex(AssertionError, "unknown cell alias"):
            self.buck("bxl", "compdb", "--", "--help")
        self.buck("bxl", "explain", "--", "--target", "root//app:app")
        self.buck("run", "//app:app")
        manifest.write_text(original)
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        self.buck("bxl", "compdb", "--", "--help")

    def test_starter_with_independent_toolchains(self):
        library = self.work / "library"
        self.copy_project(library, catalog=False)
        manifest = library / "MODULE.bzl"
        manifest.write_text(
            manifest.read_text().replace('"demo",', '"demo", version = "1",', 1)
        )
        shutil.copyfile(
            test_registry.EXAMPLES / "linux-sdk.bzl", library / "buck/sdk.bzl"
        )
        self.project = library
        try:
            self.buck("mod", "resolve")
            self.buck("mod", "check")
        finally:
            self.buck("kill")

        def git(*args):
            return subprocess.check_output(
                ["git", *args], cwd=library, text=True
            ).strip()

        git("init", "-q")
        git("add", ".")
        git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "--no-gpg-sign",
            "-qm",
            "Create a library from the starter",
        )
        revision = git("rev-parse", "HEAD")
        self.serve()
        self.dist.mkdir(exist_ok=True)
        data, record = prepare(library, "lab/demo", "1", revision)
        (self.dist / "demo.tar.gz").write_bytes(data)
        record["url"] = self.origin + "/demo.tar.gz"
        for source, spec in [
            (
                "git",
                f'git("{library.as_uri()}", commit = "{revision}", package = "lab/demo")',
            ),
            ("registry", '"lab/demo@1"'),
        ]:
            with self.subTest(source=source):
                self.project = self.workspace(self.work / source)
                try:
                    self.independent_consumer(
                        spec, record if source == "registry" else None
                    )
                finally:
                    self.buck("kill")

    def independent_consumer(self, spec, record):
        # The consumer has only Prelude toolchains and no project presets or SDK.
        project = self.project
        fixture = test_registry.ROOT / "registry/tests/fixtures/consumer"
        shutil.copyfile(fixture / ".buckconfig", project / ".buckconfig")
        (project / "toolchains").mkdir()
        shutil.copyfile(
            fixture / "toolchains/BUCK.fixture", project / "toolchains/BUCK"
        )
        shutil.copyfile(self.starter / "app/main.cc", project / "main.cc")
        (project / "BUCK").write_text(
            'cxx_module_binary(name="app", srcs=["main.cc"], deps=["demo//math:math"])\n'
        )
        (project / "MODULE.bzl").write_text(
            f'module("consumer", deps={{"demo": {spec}}})\n'
        )
        args = []
        if record:
            (project / "records.json").write_text(json.dumps({"lab/demo@1": record}))
            args = ["--records", "records.json"]
        self.buck("mod", "resolve", *args)
        self.buck("mod", "check")
        lock = (project / ".buckconfig.d/modules.lock").read_text()
        self.assertNotIn("rules_cpp_toolchain", lock)
        self.assertNotIn("cpp_devtools", lock)
        targets = self.buck("targets", "demo//...").splitlines()
        self.assertTrue(
            any(label.endswith("//math:math") for label in targets), targets
        )
        self.assertFalse(any("//buck/" in label for label in targets), targets)
        self.buck("run", "//:app")
        if os.getenv("BUCKMOD_TEST_GCC"):
            self.buck("run", "//:app", "-c", "smoke.compiler=gcc")

    def test_starter_pins(self):
        self.serve()
        index = self.index(self.publish())
        snapshot = self.work / "snapshot"
        git = self.work / "git"
        self.registry_workspace(snapshot)
        self.addCleanup(
            subprocess.run, ["./buck2", "kill"], cwd=snapshot, capture_output=True
        )
        self.git_workspace(git)
        versions = test_registry.VERSIONS

        def lock(project):
            config = configparser.ConfigParser(interpolation=None)
            config.read(project / ".buckconfig.d/modules.lock")
            return config

        http_lock = lock(snapshot)
        git_lock = lock(git)
        self.assertEqual(dict(http_lock["buckmod_versions"]), versions)
        for key in ["cpp_devtools", "rules_cpp_toolchain"]:
            self.assertEqual(
                git_lock["buckmod_packages"]["_bmr_buckmod__" + key], "buckmod/" + key
            )
        self.assertNotIn("rules_cppm", git_lock["cells"])
        # The Git starter and the registry example release independently.
        starter = lock(self.starter)
        self.assertEqual(
            dict(git_lock["buckmod_versions"]), dict(starter["buckmod_versions"])
        )
        for name, version in versions.items():
            cell = "external_cell_" + name
            self.assertEqual(
                git_lock["external_cell__bmr_buckmod__" + name]["git_origin"],
                (self.sources / name).as_uri(),
            )
            self.assertEqual(
                git_lock["external_cell__bmr_buckmod__" + name]["commit_hash"],
                starter["external_cell__bmr_buckmod__" + name]["commit_hash"],
            )
            entry = index[f"{name}@{version}"]
            for key in ("url", "sha256"):
                self.assertEqual(http_lock[cell][key], entry[key])

    def test_refresh_source_dependency(self):
        self.serve()
        self.publish()
        self.project = self.work / "project"
        self.addCleanup(self.buck, "kill")
        self.registry_workspace(self.project)
        lib = self.project / "lib"
        self.local_library(
            lib,
            'module("lib", platform = ["prelude", "toolchains"])\n',
        )
        (lib / "BUCK").write_text(
            'genrule(name = "mode", out = "mode", cmd = select({'
            '"toolchains//config:sanitizer[address]": "echo address > $OUT", '
            '"DEFAULT": "echo plain > $OUT"}))\n'
        )
        module = self.project / "MODULE.bzl"
        module.write_text(
            module.read_text().replace(
                "deps = {}",
                'overrides = {"lib": local("lib")}, deps = {"lib": "1"}',
            )
        )
        sync(self.project, self.origin)
        self.assertIn("lib@local", self.buck("mod", "graph"))
        self.buck("mod", "check")
        for mode, value in (("debug", "plain"), ("asan", "address")):
            output = self.work / mode
            self.buck("build", "lib//:mode", "-m", mode, "--out", str(output))
            self.assertEqual(output.read_text().strip(), value)

    def test_sync(self):
        _, requests = self.serve()
        self.publish()
        self.project = self.work / "project"
        self.addCleanup(self.buck, "kill")
        digest = self.registry_workspace(self.project)
        snapshot = self.dist / "snapshots" / (digest + ".tar.gz")
        requests.clear()
        self.assertEqual(sync(self.project, self.origin, snapshot=digest), digest)
        self.assertNotIn("/latest.json", requests)
        original_snapshot = snapshot.read_bytes()
        snapshot.write_bytes(b"damaged")
        with self.assertRaises(subprocess.CalledProcessError):
            sync(self.project, self.origin, digest)
        snapshot.write_bytes(original_snapshot)
        self.buck("run", "//app:app")
        lock = self.project / ".buckconfig.d/modules.lock"
        before = lock.read_bytes()
        owned = self.project / "app/main.cc"
        owned.write_text(owned.read_text() + "// project edit\n")
        candidate = self.work / "next"
        shutil.copytree(test_registry.DATA / "modules", candidate / "modules")
        extra = candidate / "modules/demo_lib/1/metadata.json"
        extra.parent.mkdir(parents=True)
        extra.write_text(
            json.dumps(
                {
                    "source": {
                        "url": "https://example.org/lib.tar.gz",
                        "sha256": "b" * 64,
                    }
                }
            )
        )
        self.publish(candidate)
        self.assertNotEqual(sync(self.project, self.origin), digest)
        self.assertEqual(lock.read_bytes(), before)
        module = self.project / "MODULE.bzl"
        original = module.read_text()
        module.write_text(original.replace("deps = {}", 'deps = {"absent":"1"}'))
        with self.assertRaises(subprocess.CalledProcessError):
            sync(self.project, self.origin)
        self.assertEqual(lock.read_bytes(), before)
        # A conflicting configuration must roll back the lock.
        local = self.project / ".buckconfig.local"
        local.write_text("[buckmod]\ninputs = stale\n")
        module.write_text(
            "".join(
                line for line in original.splitlines(True) if "dev_deps =" not in line
            )
        )
        with self.assertRaises(subprocess.CalledProcessError):
            sync(self.project, self.origin)
        local.unlink()
        self.assertEqual(lock.read_bytes(), before)
        module.write_text(original.replace("deps = {}", 'deps = {"demo_lib":"1"}'))
        self.assertNotEqual(sync(self.project, self.origin), digest)
        self.assertIn(b"demo_lib", lock.read_bytes())
        self.assertIn("project edit", owned.read_text())
        self.buck("kill")
        checkout = self.work / "fresh"
        shutil.copytree(
            self.project, checkout, ignore=shutil.ignore_patterns("buck-out")
        )
        self.project = checkout
        requests.clear()
        self.buck("mod", "check")
        self.buck("mod", "resolve")
        self.assertEqual(
            (checkout / ".buckconfig.d/modules.lock").read_bytes(), lock.read_bytes()
        )
        self.buck("run", "//app:app")
        self.assertFalse(
            any(p.startswith(("/latest.json", "/snapshots/")) for p in requests)
        )
