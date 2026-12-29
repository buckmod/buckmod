versions = {
    "rules_cpp_toolchain": "buckmod/rules_cpp_toolchain@0.2.0",
    "cpp_devtools": "buckmod/cpp_devtools@0.2.0"
}

module(
    "demo",
    deps = {},
    dev_deps = {"cxx_rules": versions["rules_cpp_toolchain"], "cpp_devtools": versions["cpp_devtools"]},
)
