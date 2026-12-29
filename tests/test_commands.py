"""Root BXL aliases follow the direct dependency mapping."""

from test_http import Workspace


class Commands(Workspace):
    def test_lifecycle(self):
        (self.root / "BUCK").touch()
        provider = self.archive(
            "provider",
            {
                "inspect.bxl": """def _run(ctx):
    ctx.output.print(ctx.cli_args.text)
show = bxl_main(impl = _run, cli_args = {"text": cli_args.string()})
""",
                ".buckconfig": "[bxl_aliases]\nforeign = root//inspect.bxl:show\n",
            },
        )
        index = {
            "tools@1": provider,
            "compiler@1": provider,
            "private@1": provider,
            "lib@1": dict(provider, deps={"private": "1"}),
        }
        (self.root / ".buckconfig").write_text(
            self.config(index) + "[bxl_aliases]\nrun = dev//inspect.bxl:show\n"
            "hidden = private//inspect.bxl:show\n"
            "chained = run\ninspect = cxx_rules//inspect.bxl:show\n"
        )
        manifest = self.root / "MODULE.bzl"
        manifest.write_text("broken(")
        self.assertIn("resolve", self.buck("mod", "--help"))
        self.assertIn("resolve", self.buck("help", "mod"))
        for tools in [True, False, True]:
            dev = {"cxx_rules": "compiler@1"}
            if tools:
                dev["dev"] = "tools@1"
            manifest.write_text(
                f'module("app", deps={{"lib":"1"}}, dev_deps={dev!r})\n'
            )
            self.run_mod("resolve", "--records", "records.json")
            self.run_mod("check")
            self.buck("bxl", "hidden", error="unknown cell alias")
            self.buck("bxl", "chained", error="Expected a full BXL label")
            self.buck("bxl", "foreign", error="Unknown BXL alias")
            args = ("--", "--text", "hello world")
            self.assertEqual(self.buck("bxl", "inspect", *args).strip(), "hello world")
            if tools:
                self.assertEqual(
                    self.buck("bxl", "run", *args),
                    self.buck("bxl", "dev//inspect.bxl:show", *args),
                )
            else:
                self.buck("bxl", "run", *args, error="unknown cell alias")
