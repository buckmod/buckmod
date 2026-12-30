"""Exercise file and effective-configuration checks on the same Buck2 daemon."""

import json

from test_http import ROOT, Workspace


class LockTest(Workspace):
    def project(self, declaration, index):
        self.lock = self.root / ".buckconfig.d/modules.lock"
        self.manifest = self.root / "MODULE.bzl"
        self.manifest.write_text(declaration)
        (self.root / "BUCK").touch()
        (self.root / ".buckconfig").write_text(self.config(index))

    def check(self, *args, error=None):
        result = self.buck("bxl", "buckmod//mod.bxl:check", *args, error=error)
        if error:
            self.assertNotIn("Module lock matches", result)
        else:
            self.assertIn("Module lock matches", result)

    def test_public_release_records(self):
        pin = {"git": "https://example.org/library.git", "commit": "a" * 40}
        for case in json.loads((ROOT / "tests/metadata.json").read_bytes()):
            with self.subTest(case["name"]):
                self.project(
                    'module("app", deps={"thing":"org/thing@1"})\n',
                    {"org/thing@1": pin | case["entry"], "other/codec@1": pin},
                )
                self.lock.unlink(missing_ok=True)
                if case["valid"]:
                    self.resolve()
                else:
                    self.run_mod("resolve", "--records", "records.json", error="org/thing")
                    self.assertFalse(self.lock.exists())

    def test_exact_file(self):
        self.project('module("app")\n', {})
        self.check(error="Missing .buckconfig.d/modules.lock")
        original = self.resolve()
        self.assertNotIn("[cells]", original)
        for extra in [
            "[cells]\nstray = extra\n",
            "[cell_mappings]\nstray = prelude\n",
            "[buckmod_versions]\nobsolete = 1\n",
            "[buckmod_toolchain_cxx]\nmodule = old\n",
            "[external_cell_unused]\nobject_format = sha256\n",
            "[buckmod]\nmodules = -\n",
            "# only a comment\n",
        ]:
            with self.subTest(extra=extra):
                self.lock.write_text(original + extra)
                self.check(error="differs from :resolve at line")
                self.assertEqual(self.lock.read_text(), original + extra)
        self.lock.write_text(original.rstrip("\n"))
        self.check("--materializations=none", error="differs from :resolve at line")
        self.lock.write_text(original)
        self.check()
        self.assertEqual(self.buck("bxl", "buckmod//mod.bxl:resolve"), original)
        (self.root / "BUCK").unlink()
        self.check()
        self.assertEqual(self.buck("bxl", "buckmod//mod.bxl:resolve"), original)

    def test_removing_a_dependency(self):
        self.project(
            'module("app", dev_deps={"tools": "1"})\n',
            {"tools@1": self.archive("tools", {"BUCK": ""})},
        )
        old = self.resolve()
        self.manifest.write_text(
            self.manifest.read_text().replace(', dev_deps={"tools": "1"}', "")
        )
        self.check(error="[buckmod] inputs")
        new = self.buck("bxl", "buckmod//mod.bxl:resolve")
        overlay = self.root / "replacement"
        overlay.write_text(new)
        self.check("--config-file", str(overlay), error="Unexpected Buckmod cell tools")
        self.assertEqual(self.lock.read_text(), old)
        overlay.replace(self.lock)
        self.check()
        self.buck("targets", "tools//:", error="unknown cell alias")
        self.assertNotIn("/tools.tar.gz", self.requests)

    def test_effective_config_and_local_override(self):
        self.project(
            'module("app", deps={"lib":"1"}, overrides={"lib":{"checkout":"src/lib"}})\n',
            {"lib@1": {}},
        )
        original = self.resolve()
        local = self.root / ".buckconfig.local"
        local.write_text("[cells]\nextra = other\n")
        self.check()
        self.check("-c", "cell_mappings.lib=prelude", error="[cell_mappings] lib")
        self.check(
            "-c", "buck2.strict_cell_mappings=false", error="strict_cell_mappings"
        )
        local.write_text("[cells]\nlib = elsewhere\n")
        self.check(error="[cells] lib")
        local.write_text(
            "[external_cells]\nlib = archive\n[external_cell_lib]\n"
            "url = https://example.org/replacement.tar\nsha256 = " + "f" * 64 + "\n"
        )
        self.check(error="Expected a local cell")
        local.unlink()
        self.lock.write_text(original.replace("lib = 1\n", "lib = 2\n"))
        self.check(
            "-c", "buckmod_versions.lib=1", error="differs from :resolve at line"
        )
        self.lock.unlink()
        overlay = self.root / "replacement"
        overlay.write_text(original)
        self.check(
            "--config-file", str(overlay), error="Missing .buckconfig.d/modules.lock"
        )
        self.assertEqual(self.resolve(), original)

    def test_external_settings(self):
        self.project(
            'module("app", deps={"archive":"1", "repo":"1", "sha256repo":"1"})\n',
            {
                "archive@1": {"url": "https://example.org/lib.tar", "sha256": "a" * 64},
                "repo@1": {"git": "https://example.org/repo.git", "commit": "b" * 40},
                "sha256repo@1": {
                    "git": "https://example.org/repo.git",
                    "commit": "c" * 64,
                },
            },
        )
        lock = self.resolve()
        self.assertIn("object_format = sha256", lock)
        for cell, key, value in [
            ("archive", "strip_prefix", "unexpected"),
            ("archive", "sha256", "d" * 64),
            ("repo", "object_format", "sha1"),
            ("sha256repo", "commit_hash", "e" * 64),
        ]:
            section = "external_cell_" + cell
            with self.subTest(cell=cell, key=key):
                self.check("-c", f"{section}.{key}={value}", error=f"[{section}] {key}")
        self.check()

    def test_no_implicit_owner(self):
        self.project('module("app", deps={"lib":"1"})\n', {})
        with (self.root / ".buckconfig").open("a") as config:
            config.write("\n[buckmod]\nowner = org\n")
        (self.root / "records.json").write_text(json.dumps({"org/lib@1": {}}))
        self.run_mod("resolve", "--records", "records.json", error="app requires lib@1")

    def test_single_pass_import(self):
        self.project(
            'module("app", deps={"api":"org/api@1"}, overrides={"org/base":"2"})\n',
            {},
        )
        records = self.root / "records.json"

        release = {"url": "https://example.org/a", "sha256": "a" * 64}
        rows = {"org/api@1": dict(release, deps={"base": "org/base@1"})}
        rows["org/base@2"] = release
        records.write_text(json.dumps(rows))
        self.run_mod(
            "resolve", "--records", "records.json", error="Incomplete public closure"
        )
        self.assertFalse(self.lock.exists())
        rows["org/base@1"] = release
        records.write_text(json.dumps(rows))
        self.resolve()
        self.assertIn("org/base@1", self.lock.read_text().splitlines()[1])
        self.assertIn("org/base@2", self.lock.read_text().splitlines()[2])

    def test_development_alias_is_private(self):
        entry = {"url": "https://example.org/tool.tar", "sha256": "c" * 64}
        self.project(
            'module("lib", dev_deps={"runner":"org/tool@1"})\n',
            {"org/tool@1": entry},
        )
        data = self.resolve()
        self.assertNotIn("runner", data.splitlines()[1])
        self.manifest.write_text(
            self.manifest.read_text().replace("runner", "test_tool")
        )
        self.assertEqual(self.resolve().splitlines()[1], data.splitlines()[1])
        lib = self.root / "vendor/lib/.buckconfig.d"
        lib.mkdir(parents=True)
        (lib / "modules.lock").write_text(data)
        self.manifest.write_text(
            'module("app", deps={"api":local("vendor/lib", package="lib")})\n'
        )
        self.run_mod("resolve")
        self.check()
        self.assertNotIn("org/tool", self.lock.read_text())

    def test_catalog_depth_and_pruning(self):
        release = {"url": "https://example.org/module.tar", "sha256": "b" * 64}
        index = {"org/p11@1": release}
        for i in reversed(range(11)):
            index[f"org/p{i}@1"] = dict(release, deps={"next": f"org/p{i + 1}@1"})
        self.project('module("app", deps={"first":"org/p0@1"})\n', index)
        self.assertIn("org/p11@1", self.resolve())
        self.manifest.write_text(self.manifest.read_text().replace("p0@", "p1@"))
        index["org/p0@1"] = dict(release, sha256="a" * 64)
        (self.root / "records.json").write_text(json.dumps(index))
        self.assertNotIn("org/p0@1", self.resolve())

    def test_import_and_replay(self):
        release = {"url": "https://example.org/library.tar", "sha256": "a" * 64}
        self.project(
            'module("app", deps={"api":"org/api@1"}, dev_deps={"tool":"1"})\n',
            {"org/api@1": release, "tool@1": release},
        )
        original = self.resolve()
        self.assertNotIn("\nformat =", original)
        public, private = original.splitlines()[1:3]
        self.assertIn("org/api@1", public)
        self.assertNotIn("tool@1", public)
        self.assertIn("tool@1", private)
        self.assertNotIn("org/api@1", private)
        records = self.root / "records.json"
        records.write_text(json.dumps({"extra@1": release}))
        self.assertEqual(self.resolve(), original)
        records.write_text(json.dumps({"org/api@1": dict(release, sha256="b" * 64)}))
        self.run_mod("resolve", "--records", "records.json", error="Contradictory")
        self.run_mod(
            "resolve", "--records", "../records.json", error="project-relative"
        )
        self.assertEqual(self.lock.read_text(), original)
        records.unlink()
        self.run_mod("resolve")
        self.check()
        self.assertEqual(self.lock.read_text(), original)
        self.lock.write_text(original.replace(private, "# buckmod.records {}"))
        self.check(error="requires tool@1")
        self.lock.write_text(
            original.replace(private, private.replace("a" * 64, "b" * 64))
        )
        self.check(error="[buckmod] inputs")

    def test_public_dependency_shared_with_development_tools(self):
        release = {"url": "https://example.org/library.tar", "sha256": "c" * 64}
        self.project(
            'module("app", deps={"api":"org/api@1"}, dev_deps={"test":"org/tool@1"})\n',
            {
                "org/api@1": dict(release, deps={"runner": "org/tool@1"}),
                "org/tool@1": release,
            },
        )
        public, private = self.resolve().splitlines()[1:3]
        package = json.loads(public.removeprefix("# buckmod.package "))
        self.assertEqual(package["public"]["deps"], {"api": "org/api@1"})
        self.assertEqual(package["registry"]["org/tool@1"], release)
        self.assertEqual(private, "# buckmod.records {}")
        self.check()

    def test_diamond_update(self):
        def pair(version):
            return {
                f"{k}@{version}": {"deps": {"common": version}}
                for k in ("left", "right")
            } | {f"common@{version}": {}}

        self.project(
            'module("app", deps={"left":"1", "right":"1"}, '
            'overrides={"left":{"checkout":"l"}, "right":{"checkout":"r"}, "common":{"checkout":"c"}})\n',
            pair("1"),
        )
        original = self.resolve()
        (self.root / "records.json").write_text(json.dumps(pair("2")))
        self.manifest.write_text(
            self.manifest.read_text().replace('"left":"1"', '"left":"2"')
        )
        self.run_mod("resolve", "--records", "records.json", error="Version conflict")
        self.assertEqual(self.lock.read_text(), original)
        self.manifest.write_text(
            self.manifest.read_text().replace('"right":"1"', '"right":"2"')
        )
        updated = self.resolve()
        self.assertNotIn("common@1", updated)
        self.assertIn("common@2", updated)
        self.run_mod("check")
