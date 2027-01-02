# Workspace Toolchains and Sharing Libraries

In Buckmod, **the consuming root workspace owns build policy, toolchains, and developer tools**, while **libraries declare only their source targets and public dependencies**.

This separation ensures that every library in a dependency graph compiles with a single consistent C++ compiler, standard library ABI, sanitizer mode, and target platform chosen by the final application.

---

<a id="share-a-library-through-git"></a>
## Share a library through Git or a registry

When another project imports your repository—either via `git(...)` or as a published Registry archive—Buck2 loads your library's `BUCK` and `PACKAGE` files inside the consumer's workspace:

* **Consumer supplies toolchains and Prelude:** Your library's `cxx_library` and `cxx_module` targets automatically build against the consumer's `toolchains//:cxx`, `toolchains//:modules`, and bundled `prelude`. By default, `module(...)` exposes `platform = ["prelude", "toolchains"]`.
* **Producer `dev_deps` are excluded:** Any packages listed in your library's `dev_deps` (such as `rules_cpp_toolchain`, `cpp_devtools`, or a test runner) exist **only** when your repository is built standalone as the root workspace.

### Rules for Writing Portable Library Build Files

1. **Keep top-level `load()` statements self-contained:** Buck2 resolves all top-level `load(...)` statements in a `PACKAGE` or `BUCK` file *before* executing any function body. Guarding a call with `if get_cell_name() == get_root_cell_name():` inside a function **cannot** prevent a top-level `load("@cxx_rules//...", ...)` from failing in a consumer that does not have `cxx_rules`.
   * In your root `PACKAGE`, load only local `.bzl` files and `@prelude//...`, and return early inside the macro when `get_cell_name() != get_root_cell_name()`. This also applies to local files that `PACKAGE` loads indirectly.
   * Keep root toolchain registrations in a dedicated `toolchains` cell (`buck/toolchains/TOOLCHAINS`) that downstream consumers never mount.
2. **Avoid coupling to root-specific constraint labels:** If a library needs conditional sources or flags (for example, under a sanitizer), prefer standard Prelude platform constraints or give `select()` a sensible `"DEFAULT"` branch so consumers with custom toolchain configurations can build your targets cleanly.
3. **Commit `MODULE.bzl` and `.buckconfig.d/modules.lock` together:** Run `./buck2 mod resolve` and `./buck2 mod check` whenever public `deps` or `platform` entries change.
4. **Verify in a minimal consumer workspace:** A passing `./buck2 mod check` inside the library repository only validates the lockfile—it does not evaluate `PACKAGE` or `BUCK` files as an external cell. Always test `./buck2 targets <alias>//...` and link a small consumer target in a second workspace (even better, with a different compiler such as GCC vs. Clang) before tagging a release.

### Test a shared module in its own workspace

Put the test in a separate package and import the public module from the
test executable. In `math/BUCK`, attach the test only when the library owns
the workspace.

```python
cxx_module(
    name = "math",
    srcs = ["math.cppm", "square.cc"],
    tests = ["//tests:math_test"] if get_cell_name() == get_root_cell_name() else [],
    visibility = ["PUBLIC"],
)
```

Guard the runner and test declarations inside a local macro as well.
Consumers can then enumerate `calc//...` without creating test targets.

```python
# tests/defs.bzl
def math_test():
    if get_cell_name() != get_root_cell_name():
        return
    native.cxx_module_binary(
        name = "math_test_runner",
        srcs = ["math_test.cc"],
        deps = ["//math:math"],
    )
    native.sh_test(name = "math_test", test = ":math_test_runner")
```

```python
# tests/BUCK
load(":defs.bzl", "math_test")

math_test()
```

For the starter's `square` function, check the result through the public API.

```cpp
// tests/math_test.cc
import math;

int main() { return square(-4) != 16; }
```

