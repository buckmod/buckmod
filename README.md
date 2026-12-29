# Buckmod

Buckmod resolves a root `MODULE.bzl` into a Buck2 configuration fragment.
Declare a Git commit, HTTP archive or local checkout directly. Use an
optional registry for exact versions and published metadata. Commit the lock
so a fresh checkout can build with ordinary Buck2 commands. Buck2 fetches external cells on first
use. Reading a direct source module's lock during resolution counts as first use.

A module is a source tree with a Buck2 build. It can contain many
packages, targets and languages. The application chooses toolchains, platforms
and build rules. Each dependency sees the names it imports directly.

For a short guide to updating locks and diagnosing cell visibility, see the
[Buckmod skill](.agents/skills/buckmod/SKILL.md).

## Start a C++ workspace

Create a project with [buck2-cpp-starter](https://github.com/buckmod/buck2-cpp-starter).
Install Git, [uv](https://docs.astral.sh/uv/), DotSlash and a C++ toolchain.
Choose a new directory outside any Buck2 workspace. Review the template
before using `--trust`, which allows Copier to run its setup commands.

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo
./buck2 mod graph
./buck2 run //app:app
./buck2 test //...
```

The [starter](docs/workspaces.md#create-a-git-workspace) pins Buck2, the
resolver and the C++ packages. Commit the generated configuration and
lock with your project. Subsequent checkouts build directly with Buck2.
Use [a registry](docs/workspaces.md#select-a-registry) to add exact package
versions alongside Git pins. See [workspace updates](docs/workspaces.md#update-a-project)
for changing pins and [the static registry protocol](docs/registry.md) to
host a catalog.

To share a library, give its module a unique name and declare the
[platform cells its build files use](docs/toolchains.md#share-a-library-through-git).
Check the public target from another workspace. A successful lock
check alone cannot identify missing imports in a library's `PACKAGE`.

## Edit direct dependencies

Install the optional Rust client from a Buckmod checkout. Use it in an
existing workspace to manage literal `deps` and `dev_deps` in `MODULE.bzl`.

```sh
cargo install --locked --path cli
cd ../demo
buckmod outdated
buckmod update --dry-run
```

The [dependency editor](docs/cli.md) supports `add`, `remove` and `update`.
Review a diff and confirm by default, or use `--yes` to apply directly.
The editor runs the project's `buck2 mod resolve` and `buck2 mod check`
after each accepted edit. Commit the declaration and lock together.

## Run the example

Use a [Buck2 build](https://github.com/buckmod/clangup/tree/main/tools/buck2)
with workspace command groups, HTTP archive cells and strict cell mappings.
Check `./buck2 mod --help` for the resolver commands. With a local client
build, use its path in place of `./buck2` and set `BUCK2` to that absolute
path for the Python test suite. Use the same build throughout a workspace.

The sample uses local source trees and exact records stored in the lock.

```sh
./buck2 build //:sample --show-output
./buck2 mod graph
./buck2 mod explain common
./buck2 mod check
./buck2 bxl //tests/resolve.bxl:test
python3 -m unittest discover -s tests
```

[Left](examples/left/BUCK) and [right](examples/right/BUCK) share
[common](examples/common/BUCK). Only common imports the test adapter selected
by the [testing extension](examples/testing.bzl). Inspect the local names
and query the shared target directly:

```sh
./buck2 audit cell --aliases
./buck2 uquery 'deps(common//:data)'
```

The command line accepts canonical names, including `common`. Putting
`common//:data` directly in the root BUCK file requires declaring it as
a direct dependency first.

To recreate the sample lock from scratch, supply the example records once.

```sh
./buck2 mod resolve --records examples/catalog/index.json
./buck2 mod check
```

## Add Buckmod to a project

Copy the executable [`buck2`](buck2) launcher and register the
[workspace commands](#workspace-commands) in the root `.buckconfig`.
Buck2 needs the resolver cell before the first lock exists. This example
uses a checkout at `tools/buckmod`. You can also pin the resolver as a Git
or HTTP cell.

```ini
[cells]
root = .
buckmod = tools/buckmod
prelude = prelude
toolchains = toolchains
none = none

[external_cells]
prelude = bundled

[cell_mappings]
buckmod = root
prelude = toolchains,config=prelude,ovr_config=prelude,fbcode=none,fbcode_macros=none,fbsource=none,buck=none
toolchains = prelude,root

[build]
execution_platforms = prelude//platforms:default
```

The example registers a local execution platform for builds. Buckmod
reads the lock directly, so verification can run before the project has
an execution platform or a root package.

Keep the resolver and Prelude mappings in the project. Buckmod generates
the root and package mappings. With [registered toolchains](docs/toolchains.md)
it also owns the `toolchains` row. Omit that row from the handwritten
configuration when registering tools. Strict mode gives any cell missing a
row access only to itself.

Create `MODULE.bzl` at the project root. For a local library, use
`deps = {"calc": local("libs/calc")}` and declare `manifest = module("calc")`
in `libs/calc/MODULE.bzl`. Run `./buck2 mod resolve` in the library's
workspace to generate its public record. For a remote checkout, replace the local value
with a pinned source. Labels such as `calc//math:math` stay the same.

```python
load("@buckmod//:defs.bzl", "archive", "git", "local", "module")

manifest = module(
    "app",
    deps = {
        "calc": git("https://example.org/calc.git", commit = "0123456789abcdef0123456789abcdef01234567"),
        "codec": archive("https://example.org/codec.tar.gz", sha256 = "a" * 64, strip_prefix = "codec-1"),
        "storage": local("libs/storage"),
    },
)
```

Replace the example URLs and identifiers with verified pins. Each source
tree includes a committed `.buckconfig.d/modules.lock`. Run `./buck2 mod resolve`
in the producing project when public requirements change. Consumers read
its public dependency graph from the lock. A root `overrides` entry replaces a request across
the graph. See [source selection](docs/resolution.md#source-dependencies)
for local paths, conflicts and the client protocol needed to discover new cells.

To add an exact dependency such as `"calc": "acme/calc@1.0"`, edit
`MODULE.bzl` and [import its records](docs/workspaces.md#select-a-registry).
The client reads a registry over HTTP. The resolver receives a temporary
JSON file and stores the releases the project uses in the lock. Registry
discovery and cache state stay outside Buck2. For a local collection of
release records, pass `./buck2 mod resolve --records records.json`.

Generate the lock once and after changing dependencies. Buck2 reads
configuration before running BXL. The client prepares the source cells in
one batch and replaces the lock only after resolution succeeds.

```sh
./buck2 mod resolve
./buck2 mod check
./buck2 targets calc//...
```

Commit the declaration, configuration and `.buckconfig.d/modules.lock` together.

## Workspace commands

The root delegates a group name to a cell in its own build mapping. Configure
the [Buckmod catalog](catalog.bxl) on the bootstrap cell so that even the
first resolve can run. Only the root grants a command permission to write a
lock. Ignore `/.buck2-commands/` in Git and keep it readable by Buck2.

```ini
[command_groups]
mod = buckmod//catalog.bxl:commands
cpp = cpp_devtools//commands.bxl:commands

[commands]
cpp.explain = cxx_rules//explain.bxl:explain

[command_outputs]
mod.resolve = .buckconfig.d/modules.lock
```

The C++ entries are optional. The project selects `cpp_devtools` in
`dev_deps` and a C++ toolchain in `toolchains`. After `./buck2 mod resolve`,
the next invocation sees the available providers. Removing the development
dependency hides its commands while the toolchain still supplies
`cpp explain`. A library's registrations apply only in its own workspace.

```sh
./buck2 mod --help
./buck2 mod resolve
./buck2 mod check
./buck2 cpp --help
./buck2 cpp compdb --target root//app:app --source-only true
```

Top-level help reads local registrations. Group help loads the selected
provider's catalog and may fetch its cell. The catalog lists cell-relative
BXL entries. Buckmod keeps it independent of the root manifest so that help
works while editing a broken declaration. Direct entries accept typed BXL
arguments. Use `--` to pass flags that Buck2 would otherwise consume.
See the [client protocol](https://github.com/buckmod/clangup/tree/main/tools/buck2).

## Inspect and verify

| Workspace command | Result |
| --- | --- |
| `./buck2 mod resolve` | Reuse locked records and direct source metadata to replace the lock if it changed. |
| `./buck2 mod resolve --records FILE` | Supply additional exact records from a project-relative JSON file for this invocation. |
| `./buck2 mod check` | Verify the lock, effective settings and registered cells. |
| `./buck2 mod graph` | Show versions and direct edges, including imported extension outputs. |
| `./buck2 mod explain calc` | Show the source, visibility mapping and incoming requests. |

Use the bundled DotSlash launcher for Workspace Commands v1. The resolver
reads the root declaration and the public records of direct source pins.
It can select transitive Git and HTTP cells before downloading their trees.
Projects with all records locked and no direct source pins can also call
`./buck2 bxl buckmod//mod.bxl:resolve` directly to print the lock to stdout.
The corresponding BXL commands are `:check`, `:graph` and `:explain -- --name calc`.

Run `./buck2 mod check` in CI before building, with the same configuration overrides
as the build. It recomputes the graph and compares the entire file with
`:resolve` output, including the final newline. It also checks the values
Buck2 will use after merging configuration layers. Keep local preferences
in `.buckconfig.local`. Ordinary builds keep using the committed lock
until you replace it.

When removing a dependency, replace the lock in full. Passing the new
file through `--config-file` can leave old cells registered because Buck2
merges settings by key. See [lock verification](docs/resolution.md#lock-verification)
for diagnostics and recovery.

See [resolution and extensions](docs/resolution.md) for source formats,
aliases, extension imports and local development. See
[workspace toolchains](docs/toolchains.md) for the C++ example, SDK
publication and the responsibilities of each cell.

### Working-tree integration

[Consumer CI](.github/workflows/consumer.yml) checks the current resolver,
sample lock, Git repositories, archive cells and local overrides. To run the same integration suite locally,
place `buck2-cpp-starter` (v0.3.0), `rules_cppm`, `rules_cpp_toolchain` and
`cpp_devtools` next to Buckmod. Set `BUCKMOD_SOURCES`
to that directory and run `python3 -m unittest discover -s tests -v`.
The standalone library uses GCC. The consuming application chooses Clang.
The loopback server serves archives from the checked-out rule trees.
The source-only consumer tests a local toolchain and archived rule cells.
To run its Linux x86-64 `import std` check, set `BUCKMOD_TEST_RELEASES` to
the [release file](docs/toolchains.md#use-direct-sources) and run
`python3 -m unittest discover -s tests -p test_cpp.py -k registry_free`.

The small [unit fixture](tests/fixtures/unit) exposes the single test case
needed to check development-only edges and flags. Set `BUCKMOD_MTEST` to
a local mtest checkout to run that case with the full runner. The [registry tests](docs/registry.md#test) exercise committed packages
using the pinned records in `registry/tests/fixtures`.

## Publisher interface

The [GitHub publishing action](publish/action.yml) publishes a tagged
repository as `owner/package@version` through GitHub OIDC. A workspace can
use `deps = {"fmt": "acme/fmt@1.0.0"}` and keep `fmt//:fmt` in BUCK files.
See [namespace registration and publication](docs/registry.md#publish-from-github).

The [publisher](registry/publish.py) reads package locks directly from Git.
Install GNU gzip to reproduce the release archives. Registry snapshots
contain verified package metadata. Run `./buck2 mod check` in the producer
to check that the lock still matches its root declaration.
