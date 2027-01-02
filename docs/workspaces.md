# C++ Workspaces, Presets, and SDKs

The [`buck2-cpp-starter`](https://github.com/buckmod/buck2-cpp-starter) template scaffolds a C++23 Buckmod workspace with named modules, pinned DotSlash launchers, composable build presets (`rules_cpp_toolchain`), and formatting/linting/IDE BXL scripts (`cpp_devtools`).

---

## Create a workspace

**Prerequisites:** Git, [DotSlash](https://dotslash-cli.com/), [uv](https://docs.astral.sh/uv/) (for Copier 9.19+), Python 3.11+, and a local C++23 toolchain:
* **Clang (default):** Requires `clang++`, `clang-scan-deps`, `libc++`, and `lld` (plus `clang-format` and `clang-tidy` if running style/lint checks).
* **GCC (Linux):** Append `-c cxx.compiler=gcc` to commands, or set `[cxx] compiler = gcc` in `.buckconfig.local`.

Run Copier from a parent directory outside any existing Buck2 workspace. Review the template before passing `--trust`, which executes the template's initial lock resolution task:

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo
./buck2 run //app:app
./buck2 test //...
```

* **Project name:** Defaults to the destination folder name (`demo`). Override it with `--data project_name=calc`.
* **C++ standard:** The default is C++23. If the template offers `cxx_standard`, pass `-d cxx_standard=20` for C++20. The generated `[cxx] standard` setting applies to the workspace toolchain.
* **Dependency source (`registry` vs. `git`):**
  * **Registry (default):** Generates `MODULE.bzl` with exact `owner/package@version` pins (`buckmod/rules_cpp_toolchain` and `buckmod/cpp_devtools`) and passes bundled release records to `./buck2 mod resolve --records` so initialization requires no Registry network call.
  * **Git:** Pass `--data dependency_source=git` to pin Git repository URLs and full commit hashes instead:

    ```sh
    uvx copier copy --trust --defaults --data dependency_source=git gh:buckmod/buck2-cpp-starter demo
    ```

* **Manual review before executing tasks:** Replace `--trust` with `--skip-tasks` to inspect the generated files first. Afterward, run `./buckmod sync` (for Registry workspaces) or `./buck2 mod resolve` (for Git workspaces), followed by `./buck2 mod check`.

### Files to Commit

Commit `.copier-answers.yml`, both launchers, `.buckconfig`, `MODULE.bzl`,
`.buckconfig.d/modules.lock`, `PACKAGE`, and the generated build files, sources,
tests and CI workflow. A fresh checkout can then build directly with `./buck2`.
Keep machine-local settings in `.buckconfig.local`. Ignore the recovery backup
`/modules.lock.bak` in Git. To keep local build and editor caches out of
recursive queries such as `./buck2 test //...`, set
`ignore = .git, build, .cache, .clice` under `[project]` in `.buckconfig`.

---

## Build a Locked Project

```sh
./buck2 mod check
./buck2 mod graph
./buck2 run //app:app
./buck2 run //app:app -m release
./buck2 build //app:app -m release -m symbols -m no_lto
./buck2 test //app:smoke -m asan -m ubsan
```

* **CI lock check:** Always run `./buck2 mod check` in CI **before** any build step (passing the same `-c` / `--config-file` overrides as the build) so unmerged or stale lockfiles fail immediately.
* **Presets and modifiers:** Set workspace defaults in `project_settings` in `buck/rules.bzl`. The initial settings match `debug`. Register aliases such as `debug`, `fastbuild` and `release` in `PACKAGE`. An explicit `-m debug` selects that preset even if the defaults change. Later modifiers override individual axes, so `-m release -m symbols` retains full debug info at `-O2`. See the [configuration model](https://github.com/buckmod/rules_cpp_toolchain/blob/main/README.md#configuration-model).
* **Machine-local settings:** Put host-specific compiler paths or compiler family choices in `.buckconfig.local`:

  ```ini
  [cxx]
  compiler = gcc
  gcc_prefix = /usr
  ```

---

## Configure direct builds of dependencies

[Pin Buck2](#pin-the-buck2-release) at `2027-01-01.2` or later. In the root
`.buckconfig`, replace detector entries that all select the same platform
with one [workspace default](buck2-fork.md#workspace-target-platform).
Keep detector entries for packages that need a different platform.

```ini
[parser]
default_target_platform = toolchains//config:default
```

Use `toolchains//config:default` for the C++ starter. For a standalone
[`port-starter`](https://github.com/buckmod/port-starter) workspace, use
`prelude//platforms:default`. When another workspace imports the port,
the consuming root supplies the platform.

To share compiler defaults across cells, set them in `project_settings`
and register the presets in the root `PACKAGE` with
`cpp_config(targets = SDK.get("targets", {}))`. A `defaults = ["debug"]` argument to `cpp_config`
applies package modifiers only to the root tree. It can override the
toolchain defaults there while a direct build in another cell keeps them.

---

## Select a registry

Use the workspace's [`./buckmod` CLI](cli.md#install-the-cli) to discover packages and import release records from an HTTP Registry:

* **Official Registry (default):** `https://registry.buckmod.dev`
* **Private or mirror Registry:** Set `BUCKMOD_REGISTRY=https://...` or pass `--registry <URL>` on each CLI invocation. The Registry URL is strictly a client download endpoint—it never creates a cell in `modules.lock`.

### Adding or Syncing Registry Packages

* For literal entries in `deps` or `dev_deps`, run `./buckmod add buckmod/re2` (or `./buckmod add buckmod/cpp_devtools --dev`).
* If you edit `MODULE.bzl` by hand (or compute version strings from Starlark variables, as in [`examples/registry/MODULE.bzl`](../examples/registry/MODULE.bzl)), run `./buckmod sync` to fetch and verify the Registry snapshot and update `.buckconfig.d/modules.lock`:

  ```sh
  ./buckmod sync
  ./buck2 mod check
  ./buck2 mod graph
  ./buck2 run //app:app
  ```

* For audited environments, pin an exact snapshot digest with `./buckmod sync --snapshot <64-hex-sha256>`, or reuse a previously verified local cache with `./buckmod sync --offline`.

---

## Share a Library Across Workspaces

Any Buckmod workspace can be consumed as a library by another workspace via Git or a Registry:

1. **In the producer library:**
   * Choose a unique module name in `MODULE.bzl`, such as `module("calc", version = "0.1.0", ...)`.
   * Keep top-level `load()` statements in `PACKAGE` and public `BUCK` files limited to local files and `prelude` (never load `dev_deps` at top level in shared packages; see [Workspace Toolchains](toolchains.md)).
   * Run `./buck2 mod resolve` and `./buck2 mod check` in a standalone checkout of the library. Commit `MODULE.bzl` and `.buckconfig.d/modules.lock` together. For a local dependency, copy the library with this lock into the consumer's source tree. Running the resolver from a nested directory can select the outer workspace.
2. **In the consuming application:**
   * Add the library to `deps` in `MODULE.bzl` (either via Registry `"calc": "acme/calc@0.1.0"` + `./buckmod sync`, or via Git `"calc": git("https://example.org/calc.git", commit = "<40-char-sha>")` + `./buck2 mod resolve`).
   * Inspect its exported targets with `./buck2 mod inspect calc --targets`.
   * Check the platform with `./buck2 cquery 'calc//math:math'` and build the library directly with `./buck2 build calc//math:math`.
   * Depend on `calc//math:math` in `app/BUCK`, write `import math;` in C++, and build `./buck2 run //app:app`. The consumer compiles `calc//math:math` using the **consumer's** configured compiler and flags while ignoring `calc`'s `dev_deps`.
   * For a local dependency, put `"calc": local("vendor/calc", package = "calc")` in the consumer's `deps` and run `./buck2 mod resolve`. To replace an existing dependency across the graph, use [root overrides](resolution.md#source-dependencies).

---

## Pin the Buck2 release

The `./buck2` DotSlash launcher pins Buck2, Prelude and the resolver together.
Choose a [published release](https://github.com/buckmod/buck2/releases) with
a `buck2` asset. The release workflow uploads the launcher after all platform
builds succeed. Download it to a temporary path so a failed download leaves
the current launcher intact.

```sh
tag=2027-01-01.2
curl -fsSL "https://github.com/buckmod/buck2/releases/download/$tag/buck2" -o buck2.new &&
  cat buck2.new
```

After a successful download, review the archive URLs and SHA-256 digests,
then install the launcher and verify the lock.

```sh
chmod +x buck2.new && mv buck2.new buck2
./buck2 --version
./buck2 mod resolve
./buck2 mod check
```

Commit `./buck2` together with any changes to `.buckconfig.d/modules.lock`.

---

## Update a project

Each piece of a workspace can be upgraded independently. Always start from a clean Git working tree and commit `MODULE.bzl`, launchers, and `.buckconfig.d/modules.lock` together:

| What You Are Updating | Command / Procedure |
| --- | --- |
| **Starter template files** | Review the new starter tag, then run `uvx copier update --trust`. Resolve any merge conflicts, run `./buck2 mod check` and `./buck2 test //...`. |
| **Buck2 + Prelude + Resolver** | Replace `./buck2` ([Pin the Buck2 release](#pin-the-buck2-release)), then run `./buck2 mod resolve` and `./buck2 mod check`. |
| **Buckmod CLI** | Replace `./buckmod` ([Install the CLI](cli.md#install-the-cli)) and verify `./buckmod --version` (`modules.lock` does not change). |
| **Registry dependencies** | Run `./buckmod outdated`, preview `./buckmod update --dry-run`, then `./buckmod update`. For four-part `A.B.C.R` pins, add `--upstream` to cross upstream versions. |
| **Transitive Registry conflicts** | Preview MVS root overrides with `./buckmod unify --dry-run` (add `--upstream` for cross-upstream conflicts). Remove obsolete overrides manually when no longer needed. |
| **Git or archive source pins** | Run `./buckmod update <alias> --rev <40-char-sha>` (or `--sha256 <64-char-hex>`), or edit `MODULE.bzl` and run `./buck2 mod resolve`. |
| **Computed Starlark versions** | Edit the variable in `MODULE.bzl`, then run `./buckmod sync` (Registry) or `./buck2 mod resolve` (Git/archive). |

> **Keeping config keys in sync:**
> * If you remove `cpp_devtools` from `dev_deps`, remove its entries from `[bxl_aliases]` in `.buckconfig` at the same time (`explain` comes from `cxx_rules` and can stay).
> * If you use `[label_bindings]` in `.buckconfig`, re-check canonical keys with `./buck2 mod inspect <pkg> --bindings` after renaming or replacing packages, since unmatched canonical labels are ignored silently.

---

## Build for Linux with a pinned SDK

An empty `SDK = {}` in `buck/sdk.bzl` selects the host compiler. On Linux
x86_64 the optional [`clangup` adapter](https://github.com/buckmod/buck2-cpp-starter/tree/main/examples/clangup)
pins the compiler, target sysroots and C++ runtimes for native and cross builds.

### 1. Install the Adapter and Generate SDK Pins

Use the starter revision recorded in `demo/.copier-answers.yml`. From the
`buckmod` checkout, with the starter and `demo` as sibling directories, copy
the adapter into the project.

```sh
# Copy the clangup adapter files into demo/buck/
cp -R ../buck2-cpp-starter/examples/clangup/buck/. ../demo/buck/
```

If `buck/rules.bzl` loads `compiler_inputs` from `:compiler.bzl`, the copy
replaces that adapter directly. For a checkout that loads `:system.bzl`,
follow the matching example's instructions to select `:clangup.bzl`.

Generate `buck/pins.json` from exact `clangup` release identifiers and copy the multi-profile example `sdk.bzl`:

```sh
python3 ../buck2-cpp-starter/examples/clangup/clangup_index.py \
  clang@23.1.8-1 libcxx@23.1.8-1 el7@2026.12.1-1 el8@2026.12.1-1 musl@2026.12.1-1 > ../demo/buck/pins.json
cp examples/registry/linux-sdk.bzl ../demo/buck/sdk.bzl
```

### 2. Build Native, Cross-Compiled, and MSan Targets

The example `linux-sdk.bzl` defines six target profiles (the first profile becomes the default target platform):

| Profile (`-m <name>`) | Target Architecture | C Library Baseline | `libc++` Runtime |
| --- | --- | --- | --- |
| `host` *(default)* | x86_64 EL7 | glibc 2.17 | Prebuilt static |
| `newer` | x86_64 EL8 | glibc 2.28 | Prebuilt shared (deploy `.so` with app) |
| `custom` | x86_64 EL8 | glibc 2.28 | Built from source (static) |
| `arm` | AArch64 EL8 | glibc 2.28 | Prebuilt static |
| `musl` | x86_64 musl | musl 1.2.5 | Prebuilt static |
| `arm_musl` | AArch64 musl | musl 1.2.5 | Prebuilt static |

When a cross-compiled build (such as `-m arm`) runs a C++ code generator on the x86_64 host, Buck2 also needs an **execution SDK**. If multiple profiles match the host CPU/OS (above: `host`, `newer`, and `custom`), select one in `.buckconfig` or `.buckconfig.local` (when only one native profile exists, it is chosen automatically):

```ini
[cxx]
host_sdk = host
```

Now build, cross-compile, or run with MSan (source-built and MSan runtimes require `cmake` and `ninja` on the host):

```sh
cd ../demo
./buck2 mod check
./buck2 run //app:app
./buck2 build //app:app -m arm
./buck2 build //app:app -m msan
./buck2 bxl explain -m arm -- --target root//app:app
```

Changes to `buck/sdk.bzl` or `buck/pins.json` update the Buck2 build graph directly without altering `.buckconfig.d/modules.lock`.

---

## Native editor integration

Bundled Prelude provides [C/C++ project and diagnostic queries](buck2-fork.md#cc-editor-and-lsp-integration).
To run them by hand, add these entries to the root `.buckconfig` if missing.
Both work independently of `cpp_devtools`.

```ini
[bxl_aliases]
ide = prelude//cxx/ide.bxl:project
ide_check = prelude//cxx/ide.bxl:check
```

```sh
./buck2 bxl ide -- --file "$PWD/app/main.cc"
./buck2 bxl ide_check -- --file "$PWD/app/main.cc"
```

The first command materializes generated inputs and prints the path to the
project JSON. The second reports diagnostic files for the owning targets.
The toolchain must support the `[check]` subtarget.

In a trusted workspace, a clice build with Buck2 auto-discovery recognizes
`.buckconfig` beside an executable `./buck2`. Open the project directory
in the editor. clice calls the Prelude entry points directly, refreshes the
graph when tracked build files or generator inputs change, and runs checks
on save.

Explicit build rules take priority. Otherwise, clice looks for
`compile_commands.json` in the root and its immediate subdirectories before
trying Buck2. To select Buck2 explicitly or give project-wide commands such
as `clice index` a target, add a rule to `clice.toml`.

```toml
[[rules]]
buck2 = { targets = ["root//app:app"], modifiers = ["release"] }
```

Use `buck2 = {}` for per-file discovery with the workspace defaults.

---

## Run Developer Tools (BXL)

The starter's `.buckconfig` binds short `[bxl_aliases]` to `rules_cpp_toolchain` (`explain`) and `cpp_devtools`. Because BXL scripts execute from their own cells, qualify workspace targets with `root//` and pass Buck2 modifiers (`-m`) **before** `--`:

| Command | Purpose |
| --- | --- |
| `./buck2 bxl explain -m release -- --target root//app:app` | Inspect resolved compiler, flags, LTO/sanitizer settings, and selected C++ runtime. |
| `./buck2 bxl compdb -- --target root//app:app` | Export `compile_commands.json` for database-based tools. Pass `--source-only true` to omit Buck2 BMI flags for editors that scan modules themselves. |
| `./buck2 bxl prepare -- --target root//app:app --file main.cc` | Materialize generated headers/BMIs and print exact compile inputs for one file. |
| `./buck2 bxl impact -- --target root//app:app` | Report module dependency and rebuild impact structure. |
| `./buck2 bxl syntax -- --target root//app:app --deps true` | Build Clang `[check]` (`-fsyntax-only`) across the target and dependencies; empty list = pass. |
| `./buck2 bxl fmt -- --target root//app:app` | Run `clang-format` check and write a JSON report path. |
| `./buck2 bxl lint -- --target root//app:app` | Run `clang-tidy` with header depfile validation (Clang configuration required). |
| `./buck2 bxl check -- --target root//app:app --deps true` | Run combined syntax, formatting, and lint report generation. |
| `./buck2 bxl ci -- --target root//app:app --deps true` | CI gate: exits **nonzero** on any syntax error, formatting diff, or lint finding. |

> **Note:** Individual `fmt`, `lint`, and `check` BXL queries succeed as BXL runs and record findings inside their output JSON (`data.status` and `data.message`) so tooling can inspect reports; always use `bxl ci` when you want CI to fail on findings. For native LSP integration (`prelude//cxx/ide.bxl`), see [C/C++ Editor and LSP Integration](buck2-fork.md#cc-editor-and-lsp-integration).
