# Workspace toolchains

A library needs a compiler when developed on its own. When another
workspace imports that library, its objects and module interfaces must
use the consuming workspace's configuration. Buckmod therefore resolves
the toolchain alongside ordinary dependencies and gives the root
exclusive control over registration. Buck2 selects configured targets
and schedules downloads and compilation.

## Share a library through Git

The [Git starter](workspaces.md#create-a-git-workspace)
registers the C++ role in the root. When publishing a library, use a
unique module name and include `platform = ["prelude", "toolchains"]`
in `module()`. The library's `PACKAGE` loads `@toolchains//:config.bzl`
before the guard inside `cpp_config` runs. The BUCK files also need
their own direct dependency on `rules_cppm`. Keep the standalone
`toolchains` and `dev_deps` registrations in the same manifest.

For example, if a library declares `module("calc", ...)` and exports
`//math:math`, add `"calc": git(...)` to the application's `deps` and
use `calc//math:math` in the importing BUCK target. Resolve and check
the application lock, then build the importer. A library can use
`toolchains//:asan` from the starter in a `select` expression. The alias
keeps the root's constraint labels private.

## Use direct sources

Place the three checkouts under `vendor/`. Point each cell at the directory
containing its committed `.buckconfig.d/modules.lock`. A pinned archive can select the same
directory using `strip_prefix`. Keep the root configuration and toolchain
files described below. Map `buckmod = root` in `[cell_mappings]`.

```python
load("@buckmod//:defs.bzl", "local", "module", "toolchain")

manifest = module(
    "app",
    platform = ["prelude", "toolchains"],
    deps = {"rules_cppm": local("vendor/rules_cppm", package = "buckmod/rules_cppm")},
    dev_deps = {"cpp_devtools": local("vendor/cpp_devtools", package = "buckmod/cpp_devtools")},
    toolchains = [toolchain("buckmod/rules_cpp_toolchain", local("vendor/rules_cpp_toolchain"))],
)
```

The compiler and query cells require the same `rules_cppm` version. The
direct source declares that version and supplies the shared providers.
The installed compiler is the default. To pin a Linux SDK directly, use
the [release converter](../tools/clangup_index.py) from a sibling Buckmod
checkout. Run it from the project root. It downloads metadata for these
three components. Buck2 downloads the selected archives when needed.

```sh
python3 ../buckmod/tools/clangup_index.py \
    clang@23.1.8-1 libcxx@23.1.8-1 el7@2026.12.1-1 > releases.json
```

The starter includes `buck/clangup.bzl`. For a custom workspace copy it
from the selected rules_cpp_toolchain revision. Commit the adapter because the
resolver loads the manifest before creating the toolchain cell.
Load `load("//:releases.json", releases = "value")` and
`load("//buck:clangup.bzl", "clangup", "sdk")` at the top
of the manifest. Replace the compiler registration with the following
expression. Explicit records supply the entire catalog for that registration.
Commit `releases.json` alongside the lock. In a Git starter keep the
existing `git(...)` value as `rules` in place of `local(...)` below.
Set `module_name` to the same package identity as the original registration.

```python
clangup(
    module_name = "buckmod/rules_cpp_toolchain",
    rules = local("vendor/rules_cpp_toolchain"),
    releases = releases,
    compiler = "clang@23.1.8-1",
    runtime = "libcxx@23.1.8-1",
    host = "x86_64-unknown-linux-gnu",
    targets = {"host": sdk("x86_64-unknown-linux-gnu", "el7@2026.12.1-1")},
)
```

Verify both the provider and the target configuration in the project.

```sh
./buck2 mod resolve
./buck2 mod check
./buck2 mod explain cxx_rules
./buck2 bxl explain -- --target root//app:app
```

## Register a toolchain from a registry

The root maps `toolchains` to a project directory, for example
`buck/toolchains`. Keep the resolver and Prelude definitions from
the [bootstrap example](../README.md#add-buckmod-to-a-project). Leave the
`toolchains` mapping row to the resolver. For an installed compiler the
root declaration can be as small as the following example.

```python
load("@buckmod//:defs.bzl", "module", "toolchain")

manifest = module(
    "app",
    platform = ["prelude", "toolchains"],
    deps = {"rules_cppm": "buckmod/rules_cppm@0.9.3"},
    dev_deps = {"cpp_devtools": "buckmod/cpp_devtools@0.1.3"},
    toolchains = [toolchain("buckmod/rules_cpp_toolchain", "0.1.2")],
)
```

Run `buckmod sync` from the project root to import these package records.
The registry reads the public record from each producer's committed
`.buckconfig.d/modules.lock`. The same `rules_cppm` cell supplies the providers read by
the compiler, library and developer tools.

| Record | Additional fields |
| --- | --- |
| `buckmod/rules_cppm@0.9.3` | `"platform": ["prelude", "toolchains"]` |
| `buckmod/rules_cpp_toolchain@0.1.2` | `"toolchain": "cxx", "deps": {"rules_cppm": "buckmod/rules_cppm@0.9.3"}, "platform": ["prelude", "toolchains"]` |
| `buckmod/cpp_devtools@0.1.3` | `"dev_only": true, "deps": {"rules_cppm": "buckmod/rules_cppm@0.9.3"}, "platform": ["prelude", "toolchains"]` |

The resolver rejects two implementations of the same role. A project
can register distinct roles together. `toolchains//` sees the root,
Prelude and the registered rule packages. Each implementation sees its
own declared dependencies. The root can use `checkout(...)` in `overrides` for an
implementation under development. Its registry record still determines
the role and dependency edges.

The root and the toolchains cell import each implementation under
`<role>_rules`. For example, `@cxx_rules//toolchains:defs.bzl` provides
`cpp_toolchains`. An alternative implementation also provides the config
and platform functions loaded by the starter and the `explain.bxl:explain`
query. For a pinned SDK pass `module_name` to `clangup()` to select
another package with that interface. Aliases are unique within each cell.

Each official package uses its repository root as the cell root.
Git, HTTP archives and local checkouts can supply the same rules.
The application owns `buck/config`, `buck/toolchains`,
optional `buck/platforms`, `PACKAGE`, compiler settings and the platform
detector. See [the starter](https://github.com/buckmod/buck2-cpp-starter/tree/main) for a complete workspace.
Use the [Buckmod launcher](../buck2) for HTTP cells
and strict mappings. Remove handwritten cell definitions for packages managed by the lock.
The [inline test fixture](../tests/fixtures/inline/library.bzl) uses
`mtest` from the library's development dependencies. Its private registry
record imports `rules_cppm`, Prelude and the workspace toolchains.
The public API test runs a separate importer through Prelude's `sh_test`.

`buck/toolchains/BUCK` instantiates the selected implementation once.

```python
load("@toolchains//:workspace.bzl", "cpp_toolchains")

cpp_toolchains(standard = "23")
```

A reusable `PACKAGE` calls the root's configuration interface.

```python
load("@toolchains//:config.bzl", "cpp_config")

cpp_config(defaults = ["debug"])
```

The project's `buck/toolchains/workspace.bzl` limits constraint and
platform registration to the root and compiler registration to
`toolchains//:`. Recursive queries on the imported library skip these
registrations. The workspace's `buck/toolchains/config.bzl` re-exports `cpp_config`
and `cpp_aliases` from the selected implementation. Only the root registers
the configuration constructor. A consuming library needs the `toolchains`
platform binding to load this file. It can use the same BUCK files as its
standalone checkout.

## Use a published Clang with host libraries

For this example the selected registry must include the compiler release
as well as the rules packages. Use `buckmod sync` after editing `MODULE.bzl`.
Keep the starter's `cpp_devtools` entry if you use its BXL aliases. Buck2
fetches Clang on demand. The host supplies the SDK and standard library
selected by the C++ toolchain. A compiler pin alone does not make host
libraries reproducible.

```python
load("@buckmod//:defs.bzl", "module")
load("//buck:clangup.bzl", "clangup")

manifest = module(
    "app",
    platform = ["prelude", "toolchains"],
    deps = {"rules_cppm": "buckmod/rules_cppm@0.9.3"},
    toolchains = [clangup(
        rules = "buckmod/rules_cpp_toolchain@0.1.2",
        compiler = "clang@23.1.8-1",
        host = "x86_64-unknown-linux-gnu",
    )],
)
```

## Lock a Linux Clang SDK

For reproducible SDK inputs, replace the registration with the
[clangup toolchain helper](https://github.com/buckmod/rules_cpp_toolchain/blob/main/clangup.bzl). The compiler runs on the
host. Each profile selects a target triple, a sysroot release and a
linkage. The first profile is the default.

```python
load("@buckmod//:defs.bzl", "module")
load("//buck:clangup.bzl", "clangup", "sdk")

host = "x86_64-unknown-linux-gnu"
manifest = module(
    "app",
    platform = ["prelude", "toolchains"],
    deps = {"rules_cppm": "buckmod/rules_cppm@0.9.3"},
    toolchains = [clangup(
        rules = "buckmod/rules_cpp_toolchain@0.1.2",
        host = host,
        compiler = "clang@23.1.8-1",
        runtime = "libcxx@23.1.8-1",
        targets = {
            "native": sdk(host, "el7@2026.12.1-1"),
            "arm": sdk("aarch64-unknown-linux-gnu", "el8@2026.12.1-1", linkage = "shared"),
            "custom": sdk(host, "el7@2026.12.1-1", source = True),
        },
    )],
)
```

Import the exact releases needed by the selected SDKs. Keep the workspace's
local `TARGETS` empty and set the compiler family to Clang. The lock
contains one host compiler, matching runtime sources and an ordered
profile list. Multiple profiles can share a download. The helper
compares the compiler version, triple, linkage, sysroot version and ABI
with the runtime manifest, including its `compatible_sysroots` entries.
A missing binary or a sysroot outside the published compatibility list
selects a source build. Invalid compiler or source metadata fails
resolution. A source build needs a sysroot supported by the build script.

```sh
./buck2 mod check
./buck2 mod explain rules_cpp_toolchain
./buck2 build //app:app
./buck2 build //app:app -m arm
./buck2 build //app:app -m custom
./buck2 build //app:app -m msan
```

The generated `[buckmod_toolchain_cxx]` section contains the rule module
and version, artifact pins, constructor options and ordered profile pairs.
The C++ rules translate pins into lazy Prelude `http_archive` targets.
MSan on glibc builds an instrumented runtime using a compatible binary as
its seed. For a source-only profile Buck2 builds the seed first. Switching
profiles or selecting `-m build_runtime` leaves the lock unchanged.

For another toolchain, supply `toolchain(name, version, implementation = fn,
inputs = data)`. The root loads the callback before BXL runs.
It receives `ctx.role`, `ctx.inputs` and a lookup function.
`ctx.release("clang@23.1.8-1")` returns that release's target map.
A missing release fails resolution. A missing target within a known
release can select a source build. The lock retains each queried release
with its complete target set, including releases consulted only to decide
the strategy. When the registration supplies `releases` directly, that
file remains a project input and the digest covers the queried entries. Return a diagnostic string or a
struct with `artifacts` mapping local keys to `(release, target)` pairs,
`profiles` mapping profile names to JSON values and `options` holding
constructor arguments. The implementation interprets its own section.
After editing the callback, run `./buck2 mod check`. Regenerate the lock
if the selected artifacts, options or profiles changed.

## Publish SDK metadata

Registry maintainers can fetch metadata for an exact release directly
from R2. This downloads the release record and target manifests. The
compiler archive stays on the origin until a build needs it.

```sh
python3 tools/clangup_index.py clang@23.1.8-1 > compiler.json
```

The same publisher accepts staged releases. Pass trusted release records
and their sibling `targets/<triple>/manifest.json` files to produce a
fragment of `index.json`.

```sh
python3 tools/clangup_index.py \
    releases/clang/23.1.8-1/release.json \
    releases/libcxx/23.1.8-1/release.json \
    releases/el7/2026.12.1-1/release.json \
    releases/el8/2026.12.1-1/release.json > sdk.json
```

Merge the top-level keys into the registry, rejecting duplicate releases.
The publisher checks manifest size and digest, release identity, target,
archive metadata and SDK contract. It uses the recorded archive digest
and defaults to `https://dl.clangup.dev`. Use `--origin` for a mirror.
BXL consumes the selected release records. Buck2 verifies archive bytes
when an action first needs them.

## Standalone and dependency behavior

| Input | Standalone workspace | Same tree used as a dependency |
| --- | --- | --- |
| `MODULE.bzl`, lock and overrides | Root BXL resolves and checks them | The producer lock or registry record supplies public edges |
| `buckmod` | Resolver | No platform import or ordinary alias |
| Prelude and `toolchains` | Root configuration and registered tools | Explicit platform bindings to the consumer's cells |
| `rules_cpp_toolchain` | One registration for the C++ role | Uses the consumer's toolchain labels |
| `rules_cppm` | Ordinary rule dependency | Declare it for each cell that loads it |
| `cpp_devtools` | Optional root development dependency | No inherited tool or BXL imports |
| Test frameworks such as `mtest` | Development dependencies of the test owner | The root guard omits test labels, macros and targets |
| `PACKAGE` and configuration | Root chooses presets and SDKs | Buck2 still evaluates package code. Use `read_root_config` for shared settings |

Strict mappings limit label resolution. They do not sandbox project code.
Ordinary cell-local configuration remains readable. Keep standalone-only
loads out of library packages, including the files loaded transitively by
`PACKAGE`. Query the published library labels directly. Development-only
packages elsewhere in its tree can require standalone bindings.

## Test an independent library

Set `BUCKMOD_SOURCES` to the parent directory of the three package
checkouts. The test serves the working trees over
loopback, builds a standalone library with GCC and imports it into a
Clang application. It checks the full and source-only compilation
databases through `cpp_devtools`.

```sh
BUCKMOD_SOURCES=.. python3 tests/test_cpp.py CppWorkspace.test_consumer
BUCKMOD_SOURCES=.. BUCKMOD_MTEST=/path/to/mtest python3 tests/test_cpp.py
```

The second command adds the inline test scenario. The fixture packages
`TARGETS` as `BUCK` with `include/` and `src/` from the independent mtest
checkout. In the library's root cell, Debug builds a private unit runner
and an external API test. Release runs the API test. The consuming
workspace imports the same library files and builds only the library,
with no test flag or mtest download.

On Linux, set `BUCKMOD_CLANG_INDEX` to the single-release `compiler.json`
from the publisher to exercise the pinned Clang download in the consumer.
The standalone library still uses GCC.
