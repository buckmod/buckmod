# Workspace toolchains

A library needs a compiler when developed on its own. When another
workspace imports that library, its objects and module interfaces must
use the consuming workspace's configuration. Buckmod therefore resolves
the toolchain implementation through the registry and gives the root
exclusive control over registration. Buck2 selects configured targets
and schedules downloads and compilation.

## Register a toolchain

The root maps `toolchains` to a project directory, for example
`buck/toolchains`. Keep the resolver, registry and Prelude definitions from
the [bootstrap example](../README.md#add-buckmod-to-a-project). Leave the
`toolchains` mapping row to the resolver. For an installed compiler the
root declaration can be as small as the following example.

```python
load("@buckmod//:defs.bzl", "module", "toolchain")

manifest = module(
    "app",
    deps = {"rules_cppm": "0.8.0", "calc": "1"},
    dev_deps = {"cpp_devtools": "1"},
    toolchains = [toolchain("rules_cpp_toolchain", "1")],
)
```

The table shows the registry metadata to add to each source pin. Versions
are examples. The same `rules_cppm` cell supplies the providers read by
the compiler, library and developer tools.

| Record | Additional fields |
| --- | --- |
| `rules_cppm@0.8.0` | `"platform": ["prelude", "toolchains"]` |
| `rules_cpp_toolchain@1` | `"toolchain": "cxx", "deps": {"rules_cppm": "0.8.0"}, "platform": ["prelude", "toolchains"]` |
| `calc@1` | `"deps": {"rules_cppm": "0.8.0"}, "platform": ["prelude", "toolchains"]` |
| `cpp_devtools@1` | `"dev_only": true, "deps": {"rules_cppm": "0.8.0"}, "platform": ["prelude", "toolchains"]` |

The resolver rejects two implementations of the same role. A project
can register distinct roles together. `toolchains//` sees the root,
Prelude and the registered rule packages. Each implementation sees its
own declared dependencies. The root can use `local_paths` for an
implementation under development. Its registry record still determines
the role and dependency edges.

A rule author can use a separate root name such as `compiler_dev` and
`local_paths = {"rules_cpp_toolchain": "rules"}` to test a working tree.
The development root registers the local compiler in `toolchains`.
Use `deps` for a local `rules_cppm` or `dev_deps` for a local
`cpp_devtools`. Publish the rule directory as the cell root. Keep the
workspace name distinct from the package under test so it cannot depend
on itself.

The registry publishes three independent cell roots. They are
`rules_cpp_toolchain/rules/`, `rules_cppm/rules/` and `cpp_devtools/bxl/`
in sibling checkouts. The application owns `buck/config`, `buck/toolchains`,
optional `buck/platforms`, `PACKAGE`, compiler settings and the platform
detector. See `examples/cpp` in `buckmod-registry` for a complete workspace.
Use the [Buckmod launcher](../buck2) for HTTP cells
and strict mappings. Remove handwritten cell definitions for packages managed by the lock.
The [inline test fixture](../tests/fixtures/inline/library.bzl) adds
`mtest` to the library's development dependencies. Its private registry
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

When the project only needs a pinned compiler, include its release in
the registry and use the following declaration in `MODULE.bzl`. Buck2
fetches Clang on demand. The host supplies the SDK and standard library
selected by the C++ toolchain. A compiler pin alone does not make host
libraries reproducible.

```python
load("@buckmod//:defs.bzl", "module")
load("@buckmod//extensions:clangup.bzl", "clangup")

manifest = module(
    "app",
    deps = {"rules_cppm": "0.8.0"},
    toolchains = [clangup(
        rules = "1",
        compiler = "clang@23.1.8-1",
        host = "x86_64-unknown-linux-gnu",
    )],
)
```

## Lock a Linux Clang SDK

For reproducible SDK inputs, replace the registration with the
[clangup extension](../extensions/clangup.bzl). The compiler runs on the
host. Each profile selects a target triple, a sysroot release and a
linkage. The first profile is the default.

```python
load("@buckmod//:defs.bzl", "module")
load("@buckmod//extensions:clangup.bzl", "clangup", "sdk")

host = "x86_64-unknown-linux-gnu"
manifest = module(
    "app",
    deps = {"rules_cppm": "0.8.0", "calc": "1"},
    toolchains = [clangup(
        rules = "1",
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

Use pins present in the selected registry snapshot. Keep the workspace's
local `TARGETS` empty and set the compiler family to Clang. The lock
contains one host compiler, matching runtime sources and an ordered
profile list. Multiple profiles can share a download. The extension
compares the compiler version, triple, linkage, sysroot version and ABI
with the runtime manifest, including its `compatible_sysroots` entries.
A missing binary or a sysroot outside the published compatibility list
selects a source build. Invalid compiler or source metadata fails
resolution. A source build needs a sysroot supported by the build script.

```sh
./buck2 bxl buckmod//mod.bxl:check
./buck2 bxl buckmod//mod.bxl:explain -- --name rules_cpp_toolchain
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
inputs = data, revision = "1")`. The root loads the callback before BXL runs.
It receives `ctx.role`, `ctx.inputs` and `ctx.catalog`, indexed by
`component@version-release` and target. Return a diagnostic string or a
struct with `artifacts` mapping local keys to `(release, target)` pairs,
`profiles` mapping profile names to JSON values and `options` holding
constructor arguments. The implementation interprets its own section.
Bump the revision when changing a local callback.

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
BXL consumes the pinned registry snapshot. Buck2 verifies archive bytes
when an action first needs them.

## Standalone and dependency behavior

| Input | Standalone workspace | Same tree used as a dependency |
| --- | --- | --- |
| `MODULE.bzl`, lock and overrides | Root BXL resolves and checks them | Registry metadata supplies the published edges |
| `buckmod`, `registry` | Bootstrap cells for the resolver | No platform import or ordinary alias |
| Prelude and `toolchains` | Root configuration and registered tools | Explicit platform bindings to the consumer's cells |
| `rules_cpp_toolchain` | One registration for the C++ role | Uses the consumer's toolchain labels |
| `rules_cppm` | Ordinary rule dependency | Declare it for each cell that loads it |
| `cpp_devtools` | Optional root development dependency | No inherited tool or BXL imports |
| Test frameworks such as `mtest` | Development dependencies of the test owner | The root guard omits test labels, macros and targets |
| Extensions | Root registers callbacks and imports outputs | Published tags contribute inputs. Only `use_repo` imports outputs |
| `PACKAGE` and configuration | Root chooses presets and SDKs | Buck2 still evaluates package code. Use `read_root_config` for shared settings |

Strict mappings limit label resolution. They do not sandbox project code.
Ordinary cell-local configuration remains readable. Keep standalone-only
loads out of library packages, including the files loaded transitively by
`PACKAGE`. Query the published library labels directly. Development-only
packages elsewhere in its tree can require standalone bindings.

## Test an independent library

Set `BUCKMOD_SOURCES` to the parent directory of the three package
checkouts and `buckmod-registry`. The test serves the working trees over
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
