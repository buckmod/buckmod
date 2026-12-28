"""Build a C++ module first as a workspace and then as a registry dependency."""

import configparser
import json
import os
import platform
import shutil
import unittest
from pathlib import Path

from test_http import COMMANDS, NATIVE, ROOT, Workspace


def tree(directory):
    return {
        str(p.relative_to(directory)): p.read_text()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
        and not {
            ".git",
            "buck-out",
            "__pycache__",
            ".ruff_cache",
            ".buckconfig.local",
        }.intersection(p.relative_to(directory).parts)
    }


@unittest.skipUnless(
    os.getenv("BUCKMOD_SOURCES"),
    "set BUCKMOD_SOURCES to the package checkout directory",
)
class CppWorkspace(Workspace):
    def setUp(self):
        super().setUp()
        self.packages = Path(os.environ["BUCKMOD_SOURCES"]).resolve()
        self.example = self.packages / "buck2-cpp-starter"

    def rules(self, name, path, **fields):
        return dict(
            self.archive(name, tree(path)), platform=["prelude", "toolchains"], **fields
        )

    def project(
        self, resolver, index, name, compiler, deps, dev_deps, release=None, source=None
    ):
        config = self.config(resolver, index, name + "-index")
        if NATIVE:
            config += (
                "[commands]\ncpp.compdb = cpp_devtools//ide.bxl:compdb\n"
                "cpp.check = cpp_devtools//check.bxl:all\n"
            )
        patterns = " ".join(
            f"target:{cell}//...->//buck/config:default"
            for cell in ("", "prelude", "rules_cppm", "toolchains")
        )
        config = config.replace("target://...->prelude//platforms:default", patterns)
        config = config.replace(
            "toolchains = toolchains", "toolchains = buck/toolchains"
        )
        imports = 'load("@buckmod//:defs.bzl", "module", "toolchain", "archive")'
        registration = 'toolchain("rules_cpp_toolchain", "0.1.1")'
        if release:
            host = platform.machine() + "-unknown-linux-gnu"
            imports += '\nload("@buckmod//extensions:clangup.bzl", "clangup")'
            registration = (
                f'clangup(rules="0.1.1", compiler="{release}", host="{host}")'
            )
        overrides = f'{{"calc": archive(**{source!r})}}' if source else "{}"
        files = {
            "BUCK": (self.example / "BUCK").read_text(),
            ".buckconfig": config + f"[rules_cppm]\ncompiler = {compiler}\n",
            "MODULE.bzl": f'''{imports}
manifest = module("{name}", deps={deps!r}, dev_deps={dev_deps!r},
                  platform=["prelude", "toolchains"], overrides={overrides},
                  toolchains=[{registration}])
''',
            "PACKAGE": (self.example / "PACKAGE").read_text(),
            ".clang-tidy": (self.example / ".clang-tidy").read_text(),
            ".clang-format": (self.example / ".clang-format").read_text(),
        }
        for path in [
            "buck/config",
            "buck/toolchains",
            "math" if name == "calc" else "app",
        ]:
            files.update(
                {f"{path}/{k}": v for k, v in tree(self.example / path).items()}
            )
        if name == "calc" and "mtest" in dev_deps:
            fixture = ROOT / "tests/fixtures/inline"
            files.update({"math/" + k: v for k, v in tree(fixture).items()})
            files["math/test.cc"] = (self.example / "app/main.cc").read_text()
        if name == "app":
            files["app/BUCK"] = files["app/BUCK"].replace(
                "//math:math", "calc//math:math"
            )
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        if source or NATIVE:
            if source and NATIVE:
                self.buck("cpp", "compdb", "--help", error="unknown cell alias")
            self.run_mod("resolve")
            self.run_mod("check")
            files[".buckconfig.d/modules.lock"] = (
                self.root / ".buckconfig.d/modules.lock"
            ).read_text()
        else:
            files[".buckconfig.d/modules.lock"] = self.resolve()
        return files

    def test_registry_free(self):
        shutil.copytree(
            self.example,
            self.root,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                ".git",
                ".github",
                "buck-out",
                ".buckconfig.*",
                ".buck2-commands",
                ".buckmod",
            ),
        )

        rules = self.archive("rules", tree(self.packages / "rules_cppm"))
        checks = self.archive("devtools", tree(self.packages / "cpp_devtools"))
        for name, data in tree(self.packages / "rules_cpp_toolchain").items():
            file = self.root / "compiler" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(data)
        cfg = self.root / ".buckconfig.d"
        cfg.mkdir()
        (cfg / "buckmod").write_text(
            "[external_cells]\nbuckmod = archive\n\n"
            "[cell_mappings]\nbuckmod = root\n\n"
            "[external_cell_buckmod]\n"
            + "".join(f"{k} = {v}\n" for k, v in self.resolver().items())
        )
        (
            self.root / "MODULE.bzl"
        ).write_text(f"""load("@buckmod//:defs.bzl", "archive", "local", "module", "toolchain")
manifest = module(
    "demo",
    commands = {{
        "cpp_devtools": {{"cpp.compdb": "ide.bxl:compdb"}},
        "cxx_rules": {{"cpp.explain": "explain.bxl:explain"}},
    }},
    deps = {{"rules_cppm": archive(**{rules!r})}},
    dev_deps = {{"cpp_devtools": archive(**{checks!r})}},
    toolchains = [toolchain("rules_cpp_toolchain", local("compiler"))],
)
""")
        config = self.root / ".buckconfig"
        config.write_text(config.read_text().partition("[commands]")[0] + COMMANDS)
        (cfg / "buckmod-commands").write_text(self.run_mod("commands"))
        self.run_mod("resolve")
        self.run_mod("check")
        settings = configparser.ConfigParser(interpolation=None)
        settings.read(
            [self.root / ".buckconfig", cfg / "buckmod", cfg / "modules.lock"]
        )
        self.assertNotIn("registry", settings["cells"])
        self.assertEqual(settings["cell_mappings"]["buckmod"], "root")
        self.assertNotIn("/registry.tar.gz", self.requests)
        self.kill()
        self.buck("run", "//app:app")
        if NATIVE:
            db = self.buck("cpp", "compdb", "--target", "root//app:app")
            self.assertTrue((self.root / json.loads(db)["path"]).is_file())
        self.buck("run", "//app:app", "-c", "rules_cppm.compiler=gcc")
        if NATIVE:
            root = self.root / "MODULE.bzl"
            implementation = self.root / "compiler/MODULE.bzl"
            originals = {p: p.read_text() for p in (root, implementation)}
            for p, content in originals.items():
                p.write_text(
                    content.replace('"rules_cpp_toolchain"', '"alternate_compiler"')
                )
            self.run_mod("resolve")
            self.run_mod("check")
            self.buck("run", "//app:app")
            self.buck("cpp", "explain", "--target", "root//app:app")
            for p, content in originals.items():
                p.write_text(content)
            self.run_mod("resolve")
            self.run_mod("check")

        if path := os.getenv("BUCKMOD_TEST_RELEASES"):
            shutil.copyfile(path, self.root / "releases.json")
            manifest = self.root / "MODULE.bzl"
            manifest.write_text(
                'load("//:releases.json", releases = "value")\n'
                'load("@buckmod//extensions:clangup.bzl", "clangup", "sdk")\n'
                + manifest.read_text().replace(
                    'toolchain("rules_cpp_toolchain", local("compiler"))',
                    'clangup(rules=local("compiler"), releases=releases, compiler="clang@23.1.8-1", '
                    'host="x86_64-unknown-linux-gnu", runtime="libcxx@23.1.8-1", '
                    'targets={"host": sdk("x86_64-unknown-linux-gnu", "el7@2026.12.1-1")})',
                )
            )
            (self.root / "app/main.cc").write_text(
                "import std;\nimport math;\nint main() {return std::abs(square(-7)) != 49;}\n"
            )
            self.run_mod("resolve")
            self.run_mod("check")
            self.assertIn(
                "el7@2026.12.1-1", self.run_mod("explain", "rules_cpp_toolchain")
            )
            self.buck("run", "//app:app", timeout=600)

    def test_consumer(self):
        self.consume()

    def test_source_consumer(self):
        self.consume(direct=True)

    def test_inline_tests(self):
        fixture = os.getenv("BUCKMOD_MTEST", ROOT / "tests/fixtures/unit")
        self.consume(Path(fixture).resolve())

    def consume(self, mtest=None, direct=False):
        packages = self.packages
        resolver = self.resolver()
        rules = {"rules_cppm": "0.9.2"}
        index = {
            "rules_cppm@0.9.2": self.rules("rules", packages / "rules_cppm"),
            "rules_cpp_toolchain@0.1.1": self.rules(
                "compiler",
                packages / "rules_cpp_toolchain",
                deps=rules,
                toolchain="cxx",
            ),
            "cpp_devtools@0.1.1": self.rules(
                "checks", packages / "cpp_devtools", dev_only=True, deps=rules
            ),
        }
        dev_deps = {}
        if mtest:
            sources = {"BUCK": (mtest / "TARGETS").read_text()}
            for directory in ("src", "include"):
                sources.update(
                    {f"{directory}/{k}": v for k, v in tree(mtest / directory).items()}
                )
            index["mtest@1"] = dict(
                self.archive("unit", sources),
                platform=["prelude", "toolchains"],
                deps=rules,
                dev_only=True,
            )
            dev_deps = {"mtest": "1"}
        consumer = self.root
        self.root = consumer.parent / "standalone"
        self.root.mkdir()
        try:
            files = self.project(resolver, index, "calc", "gcc", rules, dev_deps)
            if mtest:
                self.buck("test", "//math:unit", "//math:integration", "-m", "debug")
                self.assertIn(
                    "multiply opposite signs",
                    self.buck("run", "//math:unit", "--", "--list"),
                )
                self.buck("test", "//math:integration", "-m", "release")
            else:
                self.buck("build", "//math:math")
        finally:
            self.kill()
            self.root = consumer
        archive = self.archive("calc", files)
        if not direct:
            index["calc@1"] = dict(
                archive, platform=["prelude", "toolchains"], deps=rules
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
            {"cpp_devtools": "0.1.1"},
            release=release,
            source=archive if direct else None,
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
        if NATIVE:
            self.assertNotIn("/checks.tar.gz", self.requests)
            self.buck("cpp", "compdb", "--help")
            self.assertIn("/checks.tar.gz", self.requests)
            reports = self.buck("cpp", "check", *args[1:])
        else:
            reports = self.buck("bxl", "cpp_devtools//check.bxl:all", *args)
        for rel in json.loads(reports).values():
            data = json.loads((self.root / rel).read_text())["data"]
            self.assertEqual(data["status"], "success", data["message"])
        db = self.buck("bxl", "cpp_devtools//ide.bxl:compdb", *args)
        if NATIVE:
            self.assertEqual(db, self.buck("cpp", "compdb", *args[1:]))
        entries = json.loads((self.root / json.loads(db)["path"]).read_text())
        impl = next(e for e in entries if e["file"].endswith("square.cc"))
        self.assertNotIn("ENABLE_TEST", str(impl))
        self.assertIn("clang", str(impl))
        if release:
            self.assertIn("cxx_compiler", str(impl))
        raw = self.buck(
            "bxl", "cpp_devtools//ide.bxl:compdb", *args, "--source-only", "true"
        )
        sources = json.loads((self.root / json.loads(raw)["path"]).read_text())
        # The selected compiler may also supply standard library module sources.
        full = {row["file"] for row in entries}
        self.assertTrue(
            {"main.cc", "math.cppm", "square.cc"} <= {Path(f).name for f in full}
        )
        self.assertLessEqual(full, {row["file"] for row in sources})
        for row in sources:
            self.assertNotIn("-fmodule-file=", str(row["arguments"]))
        if NATIVE and direct:
            for mode in ("debug", "release"):
                result = self.buck(
                    "cpp", "compdb", "-m", mode, *args[1:], "--source-only", "true"
                )
                rows = json.loads((self.root / json.loads(result)["path"]).read_text())
                row = next(r for r in rows if r["file"].endswith("square.cc"))
                self.assertEqual("-DNDEBUG" in str(row["arguments"]), mode == "release")
        self.assertNotIn("/unit.tar.gz", self.requests)


if __name__ == "__main__":
    unittest.main()
