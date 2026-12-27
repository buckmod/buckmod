# Buckmod

Buckmod resolves a root `MODULE.bzl` and a pinned registry into a Buck2
configuration fragment. Commit the fragment and use ordinary Buck2 commands
to build a fresh checkout. Buck2 fetches HTTP archives and Git revisions when
it first loads their cells. The resolver runs only when you ask BXL to
update or inspect the graph.

A module is a versioned source tree with a Buck2 build. It can contain many
packages, targets and languages. The application chooses toolchains, platforms
and build rules. Each dependency sees the names it imports directly.

For a short guide to updating locks and diagnosing cell visibility, see the
[Buckmod skill](.agents/skills/buckmod/SKILL.md).

## Run the example

Install [DotSlash](https://dotslash-cli.com/) and run the checked-in
`./buck2` launcher. It pins [Buck2 2026-12-15-clangup.1](https://github.com/zhscn/clangup/tree/main/tools/buck2)
with HTTP archive cells and strict cell mappings. DotSlash downloads the
host archive from R2 on first use and verifies its SHA-256 digest.
Use this launcher for every workspace command so build files and BXL
agree on which dependency names are visible.

The sample uses a local registry and local source trees.

```sh
./buck2 build //:sample --show-output
./buck2 bxl //mod.bxl:graph
./buck2 bxl //mod.bxl:explain -- --name common
./buck2 bxl //mod.bxl:check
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
./buck2 bxl //mod.bxl:resolve > modules.lock.tmp &&
    mv modules.lock.tmp .buckconfig.d/modules.lock
```

## Add Buckmod to a project

Copy `buck2` to the project root and commit it with the executable bit set.
Use `root` as the name of the project cell. Register the resolver
and registry before running BXL. Local checkouts can use the paths below
directly. To bootstrap from HTTP, merge these entries into `.buckconfig` and
replace the example URLs and digests. Each digest covers the compressed
archive bytes. The resolver archive contains `defs.bzl`, `mod.bxl`,
`extensions/` and `internal/`. The registry archive contains `index.json`.

```ini
[cells]
root = .
buckmod = tools/buckmod
registry = tools/registry
prelude = prelude
toolchains = toolchains
none = none

[external_cells]
prelude = bundled
buckmod = archive
registry = archive

[external_cell_buckmod]
url = https://example.org/buckmod.tar.gz
sha256 = <64 lowercase hexadecimal digits>
strip_prefix = buckmod-1

[external_cell_registry]
url = https://example.org/registry.tar.gz
sha256 = <64 lowercase hexadecimal digits>
strip_prefix = registry-1

[cell_mappings]
buckmod = root,registry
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

Create `MODULE.bzl` at the project root.

```python
load("@buckmod//:defs.bzl", "module")

manifest = module(
    name = "app",
    deps = {"calc": "1.0"},
)
```

A corresponding registry snapshot might contain:

```json
{
  "calc@1.0": {
    "url": "https://example.org/calc-1.0.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "strip_prefix": "calc-1.0"
  }
}
```

Keep resolution in BXL. A library may ship its development `MODULE.bzl`
and lock unchanged. Its `PACKAGE` files can load a shared configuration
interface through `@toolchains`. Ordinary targets need no imports from
Buckmod or the registry.

Generate the lock once and after changing dependencies. Buck2 reads
configuration before running BXL. Keep the temporary output outside
`.buckconfig.d` until the resolver exits successfully. The file check
uses the root package to track the lock. An empty root `BUCK` file
is sufficient with the default build file name.

```sh
mkdir -p .buckconfig.d
test -f BUCK || touch BUCK
./buck2 bxl buckmod//mod.bxl:resolve > modules.lock.tmp &&
    mv modules.lock.tmp .buckconfig.d/modules.lock
./buck2 bxl buckmod//mod.bxl:check
./buck2 targets calc//...
```

Use an exported label such as `calc//math:math` in a normal `deps` attribute.
Commit the declaration, configuration, root `BUCK`, any root `PACKAGE` and
`.buckconfig.d/modules.lock` together.

## Inspect and verify

| Command suffix for `buck2 bxl buckmod//mod.bxl` | Result |
| --- | --- |
| `:resolve` | Print a complete replacement lock to stdout. |
| `:check` | Verify the complete lock file, effective settings and registered cells. |
| `:graph` | Show versions and direct edges, including imported extension outputs. |
| `:explain -- --name calc` | Show the source, visibility mapping and incoming requests. |

Run `:check` in CI before building, with the same configuration overrides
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
sample lock and archive cells. To run the same integration suite locally,
place the four sibling checkouts listed in the workflow under one directory,
using `buckmod-registry` for the registry checkout. Set `BUCKMOD_SOURCES`
to that directory and run `python3 -m unittest discover -s tests -v`.
The standalone library uses GCC. The consuming application chooses Clang.
The loopback registry builds archives from the checked-out rule trees.

The small [unit fixture](tests/fixtures/unit) exposes the single test case
needed to check development-only edges and flags. Set `BUCKMOD_MTEST` to
a local mtest checkout to run that case with the full runner. The registry
repository separately tests published snapshots at their recorded revisions.
