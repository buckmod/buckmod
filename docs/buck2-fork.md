# Buck2 Fork Features and C++ Named Modules

The [`buckmod/buck2`](https://github.com/buckmod/buck2) fork extends upstream Buck2 and its bundled Prelude with native package management, strict cell boundaries, dependency injection, C++20/23 named modules, C/C++ editor project queries, and stable Rust–C++ native linking.

Every release of the fork ships a single self-contained binary (available via a [DotSlash](https://dotslash-cli.com/) launcher on Linux x86_64, Linux ARM64, and macOS ARM64) that bundles both **`prelude`** and the **`buckmod`** resolver cell. Release tags follow `YYYY-MM-DD.N`, where the date identifies the upstream `meta/buck2` baseline and `N` starts at `1`.

---

## Summary of Fork Additions

1. **[C++20/23 Named Modules in Prelude](#c2023-named-modules-in-prelude)** — Native `cxx_module` and `cxx_module_binary` rules for Clang and GCC with dynamic P1689 scanning, module partitions, strict import visibility, on-demand `import std;`, and diagnostic subtargets (`[check]`, `[plan]`, `[bmi]`).
2. **[Native `buck2 mod` Commands](#native-buck2-mod-commands)** — Built-in `resolve`, `check`, `graph`, `explain`, `inspect`, and `recover` commands with isolated `MODULE.bzl` evaluation and atomic lockfile replacement.
3. **[HTTP `archive` External Cells](#http-archive-external-cells)** — SHA-256 verified tarball cells (`.tar`, `.tar.gz`, `.tar.zst`) fetched automatically during package loading.
4. **[Scoped Cell Mappings & Canonical Cell Addressing](#scoped-cell-mappings-and-canonical-cell-addressing)** — Per-cell `[cell_mappings]` and `strict_cell_mappings = true` isolate `BUCK` and `load()` visibility to direct dependencies while keeping `owner.package` canonical cells addressable on the CLI.
5. **[Workspace Target Platform](#workspace-target-platform)** — The root supplies a fallback for direct builds and configured queries in any cell.
6. **[Workspace Dependency Injection (`bindable_alias` & `[label_bindings]`)](#workspace-dependency-injection-bindable_alias-and-label_bindings)** — Root workspaces can rebind replaceable dependencies inside direct or transitive libraries via `.buckconfig` or `--bind` without changing upstream build files or `modules.lock`.
7. **[Root-Scoped `[bxl_aliases]`](#root-scoped-bxl_aliases)** — Short `buck2 bxl <alias>` entry points configured by the root workspace, plus tracked `ctx.fs.read_text` reads within visible cells.
8. **[C/C++ Editor and LSP Integration](#cc-editor-and-lsp-integration)** — Built-in `prelude//cxx/ide.bxl` queries and the `cxx-project` helper expose configured compile commands, generated source dependencies, and named module visibility to language servers.
9. **[Native Rust and C++ Linking on Stable Rust](#native-rust-and-c-linking-on-stable-rust)** — Links Rust crate graphs directly through the C++ linker using stable `rustc` without duplicate `staticlib` archives across diamond dependencies.

---

## C++20/23 Named Modules in Prelude

The fork builds named C++ module support directly into Prelude (`prelude//cxx/modules/...`). Unlike ad-hoc genrules, `cxx_module` and `cxx_module_binary` feed compiled PIC translation units (`CxxCompiledUnit`) directly into Prelude's native C++ constructors—preserving static and shared linking, object stripping, ThinLTO, Split DWARF, sanitizers, code coverage, and compilation databases.

> **Note:** Projects running upstream Buck2 without the fork can load the standalone [`rules_cppm`](https://github.com/buckmod/rules_cppm) cell instead. Do not mix standalone `@rules_cppm` providers with the fork's built-in Prelude module providers in the same build graph.

### Rules: `cxx_module` and `cxx_module_binary`

Call `cxx_module` and `cxx_module_binary` directly in `BUCK` files (or `native.cxx_module` and `native.cxx_module_binary` inside Starlark macros).

```python
# math/BUCK
cxx_module(
    name = "math",
    srcs = [
        "math.cppm",        # Primary interface: export module math;
        "algebra.cppm",     # Interface partition: export module math:algebra;
        "square.cc",        # Implementation partition: module math:square.impl;
        "internal.cc",      # Plain module implementation unit: module math;
    ],
    headers = ["detail.h"], # Private headers read by global module fragments
    deps = ["//internal:simd"],
    exported_deps = ["//core:types"],
    visibility = ["PUBLIC"],
)

# app/BUCK
cxx_module_binary(
    name = "app",
    srcs = ["main.cc"],
    deps = ["//math:math"],
)
```

#### Key Attributes on `cxx_module`

| Attribute | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | `str` | *(required)* | Buck2 target name. Also used as the primary C++ module name unless `module` or `modules` is set. |
| `srcs` | `list[source]` | *(required)* | Translation units (`.cppm`, `.cc`, `.cpp`, `.cxx`, or generated source targets). Keep all partitions of a module in the same target as its primary interface. |
| `module` | `str \| None` | `name` | Override the single primary C++ module name (for example, `"acme.math"` when `name = "math"`). Mutually exclusive with `modules`. |
| `modules` | `list[str] \| None` | `None` | Publish multiple primary module interfaces from one archive/shared library (for example, `modules = ["net", "net.http"]`). Omit partition names. |
| `headers` | `list[source]` | `[]` | Private headers included by units in this target. Validated via compiler depfiles; undeclared project header reads fail the build, and file list membership is hashed so `__has_include` tracks added or removed files. |
| `deps` | `list[dep]` | `[]` | Private `cxx_module` or Prelude `cxx_library` / `prebuilt_cxx_library` dependencies. Consumers cannot `import` modules listed only in `deps`. |
| `exported_deps` | `list[dep]` | `[]` | Dependencies whose module names and native link/preprocessor requirements are forwarded to consumers. Pair `exported_deps` with `export import <mod>;` in C++. |
| `tests` | `list[label]` | `[]` | Associated test targets executed by `buck2 test`. |

`cxx_module_binary` accepts `name`, `srcs`, `headers`, and `deps` (a binary consumes modules and cannot export a primary module). Both rules also accept standard Prelude C++ compile, link, and debug attributes such as `compiler_flags`, `preprocessor_flags`, `linker_flags`, `link_style`, `preferred_linkage`, `link_whole`, `archive_contents`, `separate_debug_info`, `target_compatible_with`, `modifiers`, and `visibility`.

> **Headers and macros:** Named modules do not export textual headers. If a library exposes public C/C++ headers or preprocessor macros alongside a module, declare a Prelude `cxx_library` with `exported_headers` / `exported_preprocessor_flags` and depend on it via `deps` or `exported_deps`.

### How Scanning, Partitions, and Visibility Work

1. **Two-phase dynamic planning:** During Buck2 analysis, the rule declares one PIC object per translation unit so Prelude can construct archives and link graphs immediately. Dynamic actions then run the compiler's P1689 dependency scanner (`clang-scan-deps -format=p1689` on Clang; `g++ -E -fdeps-format=p1689r5` with an isolated module mapper on GCC) and schedule compilations in topological import order with the exact Binary Module Interface (BMI) closure each unit requires.
2. **Partition BMI optimization:**
   * Primary interfaces (`export module M;`) and interface partitions (`export module M:part;`) always emit a BMI (`.pcm` on Clang, `.gcm` on GCC).
   * Implementation partitions (`module M:part;`) emit a BMI on Clang **only** if another unit in the target imports `:part`. Unused implementation partitions compile directly as `-x c++` objects without generating a redundant `.pcm` (GCC emits `.gcm` for all partitions).
   * Plain module implementation units (`module M;`) implicitly import the primary interface `M` and produce only an object file.
3. **Strict module visibility vs. deserialization inputs:** If `app` depends on `net`, and `net` privately depends on `types` (`deps = [":types"]`), `app` **cannot** write `import types;`—the planner rejects imports of transitive modules not exposed via direct `deps` or `exported_deps`. However, if `Clang` or `GCC` needs `types.pcm` in order to deserialize `net.pcm`, Buck2 automatically attaches `types.pcm` as a hidden transitive BMI input while keeping the `types` module name invisible to `app`.
4. **Configuration isolation:** Adding an unrelated dependency to a sibling binary never alters the compile flags or preprocessing environment of a shared `cxx_module` in the same configuration. Put shared ABI, language standard, RTTI, and exception settings in the workspace's `toolchains//:cxx`.

### Standard Library Modules (`import std;` and `import std.compat;`)

Write `import std;` or `import std.compat;` directly in any `cxx_module` or `cxx_module_binary` source file:

```cpp
import std;
import math;

int main() {
    std::println("(-7)^2 = {}", square(-7));
    return 0;
}
```

* **Do not** add `std` to `deps` or `exported_deps`. When the P1689 scan detects `import std;` or `import std.compat;`, the planner automatically attaches the configured `prelude//cxx/modules:std` (and `:std.compat`) BMI targets.
* Prelude queries the configured compiler's module manifest (`clang++ -print-library-module-manifest-path` for `libc++.modules.json`, or `g++ -print-file-name=libstdc++.modules.json` for GCC) and compiles the standard BMIs with the active target configuration's flags so ABI and hardening macros match your code.
* To verify your host toolchain's standard library module setup directly, run:

  ```sh
  ./buck2 build prelude//cxx/modules:std prelude//cxx/modules:std.compat
  ```

### Subtargets for Fast Checks and Debugging

Quote target patterns containing brackets in the shell:

| Subtarget | Output / Behavior | Example |
| --- | --- | --- |
| `[check]` | Runs Clang `-fsyntax-only` across all units in the target, building imported BMIs on demand without linking | `./buck2 build '//app:app[check]'` |
| `[check][<short_path>]` | Runs Clang `-fsyntax-only` on a single unit | `./buck2 build '//math:math[check][square.cc]'` |
| `[plan]` | Writes `graph.json` showing P1689 scan results, module providers, transitive inputs, and BMI decisions (`interface`, `imported-partition`, `unused-partition`, `gcc-partition`, `no-provider`) | `./buck2 build '//math:math[plan]' --show-output` |
| `[object][<short_path>]` | Compiles one unit (`units/<path>.o`) and only the BMIs it imports | `./buck2 build '//app:app[object][main.cc]'` |
| `[bmi][<short_path>]` | Produces `units/<path>.pcm` (Clang) or `.gcm` (GCC) for a BMI-emitting unit | `./buck2 build '//math:math[bmi][math.cppm]' --show-output` |
| `[flags][<short_path>]` | Response file (`units/<path>.rsp`) containing module flags with required BMIs materialized | `./buck2 build '//app:app[flags][main.cc]'` |
| `[compilation-database]` | Single-target `compile_commands.json` | `./buck2 build '//app:app[compilation-database]' --show-output` |

Standard Prelude subtargets (`[static]`, `[static-pic]`, `[shared]`, `[dwp]`, `[debuginfo]`, `[objects]`, `[gcno]`) are also available.

### Registering `toolchains//:modules`

Workspaces using [`buck2-cpp-starter`](https://github.com/buckmod/buck2-cpp-starter) and [`rules_cpp_toolchain`](https://github.com/buckmod/rules_cpp_toolchain) register module tools automatically. In a custom toolchain setup, register `toolchains//:modules` alongside `toolchains//:cxx` (which must use `"clang"` or `"gcc"` with `makefile` header depfiles) and `toolchains//:python_bootstrap` (Python 3.11+):

```python
load("@prelude//cxx/modules:toolchain.bzl", "module_toolchain")

module_toolchain(
    name = "modules",
    prefix = "/usr",                 # Or `distribution = ":llvm_tree"` (mutually exclusive)
    experimental_non_cascading = False,
    visibility = ["PUBLIC"],
)
```

* Set `prefix` to an installation root containing `bin/` (such as `/usr` or `/opt/llvm`), or set `distribution` to an `exec_dep` target whose default output is a single relocatable compiler directory.
* `experimental_non_cascading = True` (Clang only; `-m experimental_non_cascading` in the starter) tags indirect `-fmodule-file=` inputs with header depfile tracking so unchanged indirect BMIs can skip downstream recompilation when compiler depfiles allow it.

---

## Native `buck2 mod` Commands

The Buck2 client embeds `buck2 mod` subcommands that invoke the bundled `buckmod//mod.bxl` entry points while enforcing workspace file locking and atomic lock installation on the client side:

| Command | Daemon Required | Modifies Files | Description |
| --- | --- | --- | --- |
| `buck2 mod resolve [--records FILE]` | Yes | `.buckconfig.d/modules.lock` | Evaluates `MODULE.bzl`, reads direct source locks and optional JSON `ReleaseRecord` entries, verifies inputs did not change concurrently, and atomically writes `modules.lock`. |
| `buck2 mod check` | Yes | No | Recomputes the module graph and checks `modules.lock` byte-for-byte, effective merged Buck configuration, and canonical cell mounts. Run in CI with the same `-c` / `--config-file` flags as the build. |
| `buck2 mod graph [--json]` | Yes | No | Prints the locked workspace dependency graph directly from `# buckmod.graph` in `modules.lock`. Works offline in a cold checkout without fetching dependencies. |
| `buck2 mod explain <NAME> [--json]` | Yes | No | Explains the selected version, source pin, canonical cell, visible aliases, requesters, and override status for a root alias or package identity offline. |
| `buck2 mod inspect <NAME> [--targets] [--bindings] [--json]` | Yes | No | Loads the locked package's `BUCK` files (fetching external cells if needed) and lists its public targets and `bindable_alias` workspace injection hooks. |
| `buck2 mod recover` | **No** | Moves lock to `modules.lock.bak` | Client-only recovery command for when syntax damage in `.buckconfig.d/modules.lock` prevents the Buck2 daemon from starting. |

See [Dependency Resolution & `MODULE.bzl`](resolution.md) for manifest syntax and resolution rules.

---

## HTTP `archive` External Cells

Upstream Buck2 supports `bundled` and `git` external cells. The fork adds an **`archive`** external cell origin so Registry packages and third-party rule tarballs can be loaded lazily and verified by SHA-256 before `BUCK` evaluation, `load()`, or `glob()`:

```ini
[cells]
  root = .
  buckmod.re2 = .buckmod/buckmod.re2

[external_cells]
  buckmod.re2 = archive

[external_cell_buckmod.re2]
  url = https://registry.buckmod.dev/modules/buckmod/re2/0123...cdef.tar.gz
  sha256 = 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
  strip_prefix = re2-2026-12-08
```

* Supports plain `.tar`, gzip (`.tar.gz` / `.tgz`), and Zstandard (`.tar.zst`) archives over HTTP or HTTPS.
* Validates the 64-digit lowercase hexadecimal SHA-256 digest of the downloaded archive before extraction and rejects symlinks, special files, absolute paths, and `..` path traversal.
* `buck2 expand-external-cell <cell>` materializes `archive` cells into the workspace path declared in `[cells]`, just like `git` cells.
* In Buckmod workspaces, you declare `archive(url, sha256 = ..., strip_prefix = ...)` (or a Registry release) in `MODULE.bzl`, and `buck2 mod resolve` generates these sections in `.buckconfig.d/modules.lock` automatically.

---

## Scoped Cell Mappings and Canonical Cell Addressing

In large multi-repository graphs, global `[cell_aliases]` cause name collisions and allow packages to accidentally depend on transitive cells they never declared. The fork introduces **`[cell_mappings]`** and **`[buck2] strict_cell_mappings = true`**:

```ini
[buck2]
  strict_cell_mappings = true

[cell_mappings]
  root = regex=buckmod.re2,prelude,toolchains
  buckmod.re2 = absl=buckmod.abseil,prelude,toolchains
  buckmod.abseil = prelude,toolchains
```

* **Per-cell isolation in build files:** Each row defines the complete alias environment for `BUCK`, `PACKAGE`, and Starlark `.bzl` files inside that cell. Above, `root` can reference `regex//:re2`, and `buckmod.re2` can reference `absl//strings:strings`, but `root` **cannot** reference `absl` or `buckmod.abseil` in its `BUCK` files unless it declares `buckmod/abseil` in its own `MODULE.bzl`. With `strict_cell_mappings = true`, any cell omitted from `[cell_mappings]` can only reference itself (`//`).
* **Canonical `owner.package` addressing on the CLI:** Buckmod maps every qualified package `owner/package` to the canonical cell `owner.package` (preserving dots in package names, such as `buckmod/boost.asio` → `buckmod.boost.asio`). On the **command line**, Buck2 accepts canonical cell names directly—taking precedence over local aliases—so you can always query or debug transitive targets without editing `MODULE.bzl`:

  ```sh
  ./buck2 audit cell --aliases
  ./buck2 mod inspect buckmod/abseil --targets
  ./buck2 cquery 'deps(buckmod.abseil//strings:strings, 1)'
  ```

---

## Workspace Target Platform

A library can build as part of an application yet fail with `<unspecified>`
when queried directly. A direct `cquery` or `build` starts configuration at
the library target. A detector for `root//...` only matches packages in the
root cell, so it misses dependencies such as `buckmod.re2`.

With [Buck2 `2027-01-01.2`](https://github.com/buckmod/buck2/tree/2027-01-01.2)
or later, set a fallback in the root `.buckconfig`. The C++ starter exposes
the selected SDK through this platform alias.

```ini
[parser]
default_target_platform = toolchains//config:default
```

Buck2 resolves this label using the root cell's aliases. The dependency keeps
its own cell mappings. Buck2 selects the initial target platform in this order,
then applies configuration modifiers.

1. The command's `--target-platforms` option.
2. The target's `default_target_platform` attribute.
3. The first matching entry in `[parser] target_platform_detector_spec`.
4. The root's `[parser] default_target_platform`.

If none applies, the initial platform is `<unspecified>`. The separate
`[build] execution_platforms` setting controls where build actions run.

For the `regex` mapping above, inspect the configured label and build the
same target by its canonical name. Use an explicit platform to compare a
single invocation with the workspace default.

```sh
./buck2 cquery 'regex//:re2'
./buck2 build buckmod.re2//:re2
./buck2 cquery 'regex//:re2' --target-platforms prelude//platforms:default
```

`cquery` prints the resolved platform. With the starter's host compiler,
`toolchains//config:default` resolves to `prelude//platforms:default`, so
both queries show the same platform. With SDK profiles, the alias selects
the first configured profile.

---

## Workspace Dependency Injection (`bindable_alias` and `[label_bindings]`)

Sometimes a library needs a dependency—such as `zlib`, `openssl`, or a memory allocator—that the consuming application wants to replace with a system wrapper or an existing workspace target without forking the library or altering `modules.lock`.

1. **In the library (`BUCK`):** Declare a `bindable_alias` with a default `actual` target and depend on `:compression` like a normal target (even private `bindable_alias` rules can be rebound by the root workspace):

   ```python
   # Inside package acme/codec (canonical cell acme.codec)
   bindable_alias(
       name = "compression",
       actual = "zlib//:zlib",
   )

   cxx_library(
       name = "codec",
       srcs = ["codec.cc"],
       deps = [":compression"],
       visibility = ["PUBLIC"],
   )
   ```

2. **Discover available binding hooks from the consumer:**

   ```sh
   ./buck2 mod inspect acme/codec --bindings
   ```

   This prints each canonical binding key (here `acme.codec//:compression`), its declared default, and whether the workspace currently overrides it.

3. **Rebind from the root `.buckconfig` or CLI (`--bind`):**

   ```ini
   # Root .buckconfig
   [label_bindings]
     acme.codec//:compression = //system:zlib
   ```

   Or test an override for a single command:

   ```sh
   ./buck2 build //app:app --bind acme.codec//:compression=//system:zlib
   ./buck2 cquery 'attrfilter(buck.binding, overridden, deps(//app:app))'
   ```

   The key must be the **canonical** target label (`acme.codec//:compression`), allowing the root to rebind hooks inside transitive dependencies. The replacement value (`//system:zlib`) is resolved using the **root** cell's build mappings and must be visible to the `bindable_alias` target. Passing an empty value (`--bind acme.codec//:compression=`) restores the library's default.

---

## Root-Scoped `[bxl_aliases]`

The root `.buckconfig` can define short command names for BXL scripts in `[bxl_aliases]`:

```ini
[bxl_aliases]
  ide = prelude//cxx/ide.bxl:project
  ide_check = prelude//cxx/ide.bxl:check
  explain = cxx_rules//explain.bxl:explain
  compdb = cpp_devtools//ide.bxl:compdb
  ci = cpp_devtools//check.bxl:ci
```

Run aliases with Buck2 configuration options (`-m`, `-c`) **before** `--` and BXL script arguments **after** `--`:

```sh
./buck2 bxl explain -m release -- --target root//app:app
./buck2 bxl compdb -- --help
```

Buck2 resolves `[bxl_aliases]` strictly through the root cell's `[cell_mappings]`; aliases defined in dependencies' `.buckconfig` files are ignored. In addition, BXL scripts in the fork can use `ctx.fs.read_text` to perform DICE-tracked reads of regular files inside visible cells.

---

## C/C++ Editor and LSP Integration

A flat `compile_commands.json` cannot express **named module import visibility** (for example, changing a dependency edge from `deps` to `exported_deps` lets downstream targets `import` a module without changing any compiler flags) or multi-configuration targets.

The fork bundles two BXL entry points in Prelude (`prelude//cxx/ide.bxl:project` and `prelude//cxx/ide.bxl:check`) and a CLI wrapper (`integrations/cxx-project/cxx-project` in the fork repository):

```sh
# Query the configured C/C++ project graph and materialize generated headers/sources
./buck2 bxl prelude//cxx/ide.bxl:project -m release -- --targets root//app:app

# Discover targets owning a specific file without materializing build outputs
./buck2 bxl prelude//cxx/ide.bxl:project -- --file "$PWD/app/main.cc" --materialize false

# Run native [check] diagnostics on save within an application's configured graph
./buck2 bxl prelude//cxx/ide.bxl:check -m release -- --file "$PWD/app/main.cc" --targets root//app:app
```

The [native editor workflow](workspaces.md#native-editor-integration) uses the
following fields from `ide.bxl:project`.

* **Configured target graph (`roots` and `targets`):** Preserves multiple compile contexts per file, target configurations, and `deps` / `exported_deps` edges across `cxx_library`, `prebuilt_cxx_library`, `cxx_binary`, `cxx_test`, `cxx_module`, and `cxx_module_binary`.
* **Exact module visibility (`modules`, `imports`, `exports`):** Maps every directly importable module name and re-exported module name to its configured producing target ID so the LSP can build its own `.pcm` files and flag illegal imports of private transitive modules.
* **Refresh inputs (`buildfiles` and `codegen_inputs`):** Buck2 reports loaded build files and declared source inputs from the generators and their transitive target dependencies. For a dynamic generator, the list can include inputs from multiple candidate branches. An editor watching these paths can rerun `ide.bxl:project` after an IDL edit. The query materializes the updated generated headers by default.

For traditional `clangd` setups, `buck2-cpp-starter` also includes `./buck2 bxl compdb -- --target root//app:app` from `cpp_devtools` (pass `--source-only true` to omit Buck2's BMI flags for editors that scan modules themselves).

---

## Native Rust and C++ Linking on Stable Rust

When multiple Rust libraries reach a C++ executable through separate branches of a dependency graph, building each Rust target as an isolated `staticlib` duplicates common Rust crates and the Rust standard library. Upstream Buck2's native linking mode avoids duplication by forwarding `rlib` graphs to the C++ linker, but traditionally relies on unstable nightly `rustc` flags.

The fork enables native C++ linker integration with **stable `rustc`**:

```python
load("@prelude//toolchains:rust.bzl", "system_rust_toolchain")

system_rust_toolchain(
    name = "rust",
    default_edition = "2024",
    advanced_unstable_linking = True,
    nightly_features = False,
    visibility = ["PUBLIC"],
)
```

(Or use `rustup_rust_toolchain` from `@prelude//toolchains/rust:rustup.bzl` with a pinned channel, manifest SHA-256, and `nightly_features = False`.)

* **How it works:** With `advanced_unstable_linking = True` and `nightly_features = False`, Prelude stages a sysroot matching the compiler, forwards complete `.rlib` archives through the native link graph, and attaches a single Rust runtime/allocator bundle per final link—working for both `cxx_binary` / `cxx_module_binary` and `rust_binary` roots.
* **Recommended setup for mixed C++/Rust binaries:**
  * Set `link_style = "static_pic"` on the final executable so the C++ linker combines C++ objects and Rust `rlib`s in one pass while keeping system libraries dynamic.
  * Keep memory ownership explicit across FFI boundaries (free allocations on the side that created them). On stable native linking, Prelude rejects `#[global_allocator]` inside `rlib` dependencies linked into a C++ executable so a partial custom allocator cannot silently split heap ownership.
  * Coordinate cross-language flags in the root toolchain: match `-flto=thin` with `-Clinker-plugin-lto` under a compatible LLD for cross-language ThinLTO, and match DWARF versions (such as `-gdwarf-5` and `-Cdwarf-version=5`) when generating Split DWARF packages (`[dwp]`).

For complete details on stable vs. nightly tradeoffs, shared libraries, and FFI allocators, see [`tools/buckmod/docs/rust-interop.md`](https://github.com/buckmod/buck2/blob/buckmod/tools/buckmod/docs/rust-interop.md) in the Buck2 fork.