Run `./buck2 test //math:math` in the producer. In a consumer
with the alias `calc`, run `./buck2 targets calc//...` and
`./buck2 build calc//math:math` to verify isolation and the
[consumer's platform](workspaces.md#configure-direct-builds-of-dependencies).

---

## Register Workspace Toolchains at the Root

In [`buck2-cpp-starter`](https://github.com/buckmod/buck2-cpp-starter), the root workspace declares [`buckmod/rules_cpp_toolchain`](https://github.com/buckmod/rules_cpp_toolchain) as `cxx_rules` (and optionally `buckmod/cpp_devtools` as `cpp_devtools`) in `dev_deps`:

1. **Cell isolation (`.buckconfig`):** The root maps `toolchains = buck/toolchains` with `[cell_mappings] toolchains = root,prelude`. Build files inside `buck/toolchains/` use `TOOLCHAINS` as their buildfile name so `./buck2 build //...` in the root cell builds project targets without traversing toolchain internals.
2. **Shared settings (`buck/rules.bzl`):** A single `project_settings(...)` object is shared between:
   * `buck/toolchains/config/TOOLCHAINS` (`cpp_constraints()`), which declares constraint axes (`optimization`, `debug_info`, `assertions`, `sanitizer`, `ubsan`, `lto`, `rtti`, `exceptions`, `coverage`, `hardening`, etc.) and the default target platform `toolchains//config:default`.
   * `buck/toolchains/TOOLCHAINS` (`cpp_toolchains()`), which registers `toolchains//:cxx` (`clang_toolchain` or `gcc_toolchain`), `toolchains//:modules` (Prelude's `module_toolchain` pointing at the same compiler installation), plus `python_bootstrap`, `genrule`, `test`, and `remote_test_execution` toolchains.
3. **Presets and modifiers (`PACKAGE` and `buck/config.bzl`):** The root `PACKAGE` registers Buck2's modifier constructor with built-in presets (`debug`, `fastbuild`, `release`) and single-axis modifiers (`-m symbols`, `-m no_lto`, `-m asan -m ubsan`, `-m size`). For how modifiers compose, see the [`rules_cpp_toolchain` configuration model](https://github.com/buckmod/rules_cpp_toolchain/blob/main/README.md#configuration-model).
4. **Rule choice:** Use Prelude's `cxx_library` / `prebuilt_cxx_library` for header-based C/C++ libraries and `cxx_module` / `cxx_module_binary` for C++20/23 named modules (`native.cxx_module` inside Starlark macros). See [C++20/23 Named Modules in Prelude](buck2-fork.md#c2023-named-modules-in-prelude).

---

## Use direct sources

How `toolchains//:cxx` and `toolchains//:modules` obtain the compiler and C++ standard library runtime is controlled entirely by the root workspace—changing compiler paths, flags, or SDK digests updates the build graph while leaving `.buckconfig.d/modules.lock` untouched:

* **Host-installed compiler (default):** Keep `SDK = {}` in `buck/sdk.bzl`. The compiler adapter locates Clang or GCC under `/usr` by default. Set `llvm_prefix` or `gcc_prefix` under `[cxx]` in `.buckconfig.local` to choose another installation.
* **Pinned `clangup` SDKs and custom runtimes:** Install the [adapter for your starter revision](workspaces.md#build-for-linux-with-a-pinned-sdk). Keep `buck/sdk.bzl` limited to profile data because a consumer loads it through `PACKAGE`. Load toolchain rules from the compiler adapter instead.
  * Reads pinned compiler, sysroot, and `libc++` archive digests from `buck/pins.json` and target profiles from `buck/sdk.bzl`.
  * Supplies `CxxRuntimeInfo` providers to `clang_toolchain` for prebuilt static/shared `libc++`, on-demand source-built `libc++` (`-m build_runtime`), MSan-instrumented `libc++` (`-m msan`), and cross-compilation sysroots (see [Build for Linux with a pinned SDK](workspaces.md#build-for-linux-with-a-pinned-sdk)).
  * Projects with bespoke SDKs can construct their own `cxx_runtime(...)` (`CxxRuntimeInfo`) targets and pass `runtime`, `source_runtime`, or `msan_runtime` directly to `clang_toolchain`.

Inspect the active compiler, flags, and selected runtime for any modifier combination with:

```sh
./buck2 bxl explain -m release -- --target root//app:app
```
