"""Publish into temporary storage and consume a snapshot over loopback."""

import functools
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from registry.protocol import ROOT, config, load, snapshot_key
from registry.publish import checkout, publish

DATA = Path(os.environ.get("BUCKMOD_DATA", ROOT / "registry/tests/fixtures")).resolve()
EXAMPLES = ROOT / "examples/registry"
VERSIONS = {
    name: spec.split("@")[1] for name, spec in load(EXAMPLES / "versions.json").items()
}
STARTER = {name: f"{name}@{version}" for name, version in VERSIONS.items()}


class Workspace(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.dist = self.work / "dist"
        self.sources = Path(os.environ.get("BUCKMOD_SOURCES", ROOT.parent)).resolve()
        self.origin = "http://127.0.0.1:8137"

        self.repo = self.work / "resolver"
        self.starter = self.sources / "buck2-cpp-starter"

    def copy_project(self, project, *, catalog=True):
        # Use the same files as a generated project, excluding local build state.
        for name in (
            ".buckconfig",
            ".clang-format",
            ".clang-tidy",
            ".gitignore",
            "buck2",
            "BUCK",
            "PACKAGE",
            "app",
            "math",
            "buck",
        ):
            path = self.starter / name
            if path.is_dir():
                shutil.copytree(path, project / name)
            else:
                project.mkdir(exist_ok=True)
                shutil.copy2(path, project / name)
        if catalog:
            shutil.copyfile(EXAMPLES / "MODULE.bzl", project / "MODULE.bzl")
            (project / "versions.json").write_text(json.dumps(VERSIONS))
        else:
            manifest = (self.starter / "MODULE.bzl").read_text()
            for name in VERSIONS:
                manifest = manifest.replace(
                    f"https://github.com/buckmod/{name}.git",
                    (self.sources / name).as_uri(),
                )
            (project / "MODULE.bzl").write_text(
                manifest.replace('"buck2-cpp-starter",', '"demo",')
            )

    def init_resolver(self):
        """Exercise the current resolver files through a real Git cell."""
        self.repo.mkdir()

        def git(*args):
            return subprocess.check_output(
                [
                    "git",
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    *args,
                ],
                cwd=self.repo,
                text=True,
            ).strip()

        git("init", "-q")
        for name in json.loads((ROOT / "bootstrap.json").read_text()):
            path = ROOT / name
            (shutil.copytree if path.is_dir() else shutil.copyfile)(
                path, self.repo / name
            )
        git("add", ".")
        git("commit", "--no-gpg-sign", "-qm", "Initial resolver")
        return git

    def pin_resolver(self, project, *, registry=False):
        if not self.repo.exists():
            self.init_resolver()
        cfg = project / ".buckconfig.d"
        cfg.mkdir(exist_ok=True)
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=self.repo, text=True
        ).strip()
        mapping = "root,registry" if registry else "root"
        (cfg / "buckmod").write_text(
            "[external_cells]\nbuckmod = git\n\n"
            f"[cell_mappings]\nbuckmod = {mapping}\n\n"
            "[external_cell_buckmod]\n"
            f"git_origin = {self.repo.as_uri()}\ncommit_hash = {revision}\n"
        )

    def install(self, cfg, release):
        self.pin_resolver(cfg.parent, registry=True)
        (cfg / "registry").write_text(config(self.origin, release["sha256"]))

    def publish(self, root=DATA):
        return publish(root, self.sources, self.dist, self.origin)

    def index(self, pins):
        path = self.dist / snapshot_key(pins["sha256"])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), pins["sha256"])
        with tarfile.open(path) as archive:
            self.assertEqual(archive.getnames(), ["index.json"])
            return json.load(archive.extractfile("index.json"))

    def serve(self):
        requests = []

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.headers.get("User-Agent", "").startswith("Python-urllib/"):
                    self.send_error(403, "Expected an application user agent")
                    return
                requests.append(self.path)
                super().do_GET()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Handler, directory=self.dist)
        )
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        return server, requests

    def buck(self, *args):
        result = subprocess.run(
            ["./buck2", *args],
            cwd=self.project,
            env={**os.environ, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"},
            text=True,
            capture_output=True,
            check=False,
            timeout=1800
            if os.getenv("BUCKMOD_TEST_R2") or os.getenv("BUCKMOD_TEST_SDK")
            else 120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def sync_commands(self):
        subprocess.run(
            ["./buck/sync-commands"], cwd=self.project, check=True, capture_output=True
        )

    def bxl(self, name, *args, mode=None):
        flags = ["-m", mode] if mode else []
        return json.loads(
            self.buck(
                "bxl",
                ("cxx_rules//" if name == "explain.bxl:explain" else "cpp_devtools//")
                + name,
                *flags,
                "--",
                "--target",
                "root//app:app",
                *args,
            )
        )


class Registry(Workspace):
    def test_snapshot(self):
        first = self.publish()
        index = self.index(first)
        self.assertEqual(load(self.dist / "latest.json"), first)
        self.assertEqual(index[STARTER["rules_cpp_toolchain"]]["toolchain"], "cxx")
        self.assertTrue(index[STARTER["cpp_devtools"]]["dev_only"])
        self.assertIn("clang@23.1.8-1", index)
        for name in STARTER.values():
            entry = index[name]
            self.assertNotIn("source", entry)
            filename = self.dist / urlsplit(entry["url"]).path.lstrip("/")
            self.assertEqual(
                hashlib.sha256(filename.read_bytes()).hexdigest(), entry["sha256"]
            )
        self.assertEqual(self.publish(), first)

        alternate = self.work / "alternate"
        shutil.copytree(DATA / "modules", alternate / "modules")
        release = alternate / "modules/extra/1/metadata.json"
        release.parent.mkdir(parents=True)
        pin = {"url": "https://example.org/extra.tar.gz", "sha256": "a" * 64}
        release.write_text(json.dumps({"source": pin}))
        second = self.publish(alternate)
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertEqual(self.index(second)["extra@1"], pin)
        self.assertEqual(self.index(first), index)
        for dep in ("missing", "cpp_devtools", "rules_cpp_toolchain"):
            release.write_text(
                json.dumps({"source": pin, "deps": {dep: VERSIONS.get(dep, "1")}})
            )
            with self.assertRaisesRegex(ValueError, dep):
                self.publish(alternate)
            self.assertEqual(load(self.dist / "latest.json"), second)

    def test_snapshot_has_no_resolver(self):
        self.serve()
        self.project = self.work / "moved"
        self.copy_project(self.project)
        self.addCleanup(self.buck, "kill")

        pins = self.publish()
        self.assertEqual(set(pins), {"schema", "sha256"})
        self.assertFalse((self.dist / "bootstrap").exists())
        self.assertFalse((self.dist / "pairs").exists())
        cfg = self.project / ".buckconfig.d"
        cfg.mkdir()
        self.install(cfg, pins)
        self.buck("mod", "resolve")
        self.sync_commands()
        self.buck("mod", "check")
        self.assertIn("rules_cppm", self.buck("mod", "graph"))
        self.assertIn("rules_cppm", self.buck("mod", "explain", "rules_cppm"))

    def test_native_metadata(self):
        self.publish()
        candidate = self.work / "native"
        shutil.copytree(DATA / "modules", candidate / "modules")
        manifest = (
            candidate
            / "modules/rules_cpp_toolchain"
            / VERSIONS["rules_cpp_toolchain"]
            / "metadata.json"
        )
        record = load(manifest)
        manifest.write_text(json.dumps(record | {"deps": {"other": "1"}}))
        with self.assertRaisesRegex(ValueError, "no duplicate fields"):
            self.publish(candidate)
        manifest.write_text(json.dumps(record))
        manifest.parent.rename(manifest.parent.with_name("wrong-version"))
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            self.publish(candidate)

    def test_candidate_validation(self):
        alt = self.work / "candidate"
        alt.mkdir()

        def record(name, version="1", **metadata):
            path = alt / "modules" / name / version / "metadata.json"
            path.parent.mkdir(exist_ok=True, parents=True)
            pin = {"url": "https://example.org/lib.tar.gz", "sha256": "a" * 64}
            path.write_text(json.dumps({"source": pin, **metadata}))
            return path

        record("base")
        record("base", "2")
        record("left", deps={"base": "1"})
        record("right", deps={"base": "1"})
        record("app", deps={"left": "1", "right": "1"})
        record(
            "extra",
            deps={"base": "2"},
            use_repo={"test": ["runner"]},
            rename={"runner": "tests"},
        )
        original = self.publish(alt)
        for name, kwargs, message in [
            ("root", {}, "reserved"),
            ("a+b", {}, "Invalid"),
            ("invalid", {"dev_only": "yes"}, "boolean"),
            ("invalid", {"toolchain": "cxx", "dev_only": True}, "toolchain role"),
            ("invalid", {"rename": {"missing": "a"}}, "undeclared"),
            ("invalid", {"platform": ["registry"]}, "bootstrap cell"),
            (
                "invalid",
                {"deps": {"base": "1"}, "use_repo": {"hook": ["base"]}},
                "Duplicate dependency",
            ),
        ]:
            with self.subTest(name=name, metadata=kwargs):
                path = record(name, **kwargs)
                with self.assertRaisesRegex(ValueError, message):
                    self.publish(alt)
                path.unlink()
                self.assertEqual(load(self.dist / "latest.json"), original)
        record("alpha", deps={"beta": "1"})
        record("beta", deps={"alpha": "1"})
        with self.assertRaisesRegex(ValueError, "alpha@1 -> beta@1 -> alpha@1"):
            self.publish(alt)
        self.assertEqual(load(self.dist / "latest.json"), original)

    def test_version_history(self):
        candidate = self.work / "releases"
        candidate.mkdir()
        path = candidate / "modules/lib/1/metadata.json"
        path.parent.mkdir(parents=True)
        source = {"url": "https://example.org/pkg.tar.gz", "sha256": "a" * 64}
        record = {"source": source}
        path.write_text(json.dumps(record))
        pins = self.publish(candidate)
        (self.dist / "history.json").unlink()
        self.assertEqual(self.publish(candidate), pins)
        path.unlink()
        removed = self.publish(candidate)
        for field, change in [
            ("sha256", {"source": source | {"sha256": "b" * 64}}),
            ("toolchain", {"toolchain": "cxx"}),
            ("platform", {"platform": ["prelude"]}),
            ("dev_only", {"dev_only": True}),
            ("rename", {"rename": {}}),
        ]:
            path.write_text(json.dumps(record | change))
            with self.assertRaisesRegex(ValueError, "lib@1: published field " + field):
                self.publish(candidate)
            self.assertEqual(load(self.dist / "latest.json"), removed)
        updated = path.parents[1] / "2/metadata.json"
        updated.parent.mkdir()
        path.rename(updated)
        self.assertIn("lib@2", self.index(self.publish(candidate)))
        self.assertEqual(self.index(pins)["lib@1"], source)

    def test_archive_integrity(self):
        pins = self.publish()
        path = self.dist / snapshot_key(pins["sha256"])
        path.write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "corrupt immutable archive"):
            self.publish()

    def test_root_cell(self):
        _, requests = self.serve()
        sources = self.work / "sources"
        sources.mkdir()
        for repo in ("rules_cppm", "rules_cpp_toolchain", "cpp_devtools"):
            (sources / repo).symlink_to(self.sources / repo)
        self.sources = sources
        library = sources / "calc"
        self.copy_project(library)
        self.project = library
        cfg = library / ".buckconfig.d"
        cfg.mkdir()
        self.install(cfg, self.publish())
        (cfg / "modules.lock").write_text(self.buck("bxl", "buckmod//mod.bxl:resolve"))
        self.sync_commands()
        self.buck("bxl", "buckmod//mod.bxl:check")
        self.buck("kill")

        def git(*args):
            return subprocess.check_output(
                ["git", *args], cwd=library, text=True
            ).strip()

        git("init", "-q")
        git("add", ".")
        git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "Standalone library",
        )
        source = {"repo": "calc", "commit": git("rev-parse", "HEAD")}
        (library / "math/square.cc").write_text("#error dirty checkout")
        files = checkout(sources, source)
        self.assertEqual(files, checkout(sources, source | {"path": "."}))
        self.assertTrue(files["buck2"][1])
        for path in ("", "..", "/math", "math/../app", "math//app", "./math"):
            with self.assertRaises(ValueError):
                checkout(sources, source | {"path": path})

        alternate = self.work / "alternate"
        shutil.copytree(DATA / "modules", alternate / "modules")
        record = alternate / "modules/calc/1/metadata.json"
        record.parent.mkdir(parents=True)
        record.write_text(
            json.dumps(
                {
                    "source": source,
                    "deps": {"rules_cppm": VERSIONS["rules_cppm"]},
                    "platform": ["prelude", "toolchains"],
                }
            )
        )
        pins = self.publish(alternate)
        index = self.index(pins)
        self.project = self.work / "consumer"
        self.copy_project(self.project)
        self.addCleanup(self.buck, "kill")
        cfg = self.project / ".buckconfig.d"
        cfg.mkdir()
        self.install(cfg, pins)
        module = self.project / "MODULE.bzl"
        module.write_text(
            module.read_text()
            .replace('deps = {"rules_cppm"', 'deps = {"calc":"1","rules_cppm"')
            .replace('dev_deps = {"cpp_devtools": versions["cpp_devtools"]},', "")
        )
        app = self.project / "app/BUCK"
        app.write_text(app.read_text().replace("//math:math", "calc//math:math"))
        lock = self.buck("bxl", "buckmod//mod.bxl:resolve")
        self.assertNotIn("cpp_devtools", lock)
        (cfg / "modules.lock").write_text(lock)
        requests.clear()
        self.buck("run", "//app:app")
        self.assertIn(urlsplit(index["calc@1"]["url"]).path, requests)
        self.assertNotIn(urlsplit(index[STARTER["cpp_devtools"]]["url"]).path, requests)

    def test_workspace(self):
        server, requests = self.serve()
        pins = self.publish()
        index = self.index(pins)
        self.project = self.work / "demo"
        self.copy_project(self.project)
        if os.getenv("BUCKMOD_TEST_R2"):
            self.assertFalse(
                os.getenv("BUCKMOD_TEST_GCC"),
                "GCC needs the host toolchain registration",
            )
            shutil.copyfile(EXAMPLES / "clangup.bzl", self.project / "MODULE.bzl")
        configs = self.project / ".buckconfig.d"
        configs.mkdir()
        self.install(configs, pins)
        self.addCleanup(self.buck, "kill")
        self.assertIn("resolve", self.buck("mod", "--help"))
        self.assertNotRegex(self.buck("--help"), r"(?m)^  cpp\s")
        self.assertEqual(requests, [])
        self.buck("mod", "resolve")
        self.sync_commands()
        self.assertIn("compdb", self.buck("cpp", "--help"))
        lock = (configs / "modules.lock").read_text()
        self.assertIn("toolchains = cxx_rules=rules_cpp_toolchain,prelude,root", lock)
        self.assertIn("cpp_devtools = prelude,rules_cppm,toolchains", lock)
        self.assertCountEqual(requests, ["/" + snapshot_key(pins["sha256"])])
        # The execution platform can load the rule cells through the root PACKAGE.
        rules = {
            urlsplit(index[key]["url"]).path
            for key in (STARTER["rules_cppm"], STARTER["rules_cpp_toolchain"])
        }
        requests.clear()
        self.buck("mod", "check")
        self.assertLessEqual(set(requests), rules)
        # Start from a fresh checkout with only the pinned configuration.
        self.buck("kill")
        candidate = self.work / "candidate"
        shutil.copytree(DATA / "modules", candidate / "modules")
        extra = candidate / "modules/extra/1/metadata.json"
        extra.parent.mkdir(parents=True)
        extra.write_text(
            json.dumps(
                {
                    "source": {
                        "url": "https://example.org/extra.tar.gz",
                        "sha256": "9" * 64,
                    }
                }
            )
        )
        self.assertNotEqual(self.publish(candidate), pins)
        checkout = self.work / "checkout"
        shutil.copytree(
            self.project, checkout, ignore=shutil.ignore_patterns("buck-out")
        )
        self.project = checkout
        requests.clear()
        self.buck("run", "//app:app")
        self.buck("run", "//app:app", "-m", "release")
        self.assertCountEqual(requests, rules)
        requests.clear()
        release = json.loads(
            self.buck("cpp", "explain", "-m", "release", "--target", "root//app:app")
        )
        self.assertEqual(release["settings"]["compilation_mode"], "opt")
        self.assertEqual(release["runtime"]["compiler"], "clang")
        self.assertEqual(requests, [])
        self.buck("cpp", "syntax", "--help")
        self.assertEqual(
            requests, [urlsplit(index[STARTER["cpp_devtools"]]["url"]).path]
        )
        server.shutdown()

        # All remaining queries use the cached rule cells.
        def cpp(name, *args):
            return json.loads(
                self.buck("cpp", name, "--target", "root//app:app", *args)
            )

        self.assertEqual(cpp("syntax", "--deps", "true"), [])
        self.buck("cpp", "ci", "--target", "root//app:app", "--deps", "true")
        for kind in ("fmt", "lint"):
            self.assertEqual(len(cpp(kind)), 1)
        result = cpp("check", "--deps", "true")
        self.assertEqual(len(result), 2)
        for file in result.values():
            report = load(self.project / file)["data"]
            self.assertEqual(report["status"], "success", report["message"])
        impact = load(self.project / cpp("impact")["path"])["units"]
        self.assertEqual(impact["root//app:app"]["main.cc"]["imports"], ["math"])
        database = load(self.project / cpp("compdb")["path"])
        self.assertEqual(
            {Path(row["file"]).name for row in database},
            {"main.cc", "math.cppm", "square.cc"},
        )
        if os.getenv("BUCKMOD_TEST_R2"):
            self.assertIn("cxx_compiler", str(database))
        unit = load(self.project / cpp("prepare", "--file", "main.cc")["path"])
        self.assertEqual([Path(row["file"]).name for row in unit], ["main.cc"])

        if os.getenv("BUCKMOD_TEST_GCC"):
            (self.project / ".buckconfig.local").write_text(
                "[rules_cppm]\ncompiler = gcc\n"
            )
            self.buck("run", "//app:app", "-m", "release")
            release = self.bxl("explain.bxl:explain", mode="release")
            self.assertEqual(release["runtime"]["compiler"], "gcc")
            gcc_db = load(self.project / self.bxl("ide.bxl:compdb")["path"])
            self.assertIn("g++", gcc_db[0]["arguments"][0])
            (self.project / ".buckconfig.local").unlink()

        # Check report contents independently of the BXL command's exit status.
        (self.project / "app/main.cc").write_text(
            "import math;\nint main(){return square(-7)!=49;}\n"
        )
        with self.assertRaisesRegex(AssertionError, "needs formatting"):
            self.buck("cpp", "ci", "--target", "root//app:app")
        reports = cpp("fmt")
        self.assertEqual(len(reports), 1)
        report = load(self.project / next(iter(reports.values())))["data"]
        self.assertEqual(report["status"], "failure")
        self.assertIn("needs formatting", report["message"])


if __name__ == "__main__":
    unittest.main()
