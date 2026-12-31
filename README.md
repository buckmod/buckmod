# Buckmod

This repository provides the `buckmod` CLI, the [registry publisher](docs/registry.md)
and a [GitHub Action](publish/action.yml). Use the CLI to edit dependencies,
unify conflicting requests and import exact releases from a registry.

The [Buck2 fork](https://github.com/buckmod/buck2/tree/buckmod/buckmod)
owns the resolver. Its native `buck2 mod` commands read `MODULE.bzl` and
maintain `.buckconfig.d/modules.lock`. Commit the lock and `./buck2` so a
fresh checkout can build directly with Buck2. Git, HTTP archive and local
dependencies work with `./buck2` alone. Buck2 fetches external cells
on first use, including when it reads a direct source dependency's lock.

A module is a source tree with a Buck2 build. It can contain many
packages, targets and languages. The application chooses toolchains, platforms
and build rules. Each dependency sees the names it imports directly.

For a short guide to updating locks and diagnosing cell visibility, see the
[Buckmod skill](.agents/skills/buckmod/SKILL.md).

## Start a C++ workspace

Create a project with [buck2-cpp-starter](https://github.com/buckmod/buck2-cpp-starter).
Install Git, [uv](https://docs.astral.sh/uv/), DotSlash, Python 3.11+ and a C++ toolchain.
Choose a new directory outside any Buck2 workspace. Review the template
before using `--trust`, which allows Copier to run its setup commands.

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo
./buck2 mod graph
./buck2 run //app:app
./buck2 test //...
```

The [starter](docs/workspaces.md#create-a-workspace) pins Buck2 and
its bundled resolver in `./buck2` and the dependency editor in `./buckmod`.
Copier selects exact Registry releases
by default and supplies the records needed to generate the lock. To use
Git commits, pass `--data dependency_source=git` to `copier copy`.
Commit the answers file, both launchers, configuration, manifest and
`.buckconfig.d/modules.lock`. A fresh checkout can build directly.

## Choose a command

| Task | Run from the project root |
| --- | --- |
| Verify a checkout in CI | `./buck2 mod check` |
| Inspect the locked graph or a selected source offline | `./buck2 mod graph` or `./buck2 mod explain cxx_rules` |
| [Find public targets and workspace bindings](docs/resolution.md#inspect-a-package-interface) | `./buck2 mod inspect NAME` |
| Refresh a lock after editing Git or local dependencies | `./buck2 mod resolve` followed by `./buck2 mod check` |
| Import missing [registry records](docs/workspaces.md#select-a-registry) after a manual edit | `./buckmod sync` |
| Preview [version unification](docs/cli.md#unify-version-requests) for a dependency graph | `./buckmod unify --dry-run` |
| Inspect compiler and runtime choices in the starter | `./buck2 bxl explain -- --target root//app:app` |

Use `./buck2 mod check` to compare current inputs with the lock. Inspection
shows the last installed selection even if a new declaration fails. If a
broken lock blocks startup, see [recovery](docs/resolution.md#recover-a-damaged-lock).

`./buck2` provides the `mod` commands. `./buckmod` handles registry
access and edits. The `bxl explain` alias comes
from the project's C++ toolchain. See [workspace updates](docs/workspaces.md#update-a-project)
for upgrading each part independently and [registry publication](docs/registry.md)
for hosting a catalog.

To share a library, give its module a unique name and declare the
[platform cells its build files use](docs/toolchains.md#share-a-library-through-git).
Check the public target from another workspace. A successful lock
check alone cannot identify missing imports in a library's `PACKAGE`.

## Edit dependencies

Run these commands from the generated project root. In another workspace,
[install the CLI launcher](docs/cli.md#install-the-cli) next to `./buck2`
and commit it with its executable bit.

```sh
./buckmod --version
./buckmod outdated --json
./buckmod update --dry-run
```

You can upgrade `./buckmod` independently of `./buck2`.
Each [release](https://github.com/buckmod/buckmod/releases) also includes
standalone archives for Linux x86_64, Linux ARM64 and macOS ARM64.

Use `add`, `remove` or `update` to change direct dependencies. For
[four-part pins](docs/cli.md#choose-a-registry-version) such as `12.2.1.1`,
`./buckmod update` advances the packaging revision. To preview an upstream
upgrade for one package, run `./buckmod update NAME --upstream --dry-run`.

When two packages request different revisions of the same upstream
release, `unify` proposes the highest revision they actually request in
the root's `overrides`. Registry edits with `add` and `update` include the
same proposals in their diff. Use `--upstream` to allow conflicts across
upstream releases. Review the [selection policy](docs/cli.md#unify-version-requests)
and test the combination before committing it.

Git dependencies appear as `pinned`.
To move one, supply its new commit with
`./buckmod update cxx_rules --rev "$COMMIT" --dry-run`.
Review a diff and confirm by default, or use `--yes` to apply directly.
The editor runs the project's `buck2 mod resolve` and `buck2 mod check`
after each accepted edit. Commit the declaration and lock together.

## Run the example

The checked-in [launcher](buck2) pins a [Buck2 release](https://github.com/buckmod/buck2/releases)
with native module commands, HTTP archive cells and strict cell mappings.
Install [DotSlash](https://dotslash-cli.com/docs/installation/) on the host.
It verifies and caches the archive for your platform on first use.
Check `./buck2 mod --help` for the resolver commands. With a local client
build, use its path in place of `./buck2` and set `BUCK2` to that absolute
path for the Python test suite. Use the same build throughout a workspace.

The sample uses local source trees and exact records stored in the lock.

```sh
./buck2 build //:sample --show-output
./buck2 mod graph
./buck2 mod explain common
./buck2 mod check
python3 -m unittest discover -s tests
```

[Left](examples/left/BUCK) and [right](examples/right/BUCK) share
[common](examples/common/BUCK). Inspect the local names
and query the shared target directly.

```sh
./buck2 audit cell --aliases
./buck2 uquery 'deps(common//:data)'
```

The command line accepts canonical cell names. A flat module such as
`common` keeps its name. A qualified package such as `buckmod/boost.asio`
uses the cell `buckmod.boost.asio`. BUCK files use their direct dependency
aliases. To use `common//:data` in the root BUCK file, declare `common`
as a direct dependency first.

To recreate the sample lock from scratch, supply the example records once.

```sh
./buck2 mod resolve --records examples/records.json
./buck2 mod check
```

## Add Buckmod to a project

[Install the Buck2 launcher](docs/workspaces.md#pin-the-buck2-release)
from the Buckmod fork. Register the cell in the
root `.buckconfig` so a new workspace can resolve its first lock. The launcher selects both the client and the bundled resolver.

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
```

The example registers a local execution platform for builds. Buckmod
reads the lock directly, so verification can run before the project has
an execution platform or a root package.

The project owns mappings for the resolver, Prelude and
[toolchains](docs/toolchains.md). Buckmod generates the root and package
mappings. In strict mode a cell missing a row can only access itself.

Create `MODULE.bzl` at the project root. The [manifest evaluator](docs/resolution.md#root-declaration)
provides `module`, `git`, `archive`, `local` and `checkout`. Put any shared
values in this file and end it with one `module(...)` call.

For a local library, use
`deps = {"calc": local("libs/calc")}` and declare `module("calc")`
in `libs/calc/MODULE.bzl`. Run `./buck2 mod resolve` in the library's
workspace to generate its public record. For a remote checkout, replace the local value
with a pinned source. Labels such as `calc//math:math` stay the same.

```python
module(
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
for local paths, conflict handling and producer lock requirements.

To add an exact dependency such as `"calc": "acme/calc@1.0"`, edit
`MODULE.bzl` and [import its records](docs/workspaces.md#select-a-registry).
Run `./buckmod sync`. The client extracts [release records](docs/data-model.md)
from the verified catalog and supplies them in one resolver invocation.
For a local collection of release records, pass
`./buck2 mod resolve --records records.json`. Both paths supply the same
[release map](docs/data-model.md#release-lookup). The lock keeps the records
needed by the workspace and its consumers.

Generate the lock once and after changing dependencies. Buck2 reads
configuration before running BXL. Its resolver reads direct source locks
in a single evaluation. Buck2 installs the lock after resolution succeeds.

```sh
./buck2 mod resolve
./buck2 mod check
./buck2 targets calc//...
```

Commit the declaration, configuration and `.buckconfig.d/modules.lock` together.

## BXL aliases

A root can give a BXL entry a short name in `.buckconfig`. The full label
works too. The selected provider has to be visible in the root mapping.

```ini
[bxl_aliases]
fmt = cpp_devtools//check.bxl:fmt
```

```sh
./buck2 bxl fmt -- --help
./buck2 bxl fmt -m release -- --target root//app:app
```

Keep Buck2 options before `--` and BXL arguments after it. The root owns
these aliases. After removing a tool, remove its aliases as well.
The built-in `mod` subcommands remain available during this change.

## Inspect and verify

The resolver evaluates the declaration once. For Git and archive pins it
reads the public package record from the producer lock through Buck2's
external cell cache. Transitive records travel with that lock. Local source
trees use tracked workspace reads. Only `mod resolve` installs a new lock.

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

See [resolution](docs/resolution.md) for source formats,
aliases and local development. See
[workspace toolchains](docs/toolchains.md) for the C++ example, SDK
selection and the responsibilities of each cell.

### Working-tree integration

[Consumer CI](.github/workflows/consumer.yml) uses the checked-in DotSlash
launcher for CLI, publisher and workspace tests. To test a different Buck2
build locally, set `BUCK2` to its absolute path. For resolver changes,
follow the [fork's maintenance guide](https://github.com/buckmod/buck2/blob/buckmod/BUCKMOD.md#maintain-the-branch).

The integration suite exercises the sample lock, Git repositories,
archive cells and local overrides. To run the full suite locally,
place `buck2-cpp-starter`, `rules_cpp_toolchain` and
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
repository as `owner/package@version` through GitHub OIDC. A repository
with a delegated prefix can [publish a package set](docs/registry.md#publish-a-package-set)
under the same tag. A workspace can
use `deps = {"fmt": "acme/fmt@1.0.0"}` and keep `fmt//:fmt` in BUCK files.
See [namespace registration and publication](docs/registry.md#publish-from-github).

The [publisher](registry/publish.py) reads package locks directly from Git.
Install GNU gzip to reproduce the release archives. Registry snapshots
contain verified package metadata. Run `./buck2 mod check` in the producer
to check that the lock still matches its root declaration.
