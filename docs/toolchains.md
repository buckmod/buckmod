# Workspace toolchains

The root selects compiler rules as an ordinary development dependency.
The [starter](https://github.com/buckmod/buck2-cpp-starter) calls it
`cxx_rules`. Pin its Git commit or select an exact published version from
a registry. Run `./buck2 mod resolve` after changing a Git pin. Use
`./buckmod sync` to import a new registry record.

## Share a library through Git or a registry

The producer commits `MODULE.bzl` and `.buckconfig.d/modules.lock`. A Git cell
includes the producer's development files. A registry archive also carries
the source tree, but the registry record describes public dependencies.
In both cases the consumer builds the library with its own configured
`toolchains//:cxx` and `toolchains//:modules`. The default platform cells
are `prelude` and `toolchains`. The consumer can register these targets
directly using [Prelude](../registry/tests/fixtures/consumer/toolchains/BUCK.fixture).

Buck2 resolves top-level `load()` statements before executing a function.
A root check inside that function cannot protect a load of a development
dependency. Keep the library's `PACKAGE` and its imports self-contained.
The starter loads project presets, SDK data and Prelude, then registers the
configuration constructor only at the workspace root.

## Register workspace tools

The root declares `cxx_rules` and optionally `cpp_devtools` in `dev_deps`.
The starter maps its `toolchains` cell to `root` and `prelude`. Only this
cell uses `[buildfile] name = TOOLCHAINS`. Its build files load
`@root//buck:rules.bzl`. The project shares one `cxx_settings` value between
`declare_constraints` and the selected `clang_toolchain` or `gcc_toolchain`.
It registers Prelude's module tools with the same compiler installation.
Python, genrule and test registrations belong to the root as well.

The [configuration model](https://github.com/buckmod/rules_cpp_toolchain/blob/main/README.md#configuration-model)
describes how Buck2 applies the starter's presets from `buck/config.bzl`.
For example, `-m release -m symbols -m no_lto` keeps optimization enabled
and assertions disabled. It adds debug information and turns off LTO.
Use `-m asan -m ubsan` to combine both sanitizers.

The workspace chooses the compiler family and language standard.
The starter opts into `project_settings` and `project_options`
in `buck/rules.bzl`. It sets the default target platform through
`toolchains//config:default`.

A reusable library that switches sources with a sanitizer needs an
explicit setting that both workspaces understand. Keep a usable default
for consumers with different configuration labels.

Call `cxx_library` for textual interfaces and `cxx_module` for named
modules. The fork supplies both through Prelude. Use `native.cxx_module`
inside a macro. With upstream Buck2, follow the separate
[rules_cppm setup](https://github.com/buckmod/rules_cppm) instead.

## Use direct sources

Keep `SDK = {}` in `buck/sdk.bzl` to use an installed compiler.
For pinned clangup releases, copy the [optional adapter](https://github.com/buckmod/buck2-cpp-starter/tree/main/examples/clangup) into
the project and select its `compiler_inputs` in `buck/rules.bzl`.
The adapter reads `buck/pins.json` and the profiles in `buck/sdk.bzl`.
It can supply a binary runtime, a source build and a separate instrumented
runtime. Linux Clang selects the instrumented target for MSan. A custom
supplier can register its own `CxxRuntimeInfo` targets with `clang_toolchain`.

The [Linux example](workspaces.md#build-for-linux-with-a-pinned-sdk)
covers static, shared and source-built libc++ as well as cross-compilation.

Buck2 evaluates the profile table and downloads selected SDK archives
through Prelude. The root's configuration selects a matching runtime
for each target. Use `./buck2 bxl explain -- --target root//app:app`
to inspect the configured result. Use `./buck2 mod explain cxx_rules`
to inspect the rule source. A change to an SDK digest or compiler flag
affects the build graph and leaves the package lock unchanged.
