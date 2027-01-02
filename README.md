# Buckmod

Buckmod adds declarative package management, strict cell isolation, and first-class C++20/23 named modules to Buck2 workspaces.

A Buckmod workspace uses two tools that are pinned via [DotSlash](https://dotslash-cli.com/) launchers in the project root:

* **`./buck2`** ([`buckmod/buck2`](https://github.com/buckmod/buck2) fork) — The build system and workspace dependency resolver. It bundles Prelude (including native C++ named module rules, C/C++ editor queries, and stable Rust–C++ linking) together with the `buck2 mod` commands that evaluate `MODULE.bzl` and maintain `.buckconfig.d/modules.lock`. Once a lockfile is committed, a fresh checkout builds with `./buck2` alone.
* **`./buckmod`** (this repository) — The standalone Rust CLI for discovering packages from an HTTP Registry, editing `MODULE.bzl` (`add`, `remove`, `update`), unifying conflicting transitive versions with Minimal Version Selection (`unify`), and syncing exact release records (`sync`). This repository also provides the [Registry publisher](docs/registry.md) and [GitHub Action](publish/action.yml).

---

## Documentation Guide

| Guide | What it covers |
| --- | --- |
| **[Buck2 Fork Features & C++ Modules](docs/buck2-fork.md)** | Everything added in the `buckmod/buck2` fork: `cxx_module` / `cxx_module_binary`, `import std`, P1689 scanning, `[check]` and `[plan]` subtargets, `buck2 mod` commands, HTTP `archive` cells, strict `[cell_mappings]`, `bindable_alias` / `[label_bindings]`, `[bxl_aliases]`, C/C++ IDE queries, and stable Rust–C++ native linking |
| **[Buckmod CLI Reference](docs/cli.md)** | Installing and using `./buckmod` (`add`, `remove`, `update`, `unify`, `outdated`, `sync`), four-part packaging revisions (`A.B.C.R`), and Minimal Version Selection (MVS) |
| **[Dependency Resolution & `MODULE.bzl`](docs/resolution.md)** | `MODULE.bzl` syntax, package identities (`owner/package`) vs canonical cells (`owner.package`), Git/archive/local sources, root `overrides`, `buck2 mod inspect`, lock verification, and recovery |
| **[C++ Workspaces, Presets & SDKs](docs/workspaces.md)** | Creating and updating projects with `buck2-cpp-starter`, build presets and modifiers, pinned Linux `clangup` SDKs, cross-compilation, and `cpp_devtools` BXL workflows |
| **[Workspace Toolchains & Sharing Libraries](docs/toolchains.md)** | Root-owned compiler registration (`rules_cpp_toolchain`) and rules for writing portable libraries consumable via Git or a Registry |
| **[Resolver Data Model](docs/data-model.md)** | `ReleaseRecord` and `SourceRecord` schemas, release lookup, and the internal sections of `.buckconfig.d/modules.lock` |
| **[Registry Protocol & Publishing](docs/registry.md)** | Publishing packages from GitHub Actions via OIDC, multi-package sets, withdrawal, and hosting a private static catalog |

---

## What the Buck2 Fork Adds

The [`buckmod/buck2`](https://github.com/buckmod/buck2) fork tracks upstream Buck2 and adds workspace package management and native language enhancements directly to Buck2 and its bundled Prelude. See **[Buck2 Fork Features & C++ Modules](docs/buck2-fork.md)** for full details and examples.

| Capability | Summary |
| --- | --- |
| **Native `buck2 mod` commands** | Built-in `resolve`, `check`, `graph`, `explain`, `inspect`, and `recover` commands backed by an isolated `MODULE.bzl` evaluator and atomic lockfile updates in `.buckconfig.d/modules.lock`. |
| **C++20/23 Named Modules in Prelude** | `cxx_module` and `cxx_module_binary` rules for Clang and GCC. Uses dynamic P1689 dependency scans to schedule BMIs (`.pcm` / `.gcm`), supports module partitions and `exported_deps` re-exports, compiles `import std;` / `import std.compat;` on demand, and integrates directly with Prelude archives, shared libraries, ThinLTO, Split DWARF, sanitizers, coverage, and `[check]` / `[plan]` subtargets. |
| **HTTP `archive` external cells** | `[external_cells] <name> = archive` downloads and verifies SHA-256 pinned `.tar`, `.tar.gz`, and `.tar.zst` tarballs before package loading so `BUCK` files, `load()`, and `glob()` work without wrapper scripts. |
| **Strict per-cell mappings & canonical names** | `[cell_mappings]` with `strict_cell_mappings = true` scopes each package's build aliases strictly to its direct `deps` and `platform` cells. Every package `owner/pkg` mounts at canonical cell `owner.pkg`, which remains addressable from the CLI for queries and inspection. |
| **Workspace dependency injection (`[label_bindings]`)** | Libraries expose replaceable dependencies with `bindable_alias` (discoverable via `buck2 mod inspect NAME --bindings`). The root workspace can rebind them—even inside transitive dependencies—via `[label_bindings]` in `.buckconfig` or `--bind` on the CLI without modifying upstream files or the lock. |
| **[Workspace target platform](docs/buck2-fork.md#workspace-target-platform)** | Set `[parser] default_target_platform` once for direct builds and configured queries across cells, including new Registry and Git dependencies. |
| **Root-scoped `[bxl_aliases]`** | Short aliases such as `./buck2 bxl compdb` or `./buck2 bxl ci` defined in the root `.buckconfig` and resolved strictly through the root cell's mappings. |
| **C/C++ editor & LSP integration** | Built-in `prelude//cxx/ide.bxl:project` and `:check` queries (plus the `cxx-project` CLI) expose configured per-unit flags, generated header inputs, and named module import/export visibility to editors such as `clice`. |
| **Native Rust and C++ linking on stable Rust** | `system_rust_toolchain` and `rustup_rust_toolchain` support `advanced_unstable_linking = True` with `nightly_features = False`, passing the Rust crate graph directly to the C++ linker without duplicate `staticlib` copies across diamond dependencies. |

---

## Quick Start: Create a C++ Module Workspace

Use [`buck2-cpp-starter`](https://github.com/buckmod/buck2-cpp-starter) to scaffold a C++23 workspace with named modules, compiler presets, and both DotSlash launchers preconfigured.

**Prerequisites:** Git, [DotSlash](https://dotslash-cli.com/), [uv](https://docs.astral.sh/uv/) (for Copier 9.19+), Python 3.11+, and a local C++ toolchain (Clang with `clang-scan-deps`, `libc++`, and `lld` by default; or GCC on Linux via `-c cxx.compiler=gcc`).

Run Copier outside any existing Buck2 workspace (review the template before passing `--trust`, which runs initial lock resolution):

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo

# Verify the lockfile and inspect the dependency graph
./buck2 mod check
./buck2 mod graph

# Build, run, and test the C++23 named module example
./buck2 run //app:app
./buck2 test //...
```

By default, Copier pins published packages from the official Registry (`https://registry.buckmod.dev`). To pin Git commits instead, pass `--data dependency_source=git` to `copier copy`. Commit `.copier-answers.yml`, `buck2`, `buckmod`, `.buckconfig`, `MODULE.bzl`, and `.buckconfig.d/modules.lock` so any fresh checkout can build immediately with `./buck2`.

---

## How Buckmod Workspaces Work

1. **Root owns policy, libraries declare interfaces:** A module is a Buck2 source tree with a `MODULE.bzl` file at its root. The consuming root application chooses toolchains (`toolchains//:cxx`, `toolchains//:modules`), target platforms, build modifiers (`-m release`, `-m asan`), `dev_deps`, BXL aliases, and version `overrides`. Imported libraries build against the root's configured toolchains, and their own `dev_deps` stay private to their standalone checkouts.
2. **Isolated manifest evaluation:** `MODULE.bzl` runs in a dedicated Starlark environment with five predeclared constructors (`module`, `git`, `archive`, `local`, `checkout`) and no `load()` or filesystem reads, allowing Buck2 to resolve the dependency graph before any external cells exist.
3. **One canonical cell per package:** Every package `owner/package` maps to one canonical cell `owner.package` (for example, `buckmod/re2` mounts as `buckmod.re2`, and `buckmod/boost.asio` mounts as `buckmod.boost.asio`). In `BUCK` files you use your own direct alias from `deps` (such as `regex//:re2`), while CLI queries can address any transitive package by its canonical cell (`./buck2 uquery buckmod.re2//...`).
4. **Self-contained lockfile:** `.buckconfig.d/modules.lock` stores both the generated Buck2 cell configuration and structured metadata comments (`# buckmod.package` for downstream consumers, `# buckmod.records` for root replay, and `# buckmod.graph` for offline inspection).

---

## Everyday Commands

`./buck2 mod` manages and inspects the lockfile using the bundled resolver. `./buckmod` talks to a Registry and edits `MODULE.bzl`.

### Inspecting & Verifying (`./buck2 mod`)

| Task | Command |
| --- | --- |
| Verify `modules.lock` and effective config in CI | `./buck2 mod check` |
| Print the locked dependency graph (works offline) | `./buck2 mod graph` (`--json`) |
| Show where a dependency came from and who requested it | `./buck2 mod explain <alias-or-package>` (`--json`) |
| List a package's public targets and `bindable_alias` hooks | `./buck2 mod inspect <alias-or-package>` (`--targets`, `--bindings`, `--json`) |
| Regenerate `modules.lock` after editing Git/local sources | `./buck2 mod resolve` (optionally `--records records.json`) |
| Back up a corrupted lockfile that prevents daemon startup | `./buck2 mod recover` (moves lock to `modules.lock.bak`) |

### Editing Dependencies & Registry Access (`./buckmod`)

By default, editing commands display a unified diff of `MODULE.bzl` and prompt for confirmation before invoking `./buck2 mod resolve` and `./buck2 mod check`. Pass `--dry-run` to preview the patch only, or `-y` / `--yes` in scripts.

| Task | Command |
| --- | --- |
| Add the latest or an exact Registry release | `./buckmod add buckmod/re2` or `./buckmod add buckmod/re2@2026.12.8.1 --as regex` |
| Add a development-only dependency (`dev_deps`) | `./buckmod add buckmod/cpp_devtools --dev` |
| Add a Git, HTTP archive, or local directory dependency | `./buckmod add log --git <url> --rev <sha>` / `--archive <url> --sha256 <hex>` / `--path libs/log` |
| Check available packaging revisions and upstream releases | `./buckmod outdated` (`--json`) |
| Update Registry dependencies (keeps 4-part pins on same upstream) | `./buckmod update` or `./buckmod update regex` |
| Upgrade across upstream versions (for 4-part `A.B.C.R` pins) | `./buckmod update regex --upstream` |
| Update a pinned Git commit or archive digest | `./buckmod update log --rev <new-sha>` / `--sha256 <new-hex>` |
| Unify conflicting transitive Registry requests via MVS `overrides` | `./buckmod unify --dry-run` (add `--upstream` to unify across upstream versions) |
| Remove a direct dependency | `./buckmod remove regex` |
| Import missing Registry records after editing `MODULE.bzl` by hand | `./buckmod sync` (`--offline`, `--snapshot <sha256>`) |

See the **[Buckmod CLI Reference](docs/cli.md)** for full details on version selection, four-part packaging revisions, and MVS unification.

---

## Writing `MODULE.bzl` and `BUCK` Files

### Declaring Dependencies in `MODULE.bzl`

Bind any shared Starlark variables at the top of `MODULE.bzl` and end the file with a single `module(...)` call:

```python
module(
    "app",
    deps = {
        # Exact Registry release (owner/package@version)
        "regex": "buckmod/re2@2026.12.8.1",
        # Pinned Git commit (40-char SHA-1 or 64-char SHA-256)
        "calc": git("https://example.org/calc.git", commit = "0123456789abcdef0123456789abcdef01234567"),
        # Pinned HTTP tarball (.tar, .tar.gz, or .tar.zst)
        "codec": archive(
            "https://example.org/codec-1.0.tar.gz",
            sha256 = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            strip_prefix = "codec-1.0",
            package = "acme/codec",
        ),
        # Workspace-relative directory with its own MODULE.bzl and modules.lock
        "storage": local("libs/storage"),
    },
    dev_deps = {
        "cxx_rules": "buckmod/rules_cpp_toolchain@0.2.1",
        "cpp_devtools": "buckmod/cpp_devtools@0.2.0",
    },
    overrides = {
        # Unify transitive requests on one exact release, or swap in a local tree:
        # - local("vendor/re2") replaces both files and dependency metadata (reads vendor/re2's lock)
        # - checkout("vendor/re2") replaces files only while keeping the locked release's edges
        "buckmod/re2": "2026.12.8.2",
    },
)
```

After editing `MODULE.bzl` by hand, run `./buckmod sync` (if new Registry versions were added) or `./buck2 mod resolve` (for Git, archive, or local edits), followed by `./buck2 mod check`.

### Writing C++ Named Modules

Prelude provides `cxx_module` and `cxx_module_binary` directly in `BUCK` files (`native.cxx_module` and `native.cxx_module_binary` inside Starlark macros). Standard library modules (`import std;` and `import std.compat;`) work out of the box without adding entries to `deps`:

```python
# math/BUCK
cxx_module(
    name = "math",
    srcs = [
        "math.cppm",    # export module math;
        "square.cc",    # module math:square.impl;
    ],
    deps = ["regex//:re2"],          # Private dependency (hidden from consumers' imports)
    exported_deps = ["//core:base"], # Forwarded when math.cppm writes `export import base;`
    visibility = ["PUBLIC"],
)

# app/BUCK
cxx_module_binary(
    name = "app",
    srcs = ["main.cc"],              # import std; import math;
    deps = ["//math:math"],
)
```

Useful module subtargets during development:

```sh
./buck2 build '//app:app[check]'               # Fast Clang -fsyntax-only check with scanned BMIs
./buck2 build '//math:math[plan]' --show-output # Inspect P1689 scan graph and BMI scheduling JSON
./buck2 build '//app:app[object][main.cc]'     # Compile a single translation unit and its prerequisite BMIs
```

See **[Buck2 Fork Features & C++ Modules](docs/buck2-fork.md#c2023-named-modules-in-prelude)** for multi-module libraries, partitions, header validation, toolchain registration, and editor integration.

---

## Adding Buckmod to an Existing Project

1. **Install the launchers:** Download the executable `buck2` DotSlash launcher from [`buckmod/buck2` Releases](https://github.com/buckmod/buck2/releases) (and optionally `buckmod` from [`buckmod/buckmod` Releases](https://github.com/buckmod/buckmod/releases)) into your project root and mark them executable (`chmod +x buck2 buckmod`). See [Pin the Buck2 release](docs/workspaces.md#pin-the-buck2-release) and [Install the CLI](docs/cli.md#install-the-cli).
2. **Register bundled cells in `.buckconfig`:** Configure the root cell, bundled `prelude` and `buckmod` cells, and your `toolchains` cell:

   ```ini
   [cells]
   root = .
   buckmod = .buckmod/buckmod
   prelude = prelude
   toolchains = toolchains
   none = none

   [external_cells]
   buckmod = bundled
   prelude = bundled

   [cell_mappings]
   buckmod = root
   prelude = toolchains,config=prelude,ovr_config=prelude,fbcode=none,fbcode_macros=none,fbsource=none,buck=none
   toolchains = prelude,root

   [build]
   execution_platforms = prelude//platforms:default

   [parser]
   default_target_platform = prelude//platforms:default

   [project]
   ignore = .git, build, .cache, .clice
   ```

   The [workspace target platform](docs/buck2-fork.md#workspace-target-platform) requires Buck2 `2027-01-01.2` or later. For the C++ starter, use `toolchains//config:default` so direct builds of dependency targets pick up the project's SDK. Keep machine-local overrides in `.buckconfig.local`.

3. **Create `MODULE.bzl` and generate the lock:** Add `MODULE.bzl` (starting as simply as `module("my_app")`), then run `./buckmod sync` (for Registry dependencies) or `./buck2 mod resolve` (for Git/archive/local dependencies), verify with `./buck2 mod check`, and commit `MODULE.bzl`, `.buckconfig`, `.buckconfig.d/modules.lock`, and the launchers together.

### BXL aliases

The root `.buckconfig` can bind short names for BXL entry points. Bundled Prelude supplies the [editor queries](docs/workspaces.md#native-editor-integration). Add `fmt` and `explain` only when the corresponding packages are visible in the root cell.

```ini
[bxl_aliases]
ide = prelude//cxx/ide.bxl:project
ide_check = prelude//cxx/ide.bxl:check
fmt = cpp_devtools//check.bxl:fmt
explain = cxx_rules//explain.bxl:explain
```

Pass Buck2 options (`-m`, `-c`) before `--` and BXL script arguments after `--`:

```sh
./buck2 bxl fmt -- --help
./buck2 bxl fmt -m release -- --target root//app:app
```

Remove a dependency's aliases from `[bxl_aliases]` whenever you remove that package from `MODULE.bzl`. Built-in `buck2 mod` commands remain available regardless of `[bxl_aliases]`.

---

## Repository Examples and Tests

This repository includes a self-contained diamond-dependency example (`examples/left` and `examples/right` sharing `examples/common`) as well as test suites for the Rust CLI, resolver contract, and Registry publisher.

### Try the Bundled Example

```sh
./buck2 build //:sample --show-output
./buck2 mod graph
./buck2 mod explain common
./buck2 audit cell --aliases
./buck2 uquery 'deps(common//:data)'
./buck2 mod check
```

To regenerate the sample lock from scratch using explicit release records:

```sh
./buck2 mod resolve --records examples/records.json
./buck2 mod check
```

### Run the Test Suites

```sh
# Rust CLI unit tests and integration suite
cargo test --locked --manifest-path cli/Cargo.toml
cargo build --locked --manifest-path cli/Cargo.toml
python3 cli/tests/test_cli.py -v

# Resolver, source cell, and registry tests
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s registry/tests -v
```

* Set `BUCK2=/abs/path/to/buck2` to test against a locally built Buck2 binary from the fork (for fork maintenance, see [`BUCKMOD.md` in `buckmod/buck2`](https://github.com/buckmod/buck2/blob/buckmod/BUCKMOD.md#maintain-the-branch)).
* Place sibling checkouts of `buck2-cpp-starter`, `rules_cpp_toolchain`, and `cpp_devtools` in a parent directory and set `BUCKMOD_SOURCES=/path/to/parent` to run full cross-repository consumer tests (GCC producer consumed by a Clang application, loopback archive serving, and `BUCKMOD_TEST_GCC=1` / `BUCKMOD_TEST_SDK=1` checks).
* Set `BUCKMOD_TEST_RELEASES` to run the `import std` source-only consumer check (`-k registry_free`), and `BUCKMOD_MTEST` to exercise the inline unit-test fixture (`tests/fixtures/unit`).
