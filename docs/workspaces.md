# C++ workspaces

The [standalone C++ starter](https://github.com/buckmod/buck2-cpp-starter) owns the application,
module example, DotSlash launcher and toolchain setup. Buckmod resolves
dependencies and verifies workspace configuration.

## Create a Git workspace

Install Git, [DotSlash](https://dotslash-cli.com/), [uv](https://docs.astral.sh/uv/),
Python 3.11+ and a local C++ toolchain. The default uses Clang with libc++, LLD and
clang-scan-deps. Run Copier from the parent of a new project directory.
Review the selected template before granting `--trust`. It runs
`./buck2 mod resolve` and `./buck2 mod check`.

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo
./buck2 run //app:app
./buck2 test //...
```

The destination directory supplies the module name. Pass
`--data project_name=calc` to choose another. For a manual review use
`--skip-tasks` instead of `--trust`, inspect the files and run the
two setup commands yourself. On Linux, append
`-c rules_cppm.compiler=gcc` to run or test with GCC.

For a reproducible starting point, pass `--vcs-ref v0.5.1` before the
template URL. This tag pins `2026-12-15-clangup.3` for Linux x86-64,
Linux ARM64 and macOS ARM64. Check `.copier-answers.yml` for the template
revision and `./buck2 --version` for the running client.

The launcher pins Buck2 and its bundled resolver. The starter declares
the three rule packages in `MODULE.bzl`. Commit `.copier-answers.yml`, the
launcher, configuration, manifest and
`.buckconfig.d/modules.lock`. New checkouts build directly. For template
updates between tags, run `uvx copier update --trust` in a clean Git
worktree after reviewing the target revision. Check the diff and rerun
the workspace tests.

Libraries can select `toolchains//:asan` to follow the root project's
address sanitizer setting. The [toolchains cell](https://github.com/buckmod/buck2-cpp-starter/blob/main/buck/toolchains/workspace.bzl)
exports this alias so dependencies only need access to the shared toolchain.

## Select developer tools

The [root configuration](https://github.com/buckmod/buck2-cpp-starter/blob/main/.buckconfig)
defines short BXL names in `[bxl_aliases]`. Use `./buck2 bxl compdb -- --help`
to inspect the selected provider. Remove aliases for a deleted tool when
editing the manifest. The toolchain supplies `explain` independently.
The native `mod` commands are available even before any provider is selected.

## Share a library through Git

Choose a unique `module()` name such as `calc` in the library's
`MODULE.bzl`. Keep the starter's `package = "buckmod/rules_cppm"` Git pin and
`platform = ["prelude", "toolchains"]` declaration. The library's `PACKAGE` loads
`@toolchains//:config.bzl` before it checks whether this is the root.
Only the consuming root registers toolchains and developer tools.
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

Install the [Rust client](cli.md) with `cargo install --locked --path cli`
from a Buckmod checkout. The remaining examples assume the project is
in `../demo` next to that checkout. The default catalog is
`https://registry.buckmod.dev`. For a private catalog set `BUCKMOD_REGISTRY`
or pass `--registry URL` to each import. The endpoint belongs to the client.
The root manifest selects packages by `owner/package@version`.

Use `buckmod add` for a literal entry in `deps` or `dev_deps`. For a
shared version file or toolchain registration, edit the declaration and
run `buckmod sync`. Both paths verify the catalog and pass it to the
bundled resolver. The lock retains the records needed to replay that
selection. The first build can still fetch archives from their source URLs.

To switch a fresh starter to the official C++ packages, run these commands
from a reviewed Buckmod checkout.
The [example manifest](../examples/registry/MODULE.bzl) and
[version list](../examples/registry/versions.json) then select the published
modules, toolchain and developer tools.

```sh
cp examples/registry/MODULE.bzl examples/registry/versions.json ../demo/
buckmod -C ../demo sync
(cd ../demo && ./buck2 mod check && ./buck2 mod graph && ./buck2 run //app:app)
```

The copy step replaces the starter manifest. For an existing project, edit
only the dependencies you want to switch and keep the project's own name.
Commit the updated manifest, version list and lock.

## Update a project

Choose the input you want to change. Run these commands in the project.

| Input | How to update |
| --- | --- |
| Template files | Review the new tag, then run `uvx copier update --trust` from a clean checkout. |
| Buck2, Prelude and the resolver | Replace the [DotSlash launcher](https://github.com/buckmod/clangup/blob/main/docs/toolchains.md#installing-host-build-tools) and check `./buck2 mod --help`. |
| Git entry in `deps` or `dev_deps` | Pass a full commit to `buckmod update NAME --rev COMMIT`. Git pins appear as `pinned` in `buckmod outdated`. |
| Literal registry versions | Inspect `buckmod outdated` and preview `buckmod update --dry-run`. Run `buckmod update` to review and accept. |
| Shared `versions.json` or toolchain registration | Edit the source of the value. For missing registry records, run `buckmod sync`. |

The [editor](cli.md) resolves and checks accepted edits. After changing
the launcher or editing direct sources by hand, run `./buck2 mod resolve`
and `./buck2 mod check`. Review and commit the changed inputs and lock together.

For an audited import run `buckmod sync --snapshot SHA256`.
The digest identifies the download only. The client
restores its own writes on verification failure and preserves detected concurrent edits.
Keep builds idle during an update and review the resulting diff.

## Build a locked project

Install DotSlash, Git, Python 3.11+ and a local Clang toolchain with libc++,
LLD and clang-scan-deps. For style checks also install clang-format and clang-tidy. The launcher pins a Buck2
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

The starter includes `buck/clangup.bzl` from its pinned toolchain revision.
The root loads it before package cells are available. When updating the
toolchain, review the adapter at the same revision and update both together.
On Linux x86-64 the [compiler example](../examples/registry/clangup.bzl)
pins Clang from R2 and uses host libraries. To try it with a catalog
that includes the requested Clang record, use the example as `MODULE.bzl`,
keep `versions.json` and repeat the import. With the starter's default
registration, select an installed GCC in `.buckconfig.local`.

```ini
[rules_cppm]
compiler = gcc
```

## Build for Linux with a pinned SDK

Git workspaces can supply [explicit clangup release records](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md#use-direct-sources)
and keep their Git rule pins. The examples in this section use the
registry client to import both package versions and SDK metadata.
Set `REGISTRY_URL` to a catalog containing those records. A registry can
serve the three rules packages without any SDK records. In that case use
the direct release converter with the starter's Git pins.

On a Linux x86-64 glibc host, install the [SDK declaration](../examples/registry/linux-sdk.bzl)
in the local example. It pairs the Clang 23.1.8 compiler with target
libc++ binaries, matching sources and five sysroots. Resolve once and
select a profile on each build. Run these commands from the Buckmod
checkout with a registry serving the requested releases.

```sh
cp examples/registry/versions.json ../demo/
cp examples/registry/linux-sdk.bzl ../demo/MODULE.bzl
buckmod -C ../demo sync --registry "$REGISTRY_URL"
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
[rules_cppm]
host_sdk = host
```

Use `-m custom` to request a source build explicitly. On the default GNU
profile `-m msan` selects an instrumented runtime built from the locked
sources and the prebuilt compiler runtime. Source builds require CMake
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
