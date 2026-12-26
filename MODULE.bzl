load("//:defs.bzl", "extension", "module")
load("//examples:testing.bzl", "testing")

manifest = module(
    name = "sample",
    bootstrap = ["prelude", "toolchains", "registry"],
    deps = {"left": "1", "right": "1"},
    extensions = {"testing": extension(version = "1", implementation = testing)},
    local_paths = {
        "common": "examples/common",
        "left": "examples/left",
        "project_tests": "examples/adapter",
        "right": "examples/right",
    },
)
