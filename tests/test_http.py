"""Exercise Buckmod and Buck2 external cells with a loopback registry."""

import functools
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUCK = Path(os.environ.get("BUCK2", ROOT / "buck2")).resolve()
NATIVE = os.environ.get("BUCKMOD_TEST_COMMANDS") == "1"
COMMANDS = """[commands]
mod.resolve = command buckmod//commands.bxl:resolve
mod.commands = command buckmod//commands.bxl:commands
mod.check = command buckmod//commands.bxl:check
mod.graph = command buckmod//commands.bxl:graph
mod.explain = command buckmod//commands.bxl:explain

[command_outputs]
mod.resolve = .buckconfig.d/modules.lock
"""


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "consumer"
        self.root.mkdir()
        self.site = Path(tmp.name) / "archives"
        self.site.mkdir()
        self.requests = []
        requests = self.requests

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                super().do_GET()

        self.http = ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Handler, directory=self.site)
        )
        self.addCleanup(self.http.server_close)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.shutdown)
        self.addCleanup(self.kill)

    def kill(self):
        if (self.root / ".buckconfig").is_file():
            self.buck("kill")

    def archive(self, name, files):
        path = self.site / f"{name}.tar.gz"
        with tarfile.open(path, "w:gz") as tar:
            for rel, text in files.items():
                info = tarfile.TarInfo(f"{name}-1/{rel}")
                data = text.encode()
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return {
            "url": f"http://127.0.0.1:{self.http.server_port}/{path.name}",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "strip_prefix": f"{name}-1",
        }

    def buck(self, *args, error=None, timeout=120):
        p = subprocess.run(
            [BUCK, *args],
            check=False,
            cwd=self.root,
            text=True,
            capture_output=True,
            timeout=timeout,
            env={**os.environ, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"},
        )
        if error:
            self.assertNotEqual(p.returncode, 0, args)
            self.assertIn(error, p.stderr, p.stderr)
        else:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def run_mod(self, *args, error=None):
        if NATIVE:
            return self.buck("mod", *args, error=error)
        p = subprocess.run(
            [ROOT / "buckmod", *args],
            check=False,
            cwd=self.root,
            text=True,
            timeout=90,
            env={
                **os.environ,
                "BUCK2": str(BUCK),
                "NO_PROXY": "127.0.0.1",
                "no_proxy": "127.0.0.1",
            },
            capture_output=True,
        )
        self.assertEqual([], list(self.root.glob(".buckmod-*")))
        if error:
            self.assertNotEqual(p.returncode, 0, args)
            self.assertIn(error, p.stderr, p.stderr)
        else:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def resolver(self):
        files = []
        for name in json.loads((ROOT / "bootstrap.json").read_text()):
            path = ROOT / name
            if path.is_dir():
                files.extend(sorted(p for p in path.rglob("*") if p.is_file()))
            else:
                files.append(path)
        return self.archive(
            "buckmod", {str(p.relative_to(ROOT)): p.read_text() for p in files}
        )

    def resolve(self):
        path = self.root / ".buckconfig.d/modules.lock"
        path.parent.mkdir(exist_ok=True)
        lock = self.buck("bxl", "buckmod//mod.bxl:resolve")
        path.write_text(lock)
        self.buck("bxl", "buckmod//mod.bxl:check")
        return lock

    def config(self, resolver, index, snapshot="registry"):
        catalog = self.archive(snapshot, {"index.json": json.dumps(index)})
        config = """[cells]
root = .
buckmod = tools/buckmod
registry = registry
prelude = prelude
toolchains = toolchains
none = none
[external_cells]
prelude = bundled
buckmod = archive
registry = archive
[cell_mappings]
buckmod = root,registry
prelude = toolchains,config=prelude,ovr_config=prelude,fbcode=none,fbcode_macros=none,fbsource=none,buck=none
[build]
execution_platforms = prelude//platforms:default
[parser]
target_platform_detector_spec = target://...->prelude//platforms:default
"""
        for name, pin in [("buckmod", resolver), ("registry", catalog)]:
            config += f"[external_cell_{name}]\n"
            config += "".join(f"{key} = {value}\n" for key, value in pin.items())
        return COMMANDS + config if NATIVE else config


class RegistryTest(Workspace):
    def test_workspace_as_library(self):
        resolver = self.resolver()
        own = self.archive("own", {"config.bzl": 'compiler = "own"\n'})
        other = self.archive("other", {"config.bzl": 'compiler = "consumer"\n'})
        tools = self.archive("tools", {"BUCK": 'filegroup(name="tool", srcs=[])'})
        base = {
            "cxx_rules@1": dict(own, toolchain="cxx"),
            "cxx_rules@2": dict(other, toolchain="cxx"),
            "devtools@1": dict(tools, dev_only=True),
        }
        manifest = """load("@buckmod//:defs.bzl", "module", "toolchain")
manifest = module("lib", toolchains=[toolchain("cxx_rules", "1")], dev_deps={"devtools":"1"})
"""
        files = {
            "MODULE.bzl": manifest,
            "PACKAGE": 'load("@toolchains//:config.bzl", "configure")\nconfigure()',
            "toolchains/config.bzl": """load("@cxx_rules//:config.bzl", _compiler = "compiler")
compiler = _compiler

def configure():
    if get_cell_name() == get_root_cell_name():
        if compiler != read_root_config("expected", "compiler"):
            fail("wrong root compiler")
""",
            "BUCK": """load("@toolchains//:config.bzl", "compiler")
filegroup(name=compiler, srcs=[], visibility=["PUBLIC"])""",
            **{
                f"{name}/BUCK": f'load("@{name}//:hidden.bzl", "value")'
                for name in ["registry", "buckmod", "cxx_rules", "devtools"]
            },
        }
        # Publish the same development checkout, including the original lock.
        consumer = self.root
        self.root = consumer.parent / "lib"
        self.root.mkdir()
        try:
            files[".buckconfig"] = (
                self.config(resolver, base, "private") + "[expected]\ncompiler = own\n"
            )
            for name, text in files.items():
                dest = self.root / name
                dest.parent.mkdir(exist_ok=True)
                dest.write_text(text)
            files[".buckconfig.d/modules.lock"] = self.resolve()
            self.buck("build", "//:own")
            self.buck("targets", "devtools//:tool")
        finally:
            self.kill()
            self.root = consumer
        library = self.archive("lib", files)
        index = base | {
            "lib@1": dict(library, platform=["toolchains"], dev_deps={"devtools": "1"})
        }
        config = self.config(resolver, index) + "[expected]\ncompiler = consumer\n"
        (self.root / ".buckconfig").write_text(config)
        (self.root / "toolchains").mkdir()
        for name in ["toolchains/config.bzl", "PACKAGE"]:
            (self.root / name).write_text(files[name])
        root = self.root / "MODULE.bzl"
        root.write_text(
            manifest.replace('"lib"', '"app"')
            .replace('"1")', '"2")')
            .replace('dev_deps={"devtools":"1"}', 'deps={"lib":"1"}')
        )
        (self.root / "BUCK").write_text(
            'filegroup(name="app", srcs=["lib//:consumer"])'
        )
        self.requests.clear()
        lock = self.resolve()
        self.assertNotIn("devtools", lock)
        self.assertNotIn(own["sha256"], lock)
        self.assertIn("lib = toolchains\n", lock)
        self.assertIn("toolchains = cxx_rules,prelude,root", lock)
        # Platform resolution may load the root PACKAGE before the first build.
        self.assertNotIn("/lib.tar.gz", self.requests)
        self.buck("build", "//:app")
        self.assertCountEqual(
            self.requests,
            ["/buckmod.tar.gz", "/registry.tar.gz", "/other.tar.gz", "/lib.tar.gz"],
        )
        for name in ["registry", "buckmod", "cxx_rules", "devtools"]:
            self.buck("targets", f"lib//{name}:", error="unknown cell alias")
        self.assertIn(
            "root toolchain: cxx",
            self.buck("bxl", "buckmod//mod.bxl:explain", "--", "--name", "cxx_rules"),
        )
        # Only BXL evaluates the root declaration and enforces the lock.
        root.write_text(root.read_text().replace('"app"', '"renamed"'))
        self.buck("build", "//:app")
        self.buck("bxl", "buckmod//mod.bxl:check", error="[buckmod] inputs")
        self.assertNotEqual(lock, self.resolve())
        path = self.root / ".buckconfig.d/modules.lock"
        path.write_text(path.read_text().replace("profiles = []", "profiles = {}"))
        self.buck(
            "bxl", "buckmod//mod.bxl:check", error="[buckmod_toolchain_cxx] profiles"
        )
        self.resolve()
        self.buck(
            "bxl",
            "buckmod//mod.bxl:check",
            "-c",
            'buckmod_toolchain_cxx.artifacts={"extra":{}}',
            error="[buckmod_toolchain_cxx] artifacts",
        )

    def test_archive_consumer(self):
        resolver = self.resolver()
        library = self.archive(
            "library",
            {
                "BUCK": 'load("@hook//:defs.bzl", "data")\ndata()',
                ".buckconfig": "[cell_aliases]\nback = other\n",
                "hidden/BUCK": 'load("@other//:defs.bzl", "data")',
                "alias/BUCK": 'filegroup(name="bad", srcs=["back//:data"])',
                "raw/BUCK": 'filegroup(name="bad", srcs=["adapter//:data"])',
                "input.txt": "hello",
            },
        )
        adapter = self.archive(
            "adapter",
            {
                "defs.bzl": 'def data():\n    native.filegroup(name="data", srcs=glob(["*.txt"]), visibility=["PUBLIC"])\n',
                "BUCK": 'filegroup(name="data", srcs=[], visibility=["PUBLIC"])',
            },
        )
        other = self.archive(
            "other",
            {
                "defs.bzl": "data = 1",
                "BUCK": 'filegroup(name="data", srcs=[], visibility=["PUBLIC"])',
            },
        )
        index = {
            "library@1": dict(
                library, use_repo={"hooks": ["adapter"]}, rename={"adapter": "hook"}
            ),
            "adapter@1": adapter,
            "other@1": other,
        }
        config = self.config(resolver, index)
        (self.root / ".buckconfig").write_text(config)
        (
            self.root / "MODULE.bzl"
        ).write_text("""load("@buckmod//:defs.bzl", "module", "extension")

def _hooks(ctx):
    return {"adapter": "1", "other": "1"}

manifest = module(
    "demo",
    deps = {"library": "1"},
    extensions = {"hooks": extension(version="1", implementation=_hooks)},
)
""")
        (self.root / "BUCK").write_text('filegroup(name="app",srcs=["library//:data"])')
        (self.root / "hidden").mkdir()
        (self.root / "hidden/BUCK").write_text(
            'filegroup(name="bad",srcs=["adapter//:data"])'
        )
        path = self.root / ".buckconfig.d/modules.lock"
        lock = self.resolve()
        self.assertEqual(lock, self.buck("bxl", "buckmod//mod.bxl:resolve"))
        self.assertCountEqual(self.requests, ["/registry.tar.gz", "/buckmod.tar.gz"])
        self.buck("build", "//:app")
        self.assertCountEqual(
            self.requests,
            [
                "/registry.tar.gz",
                "/buckmod.tar.gz",
                "/library.tar.gz",
                "/adapter.tar.gz",
            ],
        )
        self.buck("targets", "adapter//:data")
        self.buck(
            "build", "adapter//:data", "--target-platforms=prelude//platforms:default"
        )
        self.buck("uquery", "adapter//:data")
        self.buck("audit", "cell", "adapter")
        self.assertNotIn("adapter:", self.buck("audit", "cell", "--aliases"))
        for target in [
            "//hidden:",
            "library//hidden:",
            "library//alias:",
            "library//raw:",
        ]:
            self.buck("targets", target, error="unknown cell alias")
        self.assertNotIn("/other.tar.gz", self.requests)
        self.assertIn(
            "adapter//:data",
            self.buck(
                "cquery",
                "adapter//:data",
                "--target-platforms=prelude//platforms:default",
            ),
        )
        self.assertIn(
            "adapter",
            self.buck("bxl", "buckmod//mod.bxl:explain", "--", "--name", "adapter"),
        )
        path.write_text(lock.replace("library = hook=adapter\n", ""))
        self.buck("build", "//:app", error="unknown cell alias")
        self.buck("bxl", "buckmod//mod.bxl:check", error="[cell_mappings] library")
        path.write_text(lock.replace(other["sha256"], "0" * 64))
        self.buck("targets", "other//:data", error="0" * 64)
        path.write_text(lock)
        self.buck("targets", "other//:data")
        count = len(self.requests)
        self.http.shutdown()
        self.buck("build", "//:app")
        self.assertEqual(len(self.requests), count)


if __name__ == "__main__":
    unittest.main()
