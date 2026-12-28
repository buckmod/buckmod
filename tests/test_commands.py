"""Root command registration, effective settings and lifecycle."""

from test_http import NATIVE, Workspace


class Commands(Workspace):
    def setUp(self):
        super().setUp()
        self.manifest = self.root / "MODULE.bzl"
        self.fragment = self.root / ".buckconfig.d/buckmod-commands"
        self.lock = self.root / ".buckconfig.d/modules.lock"
        (self.root / "BUCK").touch()
        self.provider = self.archive(
            "provider",
            {
                "inspect.bxl": "def _run(ctx):\n    ctx.output.print(ctx.cli_args.text)\n"
                'show = bxl_main(impl = _run, cli_args = {"text": cli_args.string()})\n',
            },
        )
        index = {
            "tools@1": dict(self.provider, dev_only=True),
            "compiler@1": dict(self.provider, toolchain="cxx"),
            "private@1": self.provider,
            "lib@1": dict(self.provider, deps={"private": "1"}),
        }
        (self.root / ".buckconfig").write_text(self.config(self.resolver(), index))

    def declare(self, **fields):
        self.manifest.write_text(
            'load("@buckmod//:defs.bzl", "module", "toolchain")\n'
            'manifest = module("app", toolchains=[toolchain("compiler", "1")], '
            + ", ".join(f"{k}={v!r}" for k, v in fields.items())
            + ")\n"
        )

    def test_lifecycle(self):
        catalog = {
            "cxx_rules": {"cpp.explain": "inspect.bxl:show"},
            "dev": {"cpp.run": "inspect.bxl:show"},
            "private": {"cpp.hidden": "inspect.bxl:show"},
        }
        declarations = {
            "deps": {"lib": "1"},
            "dev_deps": {"tools": "1"},
            "rename": {"tools": "dev"},
        }
        self.declare(commands=catalog, **declarations)
        if NATIVE:
            self.assertIn("commands", self.buck("mod", "--help"))
        self.run_mod("resolve")
        before = self.lock.read_bytes()
        self.run_mod("check", error="Missing workspace command fragment")
        text = self.run_mod("commands")
        self.assertIn("cpp.run = dev//inspect.bxl:show", text)
        self.assertIn("cpp.explain = cxx_rules//inspect.bxl:show", text)
        self.assertNotIn("cpp.hidden", text)
        self.fragment.write_text(text)
        self.run_mod("check")
        self.assertEqual(before, self.lock.read_bytes())
        self.assertEqual(text, self.run_mod("commands"))
        if NATIVE:
            self.assertIn("run", self.buck("cpp", "--help"))
            self.assertNotIn("/provider.tar.gz", self.requests)
            self.assertEqual(
                self.buck("cpp", "run", "--text", "hello world").strip(), "hello world"
            )
        self.fragment.write_text(text + "# local edit\n")
        self.run_mod("check", error="Stale workspace command fragment")
        self.fragment.write_text(text)
        override = self.root / ".buckconfig.local"
        override.write_text("[commands]\ncpp.run = dev//inspect.bxl:unexpected\n")
        self.run_mod("check", error="[commands] cpp.run")
        override.write_text("[command_outputs]\ncpp.run = .buckconfig.d/other.lock\n")
        self.run_mod("check", error="[commands] cpp.run")
        override.unlink()
        self.declare(commands=catalog)
        self.run_mod("resolve")
        self.run_mod("check", error="Stale workspace command fragment")
        self.fragment.write_text(self.run_mod("commands"))
        self.run_mod("check")
        if NATIVE:
            self.buck("cpp", "run", error="unrecognized subcommand")
            self.assertIn("explain", self.buck("cpp", "--help"))
            self.assertEqual(self.buck("cpp", "explain", "--text", "OK").strip(), "OK")
        self.declare()
        self.run_mod("check", error="Stale workspace command fragment")
        self.fragment.write_text(self.run_mod("commands"))
        self.run_mod("check")
        if NATIVE:
            self.buck("cpp", "--help", error="unrecognized subcommand")

        self.declare(commands=catalog, **declarations)
        self.run_mod("resolve")
        self.assertEqual(self.run_mod("commands"), text)
        self.fragment.write_text(text)
        self.run_mod("check")

    def test_invalid_commands(self):
        for name, entry, message in [
            ("mod.resolve", "x.bxl:run", "group.command"),
            ("cpp.help", "x.bxl:run", "group.command"),
            ("cpp.run.bad", "x.bxl:run", "group.command"),
            ("cpp.run", "../x.bxl:run", "relative"),
            ("cpp.run", "other//x.bxl:run", "relative"),
            ("cpp.run", "x.bxl:run\n[command_outputs]", "relative"),
        ]:
            self.declare(commands={"cxx_rules": {name: entry}})
            self.run_mod("commands", error=message)
        self.declare(
            dev_deps={"tools": "1"},
            commands={key: {"cpp.run": "x.bxl:run"} for key in ["tools", "cxx_rules"]},
        )
        self.run_mod("commands", error="Duplicate workspace command")
        self.declare(
            deps={"lib": "1"},
            dev_deps={"tools": "1"},
            rename={"tools": "private"},
            commands={"private": {"cpp.run": "x.bxl:run"}},
        )
        self.run_mod("commands", error="conflicts with a canonical cell")

    def test_library_catalog_is_private(self):
        library = self.root / "local"
        library.mkdir()
        (library / "MODULE.bzl").write_text(
            'load("@buckmod//:defs.bzl", "module")\n'
            'manifest = module("one", dev_deps={"local_only": "1"}, '
            'commands={"local_only": {"demo.private": "secret.bxl:run"}})\n'
        )
        self.declare(deps={"one": {"path": "local"}})
        self.run_mod("resolve")
        self.run_mod("check")
        self.assertNotIn("local_only", self.lock.read_text())
        self.assertNotIn("demo.private", self.run_mod("commands"))
