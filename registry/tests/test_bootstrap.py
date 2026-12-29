"""Import exact releases, update pins and rebuild an independent workspace."""

import configparser
import json
import os
import shutil
import subprocess
from unittest.mock import patch

import test_registry

from tools.bootstrap import bootstrap, import_records, resolve


class Bootstrap(test_registry.Workspace):
    def test_filter_import(self):
        path = self.work / "selected.json"
        index = {"org/api@1": {}, "org/unrelated@1": {}}
        with (
            patch(
                "tools.bootstrap.command",
                side_effect=['["org/api@1"]', '["org/withdrawn@1"]'],
            ),
            patch("tools.bootstrap.resolve") as final,
        ):
            import_records(self.work, path, index)
        self.assertEqual(json.loads(path.read_bytes()), {"org/api@1": {}})
        final.assert_called_once_with(self.work, "--records", "selected.json")

    def git_workspace(self, project):
        self.copy_project(project, catalog=False)
        self.pin_resolver(project)
        try:
            resolve(project)
        finally:
            subprocess.run(
                ["./buck2", "kill"], cwd=project, capture_output=True, check=False
            )

    def registry_workspace(self, project):
        self.copy_project(project)
        self.pin_resolver(project)
        return bootstrap(project, self.origin)

    def test_git_cells(self):
        self.project = self.work / "git-consumer"
        self.git_workspace(self.project)
        self.addCleanup(self.buck, "kill")
        cfg = self.project / ".buckconfig.d"
        self.assertEqual(
            {p.name for p in cfg.iterdir()},
            {"modules.lock", "buckmod"},
        )
        lock = (cfg / "modules.lock").read_text()
        settings = configparser.ConfigParser(interpolation=None)
        settings.read(
            [self.project / ".buckconfig", cfg / "buckmod", cfg / "modules.lock"]
        )
        self.assertNotIn("registry", settings["cells"])
        self.assertEqual(
            dict(settings["external_cells"]),
            {
                "prelude": "bundled",
                "buckmod": "git",
                "rules_cppm": "git",
                "rules_cpp_toolchain": "git",
                "cpp_devtools": "git",
            },
        )
        self.buck("run", "//app:app")
        if os.getenv("BUCKMOD_TEST_GCC"):
            self.buck("run", "//app:app", "-c", "rules_cppm.compiler=gcc")
        self.buck("mod", "check")
        self.buck("mod", "resolve")
        self.assertEqual((cfg / "modules.lock").read_text(), lock)
        graph = self.buck("mod", "graph")
        self.assertNotIn("registry@", graph)
        self.assertIn("toolchain cxx -> rules_cpp_toolchain@git.", graph)
        self.assertTrue(self.buck("cpp", "compdb", "--target", "root//app:app"))
        with self.assertRaisesRegex(ValueError, "--registry"):
            bootstrap(self.project)
        self.assertEqual((cfg / "modules.lock").read_text(), lock)

    def test_git_command_lifecycle(self):
        self.project = self.work / "consumer"
        self.git_workspace(self.project)
        self.addCleanup(self.buck, "kill")
        self.assertIn("compdb", self.buck("cpp", "--help"))
        manifest = self.project / "MODULE.bzl"
        original = manifest.read_text()
        manifest.write_text("invalid(")
        self.assertIn("resolve", self.buck("mod", "--help"))
        manifest.write_text(
            original[: original.index("    dev_deps =")]
            + original[original.index("    toolchains =") :]
        )
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        self.assertNotIn("compdb", self.buck("cpp", "--help"))
        self.buck("cpp", "explain", "--target", "root//app:app")
        self.buck("run", "//app:app")
        manifest.write_text(original)
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        self.assertIn("compdb", self.buck("cpp", "--help"))

    def test_git_library(self):
        library = self.work / "library"
        self.git_workspace(library)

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
        self.project = self.work / "consumer"
        self.git_workspace(self.project)
        self.addCleanup(self.buck, "kill")
        manifest = self.project / "MODULE.bzl"
        manifest.write_text(
            manifest.read_text()
            .replace('"demo",', '"consumer",', 1)
            .replace(
                "deps = {",
                f'deps = {{"demo": git("{library.as_uri()}", commit = "{revision}"), ',
                1,
            )
        )
        app = self.project / "app/BUCK"
        app.write_text(app.read_text().replace("//math:math", "demo//math:math"))
        # Removing the local provider ensures the app really imports the Git library.
        shutil.rmtree(self.project / "math")
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        settings = configparser.ConfigParser(interpolation=None)
        settings.read(self.project / ".buckconfig.d/modules.lock")
        self.assertEqual(
            set(settings["cell_mappings"]["demo"].split(",")),
            {"prelude", "rules_cppm", "toolchains"},
        )
        self.buck("run", "//app:app")
        if os.getenv("BUCKMOD_TEST_GCC"):
            self.buck("run", "//app:app", "-c", "rules_cppm.compiler=gcc")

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
        self.assertFalse((git / "versions.json").exists())
        versions = json.loads((snapshot / "versions.json").read_text())

        def lock(project):
            config = configparser.ConfigParser(interpolation=None)
            config.read(project / ".buckconfig.d/modules.lock")
            return config

        http_lock = lock(snapshot)
        git_lock = lock(git)
        self.assertEqual(dict(http_lock["buckmod_versions"]), versions)
        self.assertEqual(
            dict(git_lock["cell_mappings"]), dict(http_lock["cell_mappings"])
        )
        self.assertEqual(
            git_lock["buckmod"]["toolchains"], http_lock["buckmod"]["toolchains"]
        )
        # The Git starter and the registry example release independently.
        starter = lock(self.starter)
        self.assertEqual(
            dict(git_lock["buckmod_versions"]), dict(starter["buckmod_versions"])
        )
        for name, version in versions.items():
            cell = "external_cell_" + name
            self.assertEqual(
                git_lock[cell]["git_origin"], (self.sources / name).as_uri()
            )
            self.assertEqual(
                git_lock[cell]["commit_hash"], starter[cell]["commit_hash"]
            )
            entry = index[f"{name}@{version}"]
            for key in ("url", "sha256"):
                self.assertEqual(http_lock[cell][key], entry[key])

    def test_pin_changes_preserve_unrelated_settings(self):
        project = self.work / "consumer"
        self.copy_project(project, catalog=False)
        self.pin_resolver(project)
        pin = project / ".buckconfig.d/buckmod"
        original = pin.read_text()
        extra = "# Project settings\n[other]\nbuckmod = root\ncommit_hash = original\n"
        pin.write_text(extra + original)
        revision = "a" * 40
        with (
            patch("tools.bootstrap.discover", return_value=("b" * 64, {})),
            patch("tools.bootstrap.resolve"),
        ):
            bootstrap(project, self.origin)
            self.assertEqual(
                pin.read_text(),
                extra + original,
            )
            bootstrap(project, resolver_commit=revision)
            self.assertTrue(pin.read_text().startswith(extra))
            self.assertIn(f"commit_hash = {revision}", pin.read_text())
            self.assertIn(f"git_origin = {self.repo.as_uri()}", pin.read_text())

    def test_first_attachment_rolls_back(self):
        project = self.work / "invalid"
        with self.assertRaisesRegex(ValueError, "resolver pin"):
            bootstrap(project, self.origin)
        self.copy_project(project, catalog=False)
        self.pin_resolver(project)
        cfg = project / ".buckconfig.d"
        before = (cfg / "buckmod").read_bytes()
        with self.assertRaisesRegex(ValueError, "--registry"):
            bootstrap(project, snapshot="0" * 64)
        with self.assertRaisesRegex(ValueError, "full Git commit"):
            bootstrap(project, resolver_commit="main")
        with (
            patch("tools.bootstrap.discover", return_value=("a" * 64, {})),
            patch("tools.bootstrap.import_records", side_effect=RuntimeError("failed")),
            self.assertRaisesRegex(RuntimeError, "failed"),
        ):
            bootstrap(project, self.origin)
        self.assertEqual([p.name for p in cfg.iterdir()], ["buckmod"])
        self.assertEqual((cfg / "buckmod").read_bytes(), before)

    def test_refresh_source_dependency(self):
        self.serve()
        self.publish()
        self.project = self.work / "project"
        self.addCleanup(self.buck, "kill")
        self.registry_workspace(self.project)
        lib = self.project / "lib"
        lib.mkdir()
        (lib / "MODULE.bzl").write_text(
            'load("@buckmod//:defs.bzl", "module")\n'
            'manifest = module("lib", platform = ["prelude", "toolchains"])\n'
        )
        (lib / ".buckconfig.d").mkdir()
        (lib / ".buckconfig.d/modules.lock").write_text(
            '# generated\n# buckmod.package {"schema":"buckmod.package/v1","name":"lib",'
            '"public":{"platform":["prelude","toolchains"]},"sources":[],"registry":{}}\n'
        )
        (lib / "BUCK").write_text(
            'genrule(name = "mode", out = "mode", cmd = select({'
            '"toolchains//:asan": "echo address > $OUT", '
            '"DEFAULT": "echo plain > $OUT"}))\n'
        )
        module = self.project / "MODULE.bzl"
        module.write_text(
            'load("@buckmod//:defs.bzl", "local")\n'
            + module.read_text().replace(
                'deps = {"rules_cppm"',
                'overrides = {"lib": local("lib")}, deps = {"lib": "1", "rules_cppm"',
            )
        )
        bootstrap(self.project, self.origin)
        self.assertIn("lib@local", self.buck("mod", "graph"))
        self.buck("mod", "check")
        for mode, value in (("debug", "plain"), ("asan", "address")):
            output = self.work / mode
            self.buck("build", "lib//:mode", "-m", mode, "--out", str(output))
            self.assertEqual(output.read_text().strip(), value)

    def test_bootstrap(self):
        _, requests = self.serve()
        self.publish()
        self.project = self.work / "project"
        self.addCleanup(self.buck, "kill")
        digest = self.registry_workspace(self.project)
        cfg = self.project / ".buckconfig.d"
        resolver = (cfg / "buckmod").read_bytes()
        snapshot = self.dist / "snapshots" / (digest + ".tar.gz")
        requests.clear()
        self.assertEqual(bootstrap(self.project, self.origin, snapshot=digest), digest)
        self.assertNotIn("/latest.json", requests)
        original_snapshot = snapshot.read_bytes()
        snapshot.write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "snapshot digest"):
            bootstrap(self.project, self.origin, digest)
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
        self.assertNotEqual(bootstrap(self.project, self.origin), digest)
        self.assertEqual(lock.read_bytes(), before)
        module = self.project / "MODULE.bzl"
        original = module.read_text()
        module.write_text(
            original.replace(
                'deps = {"rules_cppm"', 'deps = {"absent":"1", "rules_cppm"'
            )
        )
        with self.assertRaises(subprocess.CalledProcessError):
            bootstrap(self.project, self.origin)
        self.assertEqual(lock.read_bytes(), before)
        # A conflicting configuration must roll back the lock.
        cfg = lock.parent
        self.assertFalse((cfg / "registry").exists())
        local = self.project / ".buckconfig.local"
        local.write_text("[buckmod]\ninputs = stale\n")
        module.write_text(
            "".join(
                line for line in original.splitlines(True) if "dev_deps =" not in line
            )
        )
        with self.assertRaises(subprocess.CalledProcessError):
            bootstrap(self.project, self.origin)
        local.unlink()
        self.assertEqual(lock.read_bytes(), before)
        self.assertFalse((cfg / "registry").exists())
        module.write_text(
            original.replace(
                'deps = {"rules_cppm"', 'deps = {"demo_lib":"1", "rules_cppm"'
            )
        )
        self.assertNotEqual(bootstrap(self.project, self.origin), digest)
        self.assertEqual((cfg / "buckmod").read_bytes(), resolver)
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

    def test_resolver_updates_are_independent(self):
        _, requests = self.serve()
        self.publish()
        git = self.init_resolver()
        self.project = self.work / "demo"
        self.registry_workspace(self.project)
        self.addCleanup(self.buck, "kill")
        cfg = self.project / ".buckconfig.d"
        before = {p.name: p.read_bytes() for p in cfg.iterdir()}
        git("commit", "--no-gpg-sign", "--allow-empty", "-qm", "Next resolver")
        revision = git("rev-parse", "HEAD")
        requests.clear()
        bootstrap(self.project, resolver_commit=revision)
        self.assertNotIn("/latest.json", requests)
        self.assertIn(revision.encode(), (cfg / "buckmod").read_bytes())
        self.assertNotEqual((cfg / "modules.lock").read_bytes(), before["modules.lock"])
        self.assertFalse((cfg / "registry").exists())
        self.buck("mod", "check")
        with self.assertRaisesRegex(ValueError, "separately"):
            bootstrap(self.project, self.origin, resolver_commit=revision)
        stable = {p.name: p.read_bytes() for p in cfg.iterdir()}
        (self.repo / "commands.bxl").write_text("fail('invalid resolver')")
        git("commit", "--no-gpg-sign", "-qam", "Broken resolver")
        with self.assertRaises(subprocess.CalledProcessError):
            bootstrap(self.project, resolver_commit=git("rev-parse", "HEAD"))
        self.assertEqual({p.name: p.read_bytes() for p in cfg.iterdir()}, stable)
        self.buck("mod", "check")
