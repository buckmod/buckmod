# Buckmod

Buckmod resolves a root `MODULE.bzl` into a Buck2 configuration fragment.
Declare a Git commit, HTTP archive or local checkout directly. Use an
optional registry for exact versions and published metadata. Commit the lock
so a fresh checkout can build with ordinary Buck2 commands. Buck2 fetches external cells on first
use. Reading a source module's manifest during resolution counts as first use.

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
uvx copier copy --trust --defaults --vcs-ref v0.1.0 gh:buckmod/buck2-cpp-starter demo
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

## Run the example

Install [DotSlash](https://dotslash-cli.com/) and run the checked-in
`./buck2` launcher. It pins [Buck2 2026-12-15-clangup.3](https://github.com/buckmod/clangup/tree/main/tools/buck2)
with workspace commands, HTTP archive cells and strict cell mappings.
DotSlash downloads the host archive from R2 on first use and verifies
its SHA-256 digest.
Use this launcher for every workspace command so build files and BXL
agree on which dependency names are visible.

The sample uses a local registry and local source trees.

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

Regenerate the sample lock after editing its declaration or registry:

```sh
./buck2 mod resolve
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

The lock check needs a Buck2 execution platform. Keep the project's
existing registration if it already has one.

Keep the resolver and Prelude mappings in the project. Buckmod generates
the root and package mappings. With [registered toolchains](docs/toolchains.md)
it also owns the `toolchains` row. Omit that row from the handwritten
configuration when registering tools. Strict mode gives any cell missing a
row access only to itself.

Create `MODULE.bzl` at the project root. For a local library, use
`deps = {"calc": local("libs/calc")}` and declare `manifest = module("calc")`
in `libs/calc/MODULE.bzl`. Both files load their constructors from
`@buckmod//:defs.bzl`. For a remote checkout, replace the local value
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
cell supplies its own `MODULE.bzl`. Buckmod follows the public dependencies
declared in that file. A root `overrides` entry replaces a request across
the graph. See [source selection](docs/resolution.md#source-dependencies)
for local paths, conflicts and the client protocol needed to discover new cells.

To use a version such as `"calc": "acme/calc@1.0"`, merge a pinned index into the
configuration. The archive contains `index.json` at its cell root. The
registry can also supply metadata for a project that only ships BUCK files.

```ini
[cells]
registry = tools/registry
[external_cells]
registry = archive
[external_cell_registry]
url = https://example.org/registry.tar.gz
sha256 = <64 lowercase hexadecimal digits>
strip_prefix = registry-1
[cell_mappings]
buckmod = root,registry
```

Generate the lock once and after changing dependencies. Buck2 reads
configuration before running BXL. Each entry point stages any discovery cells
and replaces the lock after successful resolution. The file check
uses the root package to track the lock. An empty root `BUCK` file
is sufficient with the default build file name.

```sh
test -f BUCK || touch BUCK
./buck2 mod resolve
./buck2 mod check
./buck2 targets calc//...
```

Commit the declaration, configuration, root `BUCK`, any root `PACKAGE` and
`.buckconfig.d/modules.lock` together.

## Workspace commands

With the workspace command patch in `2026-12-15-clangup.3`, the root can
register the resolver directly. Pin a Buckmod cell that exports the
[command entries](commands.bxl) in the bootstrap configuration so
`resolve` works before the first lock exists. Add these sections to the
root `.buckconfig` and add `/.buck2-commands/` to `.gitignore`.

```ini
[commands]
mod.resolve = command buckmod//commands.bxl:resolve
mod.check = command buckmod//commands.bxl:check
mod.commands = command buckmod//commands.bxl:commands
mod.graph = command buckmod//commands.bxl:graph
mod.explain = command buckmod//commands.bxl:explain

[command_outputs]
mod.resolve = .buckconfig.d/modules.lock
```

```sh
./buck2 mod --help
./buck2 mod resolve
./buck2 mod check
./buck2 mod graph
./buck2 mod explain calc
```

The root keeps the `mod` group and its single output grant available
before the first lock. The client reads the command table before BXL
runs. It ignores registrations from `*.lock` files and dependency
workspaces. Keep other permanent project commands in the root configuration.

### Synchronize optional commands

Use the root `module()` declaration to associate command names with their
providers. A catalog entry activates when the provider is a direct
`deps` or `dev_deps` alias, or a registered toolchain alias such as
`cxx_rules`. With `rename`, use the local alias. The catalog can stay in
a project-owned Starlark file while the root adds or removes tools.

```python
commands = {
    "cxx_rules": {"cpp.explain": "explain.bxl:explain"},
    "cpp_devtools": {
        "cpp.compdb": "ide.bxl:compdb",
        "cpp.ci": "check.bxl:ci",
    },
},
```

Pass this argument to `module(...)`. Choose a group distinct from Buck2
built-ins, their aliases and `mod`. Each value names an ordinary BXL
function relative to its provider. Only the root selects these functions.
A library's own commands stay private when another workspace imports it.

Run `./buck2 mod resolve` after dependency changes. When adding or removing
commands or their providers, also replace the complete command fragment.
Run these commands from the workspace root. Buck2 reads every file in
`.buckconfig.d`, so stage the result outside that directory.

```sh
(
    set -e
    tmp=$(mktemp .buckmod-commands.XXXXXX)
    trap 'rm -f "$tmp"' EXIT
    ./buck2 mod commands > "$tmp"
    mv "$tmp" .buckconfig.d/buckmod-commands
    ./buck2 mod check
)
```

Review and commit `.buckconfig.d/buckmod-commands` with the manifest and
lock. The next invocation sees the new names in help and completion.
Removing a provider drops its commands from the generated fragment.
Changing only an implementation revision keeps the same registration
when the alias and function names stay the same. Command-only edits
leave the dependency lock unchanged.

`mod check` verifies the fragment bytes and active settings, including
conflicting local overrides and unexpected output grants. It leaves BXL
loading to the client. Use leaf help to check that a provider exports
the named function.

```sh
./buck2 cpp compdb --help
./buck2 cpp compdb -m release --target root//app:app --source-only true
./buck2 cpp ci --target root//app:app --deps true
```

Group help and shell completion use local registrations. A direct BXL
entry such as `cpp compdb` loads its provider for typed argument help.
Use `--` to pass a flag that Buck2 would otherwise consume. See the
[client protocol](https://github.com/buckmod/clangup/tree/main/tools/buck2)
and [loading boundaries](docs/resolution.md#loading-boundaries).

## Inspect and verify

| Workspace command | Result |
| --- | --- |
| `./buck2 mod resolve` | Replace the lock if its contents changed. |
| `./buck2 mod check` | Verify the lock, command fragment, effective settings and registered cells. |
| `./buck2 mod commands` | Print the complete root command fragment for the selected providers. |
| `./buck2 mod graph` | Show versions and direct edges, including imported extension outputs. |
| `./buck2 mod explain calc` | Show the source, visibility mapping and incoming requests. |

The `clangup.2` client supports direct sources and pins known to the root.
Discovering additional Git or HTTP cells during resolution requires workspace
command protocol v2. For older clients use the Python 3
[`./buckmod`](buckmod) launcher in place of `./buck2 mod`. It uses
`./buck2` by default and accepts a `BUCK2` executable override.
Registry-only projects can also call
`./buck2 bxl buckmod//mod.bxl:resolve` directly to print the lock to stdout.
The corresponding BXL commands are `:check`, `:commands`, `:graph` and `:explain -- --name calc`.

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
place `buck2-cpp-starter` (v0.1.0), `rules_cppm`, `rules_cpp_toolchain` and
`cpp_devtools` next to Buckmod. Set `BUCKMOD_SOURCES`
to that directory and run `python3 -m unittest discover -s tests -v`.
The standalone library uses GCC. The consuming application chooses Clang.
The loopback registry builds archives from the checked-out rule trees.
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


The [publisher](registry/publish.py) validates catalogs using the local
Starlark files listed in `bootstrap.json`. Only package metadata goes
into the snapshot.
Register commands through `commands.bxl`. The public `validation.bzl`
exports `check_deps`, `check_entry` and `bind_imports` for checking
catalog records. The checks return a diagnostic string on failure.
Pass a copy of the dependencies to `bind_imports`, which adds extension
edges and returns the visible aliases on success.
