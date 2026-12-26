"""The same library builds with its own tests and as a dependency."""

load("@rules_cppm//:defs.bzl", "cxx_module", "cxx_module_binary")

def math_library():
    deps = []
    flags = []
    tests = []
    if get_cell_name() == get_root_cell_name():
        debug = "root//buck/config:compilation_mode[debug]"
        runtime = ["mtest//:mtest", "mtest//:macros"]
        section = '-DMTEST_SECTION="math_tests"'
        deps = select({debug: runtime, "DEFAULT": []})
        flags = select({debug: ["-DENABLE_TEST=1", section], "DEFAULT": []})
        tests = [":integration"] + select({debug: [":unit"], "DEFAULT": []})

        # Only the test runner forces extraction of registration-only objects.
        native.prebuilt_cxx_library(
            name = "archive",
            static_lib = ":math[static-pic]",
            static_pic_lib = ":math[static-pic]",
            preferred_linkage = "static",
            link_whole = True,
            target_compatible_with = [debug],
        )
        native.cxx_test(
            name = "unit",
            srcs = ["mtest//:main.cc"],
            deps = [":archive"] + runtime,
            compiler_flags = [section],
            linker_flags = select({"prelude//os:macos": [], "DEFAULT": ["-Wl,-z,nostart-stop-gc"]}),
            target_compatible_with = [debug],
        )
        cxx_module_binary(name = "consumer", srcs = ["test.cc"], deps = [":math"])
        native.sh_test(name = "integration", test = ":consumer")

    cxx_module(
        name = "math",
        srcs = ["math.cppm", "square.cc"],
        deps = deps,
        preprocessor_flags = flags,
        tests = tests,
        visibility = ["PUBLIC"],
    )
