load("@buckmod//:defs.bzl", "module")

manifest = module(
    name = "sample",
    deps = {"left": "1", "right": "1"},
    local_paths = {
        "common": "examples/common",
        "left": "examples/left",
        "right": "examples/right",
    },
)
