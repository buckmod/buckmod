load("@buckmod//:defs.bzl", "checkout", "module")

manifest = module(
    name = "sample",
    deps = {"left": "1", "right": "1"},
    overrides = {
        "common": checkout("examples/common"),
        "left": checkout("examples/left"),
        "right": checkout("examples/right"),
    },
)
