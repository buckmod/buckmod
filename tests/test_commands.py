"""Root aliases control which providers can supply workspace commands."""

import unittest

from test_http import NATIVE, Workspace


@unittest.skipUnless(NATIVE, "requires native workspace command groups")
class Commands(Workspace):
    def test_lifecycle(self):
        (self.root / "BUCK").touch()
        provider = self.archive(
            "provider",
            {
                "commands.bxl": """def _catalog(ctx):
    ctx.output.print_json({"version": 1, "commands": [
        {"name": "run", "entry": "//inspect.bxl:show", "help": "Print text"},
    ]})
commands = bxl_main(impl = _catalog, cli_args = {})
""",
                "inspect.bxl": """def _run(ctx):
    ctx.output.print(ctx.cli_args.text)
show = bxl_main(impl = _run, cli_args = {"text": cli_args.string()})
""",
                ".buckconfig": "[command_groups]\nforeign = root//catalog.bxl:commands\n",
            },
        )
        index = {
            "tools@1": dict(provider, dev_only=True),
            "compiler@1": dict(provider, toolchain="cxx"),
            "private@1": provider,
            "lib@1": dict(provider, deps={"private": "1"}),
        }
        (self.root / ".buckconfig").write_text(
            self.config(self.resolver(), index)
            + "[command_groups]\ncpp = dev//commands.bxl:commands\n"
            "hidden = private//commands.bxl:commands\n"
            "[commands]\ncpp.explain = cxx_rules//inspect.bxl:show\n"
        )
        manifest = self.root / "MODULE.bzl"
        manifest.write_text("broken(")
        self.assertNotIn("mod__subcmd__resolve", self.buck("completion", "bash"))
        self.assertIn("resolve", self.buck("mod", "--help"))
        self.assertIn("resolve", self.buck("help", "mod"))
        self.assertIn("mod__subcmd__resolve", self.buck("completion", "bash"))
        self.assertNotIn("cpp", self.buck("--help"))
        base = (
            'load("@buckmod//:defs.bzl", "module", "toolchain")\n'
            'manifest = module("app", deps={"lib":"1"}, '
        )
        tools = 'dev_deps={"tools":"1"}, rename={"tools":"dev"}, '
        compiler = 'toolchains=[toolchain("compiler", "1")], '
        for i, fields in enumerate([tools + compiler, compiler, "", tools + compiler]):
            manifest.write_text(base + fields + ")\n")
            self.run_mod("resolve")
            self.run_mod("check")
            text = self.buck("--help")
            self.assertNotIn("foreign", text)
            self.assertNotIn("hidden", text)
            if not fields:
                self.assertNotIn("cpp", text)
                self.buck("cpp", "run", error="unrecognized subcommand")
                continue
            self.assertIn("cpp", text)
            if i == 0:
                self.assertNotIn("/provider.tar.gz", self.requests)
            help_text = self.buck("cpp", "--help")
            self.assertIn("explain", help_text)
            self.assertEqual(
                "cpp__subcmd__run" in self.buck("completion", "bash"), tools in fields
            )
            self.assertEqual(self.buck("cpp", "explain", "--text", "OK").strip(), "OK")
            if tools in fields:
                self.assertIn("Print text", help_text)
                self.assertEqual(
                    self.buck("cpp", "run", "--text", "hello world").strip(),
                    "hello world",
                )
            else:
                self.assertNotIn("Print text", help_text)
                self.buck("cpp", "run", error="unrecognized subcommand")
