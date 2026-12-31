# C++ workspaces

The [standalone C++ starter](https://github.com/buckmod/buck2-cpp-starter) owns the application,
module example, DotSlash launchers and toolchain setup. Buckmod resolves
dependencies and verifies workspace configuration.

## Create a workspace

Install Git, [DotSlash](https://dotslash-cli.com/), [uv](https://docs.astral.sh/uv/),
Python 3.11+ and a local C++ toolchain. The default uses Clang with libc++, LLD and
clang-scan-deps. Run Copier from the parent of a new project directory.
Review the selected template before granting `--trust`. Copier runs the
bundled resolver and checks the resulting lock.

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo
./buck2 run //app:app
./buck2 test //...
```

The destination directory supplies the module name. Pass
`--data project_name=calc` to choose another. On Linux, append
`-c cxx.compiler=gcc` to run or test with GCC.

The default `dependency_source=registry` renders literal release selectors.
Copier passes the template's exact release records to
`./buck2 mod resolve --records`. Use `./buck2` to verify the lock and
fetch the archives. Run `./buckmod` for later [registry updates](#select-a-registry).

For a workspace pinned to Git commits, use the following command.

```sh
uvx copier copy --trust --defaults --data dependency_source=git gh:buckmod/buck2-cpp-starter demo
```

Copier remembers the selection across updates. If you use `--skip-tasks`,
review the files and run `./buckmod sync` for Registry or `./buck2 mod resolve`
for Git. Then run `./buck2 mod check`.

Both project types include two launchers. Use `./buck2` to build and
resolve dependencies, and `./buckmod` to edit them. DotSlash downloads
each tool on first use. The starter declares its toolchain rules and
developer tools as `dev_deps` in `MODULE.bzl`. Commit `.copier-answers.yml`,
both launchers, the configuration, the manifest and `.buckconfig.d/modules.lock`.
New checkouts build directly. For template
updates between tags, run `uvx copier update --trust` in a clean Git
worktree after reviewing the target revision. Check the diff and rerun
the workspace tests.

The starter owns modifier aliases and chooses the compiler. See
[workspace toolchains](toolchains.md) for the registration files and the
platform targets available to libraries.

## Select developer tools

The [root configuration](https://github.com/buckmod/buck2-cpp-starter/blob/main/.buckconfig)
defines short BXL names in `[bxl_aliases]`. Use `./buck2 bxl compdb -- --help`
to inspect the selected provider. Remove aliases for a deleted tool when
editing the manifest. The toolchain supplies `explain` independently.
The native `mod` commands are available even before any provider is selected.

## Share a library through Git

Choose a unique `module()` name such as `calc` in the library's
`MODULE.bzl`. The platform defaults expose `prelude` and `toolchains`.
The library's `PACKAGE` loads only local configuration data and Prelude.
The root project chooses the toolchains and developer tools. Check
`./buck2 targets calc//...` in a separate consumer to catch unguarded
loads of the producer's development dependencies.
Commit the library after resolving and checking its lock.

Add the following entry inside the consumer's `deps` dictionary. Use the
library's actual name, Git URL and full commit.

```python
"calc": git("https://example.org/calc.git", commit = "<40-character commit>"),
```

Run `./buck2 mod resolve` and `./buck2 mod check`. In `app/BUCK`, change
`//math:math` to `calc//math:math`. Keep `import math;` in the application
and run `./buck2 run //app:app`. This exercises the library's build files
and public target visibility as well as the lock. A local checkout can
replace the Git source through a [root override](https://github.com/buckmod/buckmod/blob/main/docs/resolution.md#source-dependencies).

## Select a registry

Run the project's [Buckmod CLI](cli.md#install-the-cli) from the
workspace root. The default catalog is
`https://registry.buckmod.dev`. For a private catalog set `BUCKMOD_REGISTRY`
or pass `--registry URL` to each import. The endpoint belongs to the client.
The root manifest selects packages by `owner/package@version`.

Use `./buckmod add` for a literal entry in `deps` or `dev_deps`. For a
computed selector, edit its binding in `MODULE.bzl` and run `./buckmod sync`.
Both paths verify the catalog and pass [release records](data-model.md#release-lookup)
to the bundled resolver. The lock retains the records needed to replay that
selection. The first build can still fetch archives from their source URLs.

For example, to import the published releases in the
[example manifest](../examples/registry/MODULE.bzl), select the versions
in your own project's `dev_deps`. Keep the project name and aliases.

```sh
./buckmod sync
./buck2 mod check
./buck2 mod graph
./buck2 run //app:app
```

Review and commit the updated manifest and lock.

## Pin the Buck2 release

The starter provides an executable `buck2` file. To add Buckmod to another
project or upgrade Buck2 independently, download the `buck2` launcher from
a specific [fork release](https://github.com/buckmod/buck2/releases).
For example, run the following from the workspace root.

```sh
tag=2026-12-15.2
curl -fsSL "https://github.com/buckmod/buck2/releases/download/$tag/buck2" -o buck2
chmod +x buck2
./buck2 --version
./buck2 mod --help
```

Review the archive URLs and SHA-256 digests and commit the executable
launcher. DotSlash downloads the matching Linux x86_64, Linux ARM64 or
macOS ARM64 archive and caches it locally. The binary includes Prelude,
the C++ module rules and Buckmod. Compiler selection and target SDKs
remain [workspace settings](toolchains.md).

## Update a project

Choose the input you want to change. Run these commands in the project.

| Input | How to update |
| --- | --- |
| Template files | Review the new tag, then run `uvx copier update --trust` from a clean checkout. |
| Buck2, Prelude and the resolver | Replace the [DotSlash launcher](#pin-the-buck2-release) and check `./buck2 mod --help`. |
| Buckmod CLI | Replace the [CLI launcher](cli.md#install-the-cli) and check `./buckmod --version`. |
| Git entry in `deps` or `dev_deps` | Pass a full commit to `./buckmod update NAME --rev COMMIT`. Git pins appear as `pinned` in `./buckmod outdated`. |
| Literal registry versions | Inspect `./buckmod outdated` and preview `./buckmod update --dry-run`. For [four-part pins](cli.md#choose-a-registry-version), use `./buckmod update NAME --upstream` to allow an upstream upgrade. |
| Conflicting registry requests | Preview [root overrides](cli.md#unify-version-requests) with `./buckmod unify --dry-run`. Add `--upstream` to consider conflicts across upstream releases. Review existing overrides separately. |
| Shared bindings in `MODULE.bzl` | Edit the source of the value. For missing registry records, run `./buckmod sync`. |

The [editor](cli.md) resolves and checks accepted edits. After changing
`./buck2` or editing direct sources by hand, run `./buck2 mod resolve`
and `./buck2 mod check`. Check any `[label_bindings]` keys against
`./buck2 mod inspect NAME --bindings`. Buck2 matches these labels exactly,
so an outdated cell name can silently select the default dependency.
Review and commit the changed inputs and lock together.

For an audited import run `./buckmod sync --snapshot SHA256`.
The digest identifies the download only. The client
restores its own writes on verification failure and preserves detected concurrent edits.
Keep builds idle during an update and review the resulting diff.

## Build a locked project

Install DotSlash, Git, Python 3.11+ and a local Clang toolchain with libc++,
LLD and clang-scan-deps. For style checks also install clang-format and clang-tidy. The `./buck2` launcher pins a Buck2
build with bundled Buckmod, strict mappings and HTTP archive cells.
Run `./buck2 mod --help` to inspect the native commands. The lock supplies
the cells used by the project's BXL aliases.

```sh
cd ../demo
./buck2 mod check
./buck2 mod graph
./buck2 run //app:app
./buck2 run //app:app -m release
```

Run `./buck2 mod check` in CI before any lock generation so stale
settings fail the check. Use the same configuration overrides as the build.

The [configuration model](https://github.com/buckmod/rules_cpp_toolchain/blob/main/README.md#configuration-model)
explains how to override individual settings. Add `-m symbols`
after `-m release` to debug an optimized application. The starter uses
an installed compiler by default. To select GCC, set the
following in `.buckconfig.local`.

```ini
[cxx]
compiler = gcc
```

## Build for Linux with a pinned SDK

The root project chooses [SDK profiles](toolchains.md#use-direct-sources).
For a Linux x86-64 host, start in the Buckmod checkout with sibling
`buck2-cpp-starter` and `demo` directories. In `demo`, install the
[optional adapter](https://github.com/buckmod/buck2-cpp-starter/tree/main/examples/clangup) from the matching starter revision.

```sh
cp -R ../buck2-cpp-starter/examples/clangup/buck/. ../demo/buck/
```

Change the `compiler_inputs` load in `../demo/buck/rules.bzl` to
`load(":clangup.bzl", "compiler_inputs")`. From the Buckmod checkout,
generate the pins and install the example profiles. Review and commit
the adapter, bindings and SDK files together.

```sh
python3 ../buck2-cpp-starter/examples/clangup/clangup_index.py \
  clang@23.1.8-1 libcxx@23.1.8-1 el7@2026.12.1-1 el8@2026.12.1-1 musl@2026.12.1-1 > ../demo/buck/pins.json
cp examples/registry/linux-sdk.bzl ../demo/buck/sdk.bzl
cd ../demo
./buck2 mod check
./buck2 run //app:app
./buck2 build //app:app -m arm
```

| Profile | Target | C library baseline | C++ runtime |
| --- | --- | --- | --- |
| `host` (default) | x86-64 EL7 | glibc 2.17 | Static |
| `newer` | x86-64 EL8 | glibc 2.28 | Shared |
| `custom` | x86-64 EL8 | glibc 2.28 | Static, built from source |
| `arm` | AArch64 EL8 | glibc 2.28 | Static |
| `musl` | x86-64 musl | musl 1.2.5 | Static |
| `arm_musl` | AArch64 musl | musl 1.2.5 | Static |

Linkage here applies to the C++ runtime. Deploy the matching shared
libraries with `newer`. The `host` and `newer` profiles use the same
prebuilt runtime because its metadata declares compatibility
with the two sysroots. Their headers and ABI baselines come from distinct
sysroots. The first profile selects the default **target** SDK.

A build that runs a C++ code generator also needs an **execution** SDK.
This example has three matching x86-64 GNU profiles. Select one in the
root `.buckconfig` or `.buckconfig.local` so that the generator runs on
the host even with `-m arm`. A single matching profile is selected automatically.

```ini
[cxx]
host_sdk = host
```

Use `-m custom` to request a source build explicitly. On the default GNU
profile `-m msan` selects an instrumented runtime built from the pinned
source archive and the prebuilt compiler runtime. Source builds require CMake
and Ninja. See the chosen profile with
`./buck2 bxl explain -m arm -- --target root//app:app`.

## Run developer tools

Use explicit `root//` labels to identify the consumer's targets from
another cell. The following commands run in the consumer directory.

```sh
./buck2 bxl explain -m release -- --target root//app:app
./buck2 bxl impact -- --target root//app:app
./buck2 bxl compdb -- --target root//app:app
./buck2 bxl prepare -- --target root//app:app --file main.cc
./buck2 bxl syntax -- --target root//app:app --deps true
./buck2 bxl check -- --target root//app:app --deps true
./buck2 bxl fmt -- --target root//app:app
./buck2 bxl lint -- --target root//app:app
./buck2 bxl ci -- --target root//app:app --deps true
```

The IDE queries return JSON with a `path` to a materialized result.
The syntax check returns a list of failed targets. An empty list means
success. The combined Clang check returns one report path per target.
Inspect each report's `data.status` and `data.message` to distinguish
findings from a failed Buck2 command. Use `bxl fmt` or `bxl lint` for
an individual report. Use `bxl ci` in automation to return a nonzero exit
status for syntax errors, formatting differences or lint findings.
