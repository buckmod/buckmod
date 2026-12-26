"""Exercise file and effective-configuration checks on the same Buck2 daemon."""

from test_http import Workspace


class LockTest(Workspace):
    def project(self, declaration, index):
        self.lock = self.root / ".buckconfig.d/modules.lock"
        self.manifest = self.root / "MODULE.bzl"
        self.manifest.write_text(
            'load("@buckmod//:defs.bzl", "module", "extension")\n' + declaration
        )
        (self.root / "BUCK").touch()
        (self.root / ".buckconfig").write_text(self.config(self.resolver(), index))

    def check(self, *args, error=None):
        result = self.buck("bxl", "buckmod//mod.bxl:check", *args, error=error)
        if error:
            self.assertNotIn("Module lock matches", result)
        else:
            self.assertIn("Module lock matches", result)

    def test_exact_file(self):
        self.project('manifest = module("app")\n', {})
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
        self.check(error="no buildfile")
        self.assertEqual(self.buck("bxl", "buckmod//mod.bxl:resolve"), original)

    def test_removing_a_dependency(self):
        self.project(
            'manifest = module("app", dev_deps={"tools": "1"})\n',
            {"tools@1": dict(self.archive("tools", {"BUCK": ""}), dev_only=True)},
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
            'manifest = module("app", deps={"lib":"1"}, local_paths={"lib":"src/lib"})\n',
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
            'manifest = module("app", deps={"archive":"1", "repo":"1", "sha256repo":"1"})\n',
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

    def test_transitive_extension_change(self):
        self.project(
            'load("//:extension.bzl", "hook")\n'
            'manifest = module("app", local_paths={"adapter":"local"}, '
            'extensions={"hook":extension(version="1", implementation=hook)}, '
            'use_repo={"hook":["adapter"]})\n',
            {"adapter@1": {}, "adapter@2": {}},
        )
        (self.root / "extension.bzl").write_text(
            'load("//:version.bzl", "version")\n\ndef hook(ctx):\n    return {"adapter": version}\n'
        )
        version = self.root / "version.bzl"
        version.write_text('version = "1"\n')
        original = self.resolve()
        version.write_text('version = "2"\n')
        self.check(error="[buckmod_versions] adapter")
        self.check(
            "-c", "buckmod_versions.adapter=2", error="differs from :resolve at line"
        )
        self.assertEqual(
            self.resolve(), original.replace("adapter = 1\n", "adapter = 2\n")
        )
