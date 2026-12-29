load("//:defs.bzl", "module")

manifest = module(
    name = "sample",
    bootstrap = ["prelude", "toolchains"],
    deps = {"left": "1", "right": "1"},
    local_paths = {
        "common": "examples/common",
        "left": "examples/left",
        "right": "examples/right",
    },
)
