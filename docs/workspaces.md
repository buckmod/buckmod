# C++ workspaces

The [standalone C++ starter](https://github.com/buckmod/buck2-cpp-starter) owns the application,
module example, DotSlash launcher and toolchain setup. Buckmod resolves
dependencies and verifies workspace configuration.

## Create a Git workspace

Install Git, [DotSlash](https://dotslash-cli.com/), [uv](https://docs.astral.sh/uv/)
and a local C++ toolchain. The default uses Clang with libc++, LLD and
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

The launcher pins Buck2 and its bundled resolver. The starter declares
the three rule packages in `MODULE.bzl`. Commit `.copier-answers.yml`, the
launcher, configuration, manifest and
`.buckconfig.d/modules.lock`. New checkouts build directly. For template
updates between tags, run `uvx copier update --trust` in a clean Git
worktree after reviewing the target revision. Check the diff and rerun
the workspace tests.

Libraries can select `toolchains//:asan` to follow the root project's
address sanitizer setting. The [toolchains cell](https://github.com/buckmod/buck2-cpp-starter/blob/v0.4.0/buck/toolchains/workspace.bzl)
exports this alias so dependencies only need access to the shared toolchain.

## Select developer tools

The [root configuration](https://github.com/buckmod/buck2-cpp-starter/blob/v0.4.0/.buckconfig)
defines short BXL names in `[bxl_aliases]`. Use `./buck2 bxl compdb -- --help`
to inspect the selected provider. Remove aliases for a deleted tool when
editing the manifest. The toolchain supplies `explain` independently.
The native `mod` commands are available even before any provider is selected.

## Share a library through Git

Choose a unique `module()` name such as `calc` in the library's
`MODULE.bzl`. Keep the starter's `rules_cppm` dependency and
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

For a literal dependency, the [Rust client](cli.md) can select a release
and import its records in one operation.

```sh
buckmod -C ../demo --registry "$REGISTRY_URL" add acme/fmt@1
```

For declarations that use a shared version file or register a toolchain,
use the [bootstrap client](../tools/bootstrap.py) from a Buckmod checkout
with Python 3.11 or newer. The following examples assume the generated
project is in `../demo`. For standalone libraries that omit the project
launcher, set `BUCK2` to an absolute path to the patched client or install
it as `buck2` on `PATH`. First add an exact version such as
`"fmt": "acme/fmt@1"` to `deps` in `MODULE.bzl`. Then import its records.

```sh
python3 -m tools.bootstrap ../demo --registry "$REGISTRY_URL"
```

The client verifies the downloaded index once. It uses `mod requests` to
look up just the records the graph requires. Commit the updated declaration and lock. Buck2 needs only the
resolver and the locked records to replay this choice. Fetching a package
archive for the first build still requires access to its source URL.

To switch a fresh starter to the official C++ packages, run these commands
from a reviewed Buckmod checkout.
The [example manifest](../examples/registry/MODULE.bzl) and
[version list](../examples/registry/versions.json) then select the published
modules, toolchain and developer tools.

```sh
cp examples/registry/MODULE.bzl examples/registry/versions.json ../demo/
python3 -m tools.bootstrap ../demo --registry https://registry.buckmod.dev
(cd ../demo && ./buck2 mod graph && ./buck2 run //app:app)
```

The copy step replaces the starter manifest. For an existing project, edit
only the dependencies you want to switch and keep the project's own name.
Commit the updated manifest, any version list
and the lock.

## Update a project

Run `buckmod outdated` to inspect direct pins. Use `buckmod update` to
review all proposed registry upgrades, or name the dependencies to change
together. The [dependency editor](cli.md) also accepts a new Git commit
with `buckmod update NAME --rev COMMIT`. It runs resolution and verification
when you accept a change.

After editing `MODULE.bzl` by hand, run `./buck2 mod resolve` and `./buck2 mod check`.
When an exact release is missing, import it from the trusted endpoint.
Supply the URL for each import. Upgrade the launcher to change the resolver.

```sh
python3 -m tools.bootstrap ../demo --registry "$REGISTRY_URL"
```

For an audited import, the HTTP client also accepts `--snapshot SHA256`
alongside the URL. The digest identifies the download only. The client
restores the previous lock if verification fails.
Keep builds idle during an update and review the resulting diff.

## Build a locked project

Install DotSlash, Python and a local Clang toolchain with libc++, LLD,
clang-scan-deps, clang-format and clang-tidy. The launcher pins a Buck2
build with bundled Buckmod, strict mappings and HTTP archive cells.
Run `./buck2 mod --help` to inspect the native commands. The lock supplies
the cells used by the project's BXL aliases.

```sh
cd ../demo
./buck2 mod resolve
./buck2 mod check
./buck2 mod graph
./buck2 run //app:app
./buck2 run //app:app -m release
```

Commit the lock. A fresh checkout can build directly
from the lock. Run `./buck2 mod check` in CI to catch stale settings.
Buckmod reads the lock as a tracked file before loading build targets.
After changing the manifest or launcher, regenerate the lock
with the commands above. Use a shared base URL for other machines.

For the SDK examples below, copy `clangup.bzl` from a reviewed
`rules_cpp_toolchain` checkout to `../demo/buck/clangup.bzl` and commit it.
The root loads this adapter before package cells are available.
On Linux x86-64, copy [the clangup declaration](../examples/registry/clangup.bzl)
over `../demo/MODULE.bzl`, keep the example `versions.json` and repeat the import to use a pinned Clang
from R2. The example still uses host libraries. With the original
host registration, setting `[rules_cppm] compiler = gcc` in
`.buckconfig.local` selects the installed GCC toolchain.

## Build for Linux with a pinned SDK

Git workspaces can supply [explicit clangup release records](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md#use-direct-sources)
and keep their Git rule pins. The examples in this section use the
registry client to import both package versions and SDK metadata.

On a Linux x86-64 glibc host, install the [SDK declaration](../examples/registry/linux-sdk.bzl)
in the local example. It pairs the Clang 23.1.8 compiler with target
libc++ binaries, matching sources and five sysroots. Resolve once and
select a profile on each build. Run these commands from the Buckmod
checkout with a registry serving the requested releases.

```sh
cp examples/registry/versions.json ../demo/
cp examples/registry/linux-sdk.bzl ../demo/MODULE.bzl
python3 -m tools.bootstrap ../demo --registry "$REGISTRY_URL"
cd ../demo
./buck2 mod resolve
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
