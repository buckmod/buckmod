"""Build a C++ module first as a workspace and then as a registry dependency."""

import json
import os
import platform
import shutil
import subprocess
import unittest
from pathlib import Path

from test_http import BUCK, ROOT, Workspace


def tree(directory):
    return {
        str(p.relative_to(directory)): p.read_text()
        for p in sorted(directory.rglob("*"))
        if p.is_file() and "__pycache__" not in p.parts
    }


class CppWorkspace(Workspace):
    def rules(self, name, path, **fields):
        return dict(
            self.archive(name, tree(path)), platform=["prelude", "toolchains"], **fields
        )

    def project(self, resolver, index, name, compiler, deps, dev_deps, release=None):
        config = self.config(resolver, index, name + "-index")
        patterns = " ".join(
            f"target:{cell}//...->//buck/config:default"
            for cell in ("", "prelude", "rules_cppm", "toolchains")
        )
        config = config.replace("target://...->prelude//platforms:default", patterns)
        config = config.replace(
            "toolchains = toolchains", "toolchains = buck/toolchains"
        )
        files = {
            ".buckconfig": config + f"[rules_cppm]\ncompiler = {compiler}\n",
            "MODULE.bzl": f'''load("@buckmod//:defs.bzl", "module", "toolchain")
manifest = module("{name}", deps={deps!r}, dev_deps={dev_deps!r},
                  toolchains=[toolchain("rules_cpp_toolchain", "1")])
''',
            "PACKAGE": (self.starter / "PACKAGE").read_text(),
            ".clang-tidy": (self.starter / ".clang-tidy").read_text(),
            ".clang-format": (self.starter / ".clang-format").read_text(),
        }
        if release:
            host = platform.machine() + "-unknown-linux-gnu"
            files["MODULE.bzl"] = f'''load("@buckmod//:defs.bzl", "module")
load("@buckmod//extensions:clangup.bzl", "clangup")
manifest = module("{name}", deps={deps!r}, dev_deps={dev_deps!r},
                  toolchains=[clangup(rules="1", compiler="{release}", host="{host}")])
'''
        for path in [
            "buck/config",
            "buck/platforms",
            "buck/toolchains",
            "math" if name == "calc" else "app",
        ]:
            files.update(
                {f"{path}/{k}": v for k, v in tree(self.starter / path).items()}
            )
        if name == "calc" and "mtest" in dev_deps:
            files["buck/testing.bzl"] = (self.starter / "buck/testing.bzl").read_text()
        if name == "app":
            files["app/BUCK"] = files["app/BUCK"].replace(
                "//math:math", "calc//math:math"
            )
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        files[".buckconfig.d/modules.lock"] = self.resolve()
        return files

    @unittest.skipUnless(
        os.getenv("BUCKMOD_SOURCES"),
        "set BUCKMOD_SOURCES to the package checkout directory",
    )
    def test_consumer(self):
        packages = Path(os.environ["BUCKMOD_SOURCES"]).resolve()
        self.starter = packages / "buckmod-registry/examples/cpp"
        self.consume(packages)

    @unittest.skipUnless(
        os.getenv("TINE_ROOT"), "set TINE_ROOT for the frozen starter fixture"
    )
    def test_inline_tests(self):
        self.starter = Path(os.environ["TINE_ROOT"]).resolve() / "starter/common"
        self.consume(
            Path(os.environ.get("BUCKMOD_SOURCES", ROOT.parent)).resolve(), inline=True
        )

    def consume(self, packages, *, inline=False):
        resolver = self.resolver()
        rules = {"rules_cppm": "0.8.0"}
        index = {
            "rules_cppm@0.8.0": self.rules("rules", packages / "rules_cppm/rules"),
            "rules_cpp_toolchain@1": self.rules(
                "compiler",
                packages / "rules_cpp_toolchain/rules",
                deps=rules,
                toolchain="cxx",
            ),
            "cpp_devtools@1": self.rules(
                "checks", packages / "cpp_devtools/bxl", dev_only=True, deps=rules
            ),
        }
        dev_deps = {}
        if inline:
            index["mtest@1"] = self.rules(
                "unit", self.starter / "vendor/mtest", deps=rules
            )
            index["gtest@1"] = self.rules("google", self.starter / "vendor/gtest")
            dev_deps = {"mtest": "1", "gtest": "1"}
        consumer = self.root
        self.root = consumer.parent / "standalone"
        self.root.mkdir()
        try:
            files = self.project(resolver, index, "calc", "gcc", rules, dev_deps)
            if inline:
                self.buck("test", "//math:unit")
                self.assertIn("root//math:integration", self.buck("targets", "//math:"))
            else:
                self.buck("build", "//math:math")
        finally:
            self.kill()
            self.root = consumer
        index["calc@1"] = dict(
            self.archive("calc", files), platform=["prelude", "toolchains"], deps=rules
        )
        release = None
        if path := os.getenv("BUCKMOD_CLANG_INDEX"):
            records = json.loads(Path(path).read_text())
            (release,) = records.keys()
            self.assertTrue(release.startswith("clang@"))
            index.update(records)
        self.project(
            resolver,
            index,
            "app",
            "clang",
            rules | {"calc": "1"},
            {"cpp_devtools": "1"},
            release=release,
        )
        # Ordinary builds start with only the committed files and the lock.
        self.kill()
        self.root = consumer.parent / "checkout"
        shutil.copytree(consumer, self.root, ignore=shutil.ignore_patterns("buck-out"))
        self.requests.clear()
        self.assertEqual(self.buck("targets", "calc//math:").strip(), "calc//math:math")
        self.buck("run", "//app:app", timeout=1800 if release else 120)
        self.assertEqual(self.buck("targets", "calc//...").strip(), "calc//math:math")
        self.assertCountEqual(
            self.requests, ["/calc.tar.gz", "/compiler.tar.gz", "/rules.tar.gz"]
        )
        args = ("--", "--target", "root//app:app")
        reports = self.buck("bxl", "cpp_devtools//check.bxl:all", *args)
        for rel in json.loads(reports).values():
            data = json.loads((self.root / rel).read_text())["data"]
            self.assertEqual(data["status"], "success", data["message"])
        db = self.buck("bxl", "cpp_devtools//ide.bxl:compdb", *args)
        entries = json.loads((self.root / json.loads(db)["path"]).read_text())
        impl = next(e for e in entries if e["file"].endswith("square.cc"))
        self.assertNotIn("ENABLE_TEST", str(impl))
        self.assertIn("clang", str(impl))
        if release:
            self.assertIn("cxx_compiler", str(impl))
        if inline and os.getenv("TINE_BIN"):
            subprocess.run(
                [os.environ["TINE_BIN"], "compdb", "//app:app", "--source-only"],
                cwd=self.root,
                env={**os.environ, "BUCK2": str(BUCK)},
                check=True,
                timeout=60,
            )
        self.assertNotIn("/unit.tar.gz", self.requests)
        self.assertNotIn("/google.tar.gz", self.requests)


if __name__ == "__main__":
    unittest.main()
