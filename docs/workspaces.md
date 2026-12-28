# C++ workspaces

Run the helper from a Git checkout of [Buckmod](../README.md). It copies
the [C++ template](../templates/cpp), pins the resolver and starter
packages, synchronizes commands and verifies the lock. The generated
project owns its configuration.

## Create a Git workspace

Install Python 3.11 or newer, Git, [DotSlash](https://dotslash-cli.com/)
and a local C++ toolchain. From this checkout, run the following commands
with a new destination directory. The default uses Clang. The final
command also requires an installed GCC on Linux.

```sh
python3 -m tools.bootstrap ../demo
cd ../demo
./buck2 mod graph
./buck2 run //app:app
./buck2 run //app:app -c rules_cppm.compiler=gcc
```

Git is the default. The helper pins the Buckmod checkout's HEAD in
`.buckconfig.d/buckmod`. This commit must be available from the public
Buckmod repository. Use `--resolver-commit <full-commit>` to choose another
published revision. The [starter commits](../templates/git.json) supply
the three Git pins in `MODULE.bzl`. A Git workspace needs no registry
checkout or service. DotSlash downloads Buck2 separately.

Commit the generated project, including `.buckconfig.d/buckmod`,
`MODULE.bzl`, `.buckconfig.d/buckmod-commands` and
`.buckconfig.d/modules.lock`. A fresh checkout can run
`./buck2 run //app:app` immediately. To change a dependency, edit its Git
commit in `MODULE.bzl` and run `./buck2 mod resolve`, then `./buck2 mod check`.
See [Update a project](#update-a-project) to change the resolver.

Libraries can select `toolchains//:asan` to follow the root project's
address sanitizer setting. The [toolchains cell](../templates/cpp/buck/toolchains/workspace.bzl)
exports this alias so dependencies only need access to the shared toolchain.

## Manage workspace commands

The [root configuration](../templates/cpp/.buckconfig) registers the `mod`
group so that resolution works in a fresh workspace. The
[command catalog](../templates/cpp/buck/commands.bzl) maps local provider
aliases to BXL functions. Both starters pass it to `module(commands = COMMANDS, ...)`.
The root C++ toolchain supplies `cpp explain` through `cxx_rules`. Removing
`cpp_devtools` from `dev_deps` disables the other C++ commands.

After adding or removing a provider, run the following from the project root.

```sh
./buck2 mod resolve
./buck/sync-commands
./buck2 mod check
./buck2 cpp --help
```

The [sync script](../templates/cpp/buck/sync-commands) stages the output of
`./buck2 mod commands` outside the configuration directory and replaces
`.buckconfig.d/buckmod-commands` only after successful generation.
Commit the fragment and lock. A change to command names alone needs
only synchronization and verification. A dependency revision update with
the same command bindings needs only resolution and verification.

Buck2 reads command names before loading BXL. Until the fragment is
synchronized, help still lists the previous names. `mod check` detects
stale registrations and conflicting configuration. Run the command or its
leaf help to check the actual provider implementation.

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

For a shared catalog that contains the starter packages, supply the
registry base URL. This selects the exact package versions in
[versions.json](../templates/cpp/versions.json). For a private catalog
containing only your team's libraries, add `--git` to keep the starter
packages on Git. Both workspaces can mix direct sources and versions.

```sh
python3 -m tools.bootstrap ../demo --registry "$REGISTRY_URL"
python3 -m tools.bootstrap ../internal --git --registry "$PRIVATE_URL"
```

In the second project, add an entry such as `"company": "1"` to `deps` in
`MODULE.bzl` and run `./buck2 mod resolve` and `./buck2 mod check`.
The resolver reads the project's registry for this version. The Git pins
still select the C++ rules. Use one registry per workspace.

Commit `.buckconfig.d/registry` alongside the resolver pin, lock, command
fragment and any `versions.json`. The helper prints the snapshot SHA-256.
To create a project from a reviewed snapshot, add `--snapshot "$SHA256"`.
See the [registry protocol](registry.md) for hosting and publication.

## Update a project

Choose one operation per invocation. A plain update reads the saved
registry URL. Pass a new URL to switch catalogs, a digest to select
a snapshot directly or a commit to update only the resolver.

```sh
python3 -m tools.bootstrap ../demo --update
python3 -m tools.bootstrap ../demo --update --registry "$OTHER_URL"
python3 -m tools.bootstrap ../demo --update --snapshot "$SHA256"
python3 -m tools.bootstrap ../demo --update --resolver-commit "$COMMIT"
```

Resolver updates work for Git and snapshot projects. Snapshot updates
leave the resolver pin unchanged. Each operation installs the selected
pin, resolves dependencies, synchronizes commands and checks the lock.
On failure the helper restores the previous pin, lock and command fragment.
Keep builds idle during an update. Project files, dependency selections
and the launcher stay under project control. Review the generated diff.

## Build a snapshot project

Install DotSlash, Python and a local Clang toolchain with libc++, LLD,
clang-scan-deps, clang-format and clang-tidy. The launcher pins a Buck2
build supporting workspace commands, strict mappings and HTTP archive cells.
The [root configuration](../templates/cpp/.buckconfig) binds `mod` to the
bootstrap resolver so it can create the first lock. The lock then makes
the selected toolchain available to `cpp explain` and loads the root's
`cpp_devtools` development dependency for editor and check commands.
Run `./buck2 mod --help` or `./buck2 cpp --help` to list the commands.

```sh
cd ../demo
./buck2 mod resolve
./buck/sync-commands
./buck2 mod check
./buck2 mod graph
./buck2 run //app:app
./buck2 run //app:app -m release
```

Keep the bootstrap pins, root [BUCK](../templates/cpp/BUCK) and lock with
the project. The root package lets Buckmod track the lock as a source
file. A fresh checkout can build directly from the lock. Run `./buck2 mod check`
in CI to catch stale settings. The execution platform may load rule cells
through the root `PACKAGE` during verification. After changing the
manifest or bootstrap pins, replace the entire lock using the commands
above. Use a shared base URL for projects checked out on other machines.

On Linux x86-64, copy [the clangup declaration](../templates/clangup.bzl)
over `../demo/MODULE.bzl` and resolve again to use a pinned Clang
from R2. The example still uses host libraries. With the original
host registration, setting `[rules_cppm] compiler = gcc` in
`.buckconfig.local` selects the installed GCC toolchain.

## Build for Linux with a pinned SDK

Git workspaces can supply [explicit clangup release records](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md#use-direct-sources)
and keep their Git rule pins. The examples in this section use the
registry snapshot for both package versions and SDK metadata.

On a Linux x86-64 glibc host, install the [SDK declaration](../templates/linux-sdk.bzl)
in the local example. It pairs the Clang 23.1.8 compiler with target
libc++ binaries, matching sources and five sysroots. Resolve once and
select a profile on each build. Run these commands from the Buckmod
checkout while the local snapshot is served.

```sh
cp templates/linux-sdk.bzl ../demo/MODULE.bzl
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
`./buck2 cpp explain -m arm --target root//app:app`.

## Run developer tools

Use explicit `root//` labels to identify the consumer's targets from
another cell. The following commands run in the consumer directory.

```sh
./buck2 cpp explain -m release --target root//app:app
./buck2 cpp impact --target root//app:app
./buck2 cpp compdb --target root//app:app
./buck2 cpp prepare --target root//app:app --file main.cc
./buck2 cpp syntax --target root//app:app --deps true
./buck2 cpp check --target root//app:app --deps true
./buck2 cpp fmt --target root//app:app
./buck2 cpp lint --target root//app:app
./buck2 cpp ci --target root//app:app --deps true
```

The IDE queries return JSON with a `path` to a materialized result.
The syntax check returns a list of failed targets. An empty list means
success. The combined Clang check returns one report path per target.
Inspect each report's `data.status` and `data.message` to distinguish
findings from a failed Buck2 command. Use `cpp fmt` or `cpp lint` for
an individual report. Use `cpp ci` in automation to return a nonzero exit
status for syntax errors, formatting differences or lint findings.
