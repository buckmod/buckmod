# Dependency resolution

Buckmod assigns one canonical cell to each package identity. The root
selects sources and toolchains for the workspace. The [resolver data
model](data-model.md) explains how exact releases and source pins supply
dependencies and which records a consumer inherits.

## Package identity and local names

```python
module(
    "app",
    deps = {"fmt": "acme/fmt@1", "other": "vendor/fmt@2"},
    overrides = {"acme/fmt": local("checkout")},
)
```

The left side names a cell in the declaring package. BUCK files use
`fmt//:fmt` and `other//:fmt`. The resolver unifies requests by the complete
`owner/package` on the right, including requests made under different aliases.
Conflicting versions of one identity fail. Two different owners can publish
the same repository name. They occupy separate cells. The root keys
`overrides` by the complete identity. In this example
`checkout/MODULE.bzl` declares `module("fmt", ...)`.

Buckmod maps `owner/package` to the canonical cell `owner.package`. The lock
records this mapping in `[buckmod_packages]`. For example, the package
`buckmod/boost.asio` uses cell `buckmod.boost.asio`. An unqualified module
keeps its name. Resolution fails if two packages or a package and a workspace
cell claim the same cell name.

A published cell keeps its package name as a self alias when available.
Choose a different alias for a same-named dependency. Use `mod explain`
with a root alias or the full identity. A bare version selects a separate
flat module key, so `"fmt": "1"` cannot satisfy `acme/fmt@1`. Use the full
selector even for sibling repositories.

The same selectors work in `dev_deps`. The consuming root selects its own development tools.

## Root declaration

The resolver must be able to read `MODULE.bzl` before any dependency cells
exist. Buck2 evaluates this file in a dedicated Starlark environment. It
provides standard Starlark expressions and five constructors, `module`,
`git`, `archive`, `local` and `checkout`. Bind shared values to names and finish
with one direct `module(...)` call. Keep constructor names reserved.

The evaluator has no Buck configuration, file operations, Prelude or loader.
It rejects `load()`, function definitions and lambdas. A declaration cannot
choose its dependencies by consulting the previous cell graph. Put build
configuration and platform selection in the project's build files.

```python
module(
    name = "app",
    deps = {"client": "1", "wire": "codec@3.1", "server": "2"},
    dev_deps = {"test_runner": "1"},
    overrides = {"client": checkout("libs/client")},
)
```

* `deps` and `dev_deps` contribute direct root requirements. Only the root
  contributes development dependencies. A library's own tests must keep
  unavailable labels out of rules it declares in a consuming workspace.
* A string in `overrides` selects one exact version for all callers. A [source override](#source-dependencies) replaces
  both the release and its metadata.
  The root takes responsibility for compatibility.
* `checkout("libs/client")` in `overrides` keeps the selected release's
  dependency edges and reads the files from the named directory.
  Use `local("libs/client")` to read the checkout's own lock as well.
* The dictionary key is the local alias. The example imports `codec` as
  `wire//...`. Only aliases in `deps` appear in the public dependency map.
* `bootstrap` selects the infrastructure visible in the root. It defaults to
  `["buckmod", "prelude", "toolchains"]`.

A Git library's public lock record determines its direct dependencies and
`platform` imports. By default these include `prelude` and `toolchains`.
A C++ library uses them to load the consuming project's configuration. The consuming
root owns the launcher, BXL aliases and selected compiler.

An exact key such as `owner/package@version` selects a release record. Its optional
`deps` map binds aliases to exact package selectors. Rule packages
can request infrastructure through `"platform": ["prelude", "toolchains"]`.
Declare the names used in explicit loads and default attributes. A macro
passing a label string to a rule also needs that name to be visible at the
call site.

The consumer chooses the scope of each dependency. If a package is both
a development tool and a dependency of a public library, Buckmod resolves one
version and keeps the library's edge in the public lock. The root owns
`dev_deps`, `overrides` and `bootstrap`. Omit these fields from published records.

An HTTP record supplies `url` and `sha256`. The digest has 64 lowercase
hexadecimal digits and covers the downloaded bytes. Use a stable HTTP or
HTTPS URL, with HTTPS preferred. An optional `strip_prefix` selects a
normalized directory in the archive. Plain, gzip and Zstandard tar archives
are supported. Use only regular files and directories. Buck2 validates the
digest before extracting, then exposes sources to `load()` and `glob()`.
The resolver accepts simple URLs with no query string or fragment.

A Git record supplies
`git` and `commit`. Use HTTPS, SSH or an absolute local file URL and
a lowercase 40- or 64-digit hexadecimal commit ID. For 64 digits Buckmod
sets the Git object format to SHA-256. Keep credentials out of URLs.
Only import release records and build rules from trusted sources.

Local aliases and unqualified source names follow Buck2 cell naming rules. Use ASCII letters, digits and
underscores, with dots and hyphens allowed after the first character.
Versions also allow a plus sign after the first character. Each version
is an opaque exact identifier. Local paths use the same name syntax for
each component. Choose unique paths and avoid existing cell roots. The
resolver reserves the bootstrap names and standard Prelude aliases.
The name `registry` is available as an ordinary dependency alias. Selecting
a registry URL affects the Rust client's downloads and creates no cell.

## Source dependencies

Each value in `deps` or `dev_deps`
selects a source or requests an exact version. The root can mix them.

```python
module(
    "app",
    deps = {
        "client": git("https://example.org/client.git", commit = "0123456789abcdef0123456789abcdef01234567"),
        "server": "1",
    },
    dev_deps = {"checks": local("tools/checks")},
    overrides = {"codec": archive("https://example.org/codec.tar.gz", sha256 = "b" * 64)},
)
```

Suppose both `client` and `server` import `codec`. The override makes both
use the same archive. The application can import `client` and `server`.
It must list `codec` in its own `deps` to import that cell directly.

A source tree supplies its name and public edges at the cell root. The Git
cell root is the repository root. For an archive, `strip_prefix` selects
the directory containing `.buckconfig.d/modules.lock`. Regenerate and commit
the producer lock after changing its public declaration. For example, a library
can declare its own remote pin.

```python
module(
    "client",
    version = "2",
    deps = {"codec": archive("https://example.org/codec.tar.gz", sha256 = "a" * 64)},
    platform = ["prelude", "toolchains"],
)
```

Buckmod reads the public name, optional version, dependencies, aliases,
and platform imports. Only the root selects development dependencies and overrides.

Use `package` on `git`, `archive` or `local` to bind the source to a
specific identity. For example, `"format": local("vendor/fmt", package = "acme/fmt")`
makes `format//:fmt` refer to `acme/fmt`. If you omit `package`, the alias
is also the identity. A graph that loads the same Starlark rules under two
identities can produce incompatible providers. Use the same qualified
identity in every project, including consumers of the Git repository.

The resolver compares complete source pins, including origin and archive
prefix. Equal pins share a cell. Distinct pins for a name require an explicit
root override. When the root directly pins a source, its optional `version`
can satisfy matching exact requests for the same name. A mismatch fails
resolution. A root override takes precedence even over a version mismatch.
The lock identifies each selected tree as `git.<commit>`, `archive.<sha256>`
or `local` and records its fetch settings.

A local path is relative to the workspace root. Both `local(...)` and
`file:///` Git origins require a matching root pin or an override. This
keeps a producer lock from selecting directories on the consumer's
machine. Use `checkout(...)` in `overrides` to replace files while retaining a
release's edges. For a source cell use `local(...)` to read its own edges.

## Selection

Before resolving, the [Buckmod CLI](cli.md#unify-version-requests) can
propose exact root overrides for conflicting registry versions. The root
records accepted choices in `MODULE.bzl`. Buck2 follows the same selection
rules for every override, including those entered by hand.

1. Start with the root requirements. Follow the selected records' normal
   dependencies, applying root overrides before looking up each record.
   Conflicting requests identify both callers. Cycles report a closed path.
2. Bind each caller's direct dependencies and platform cells. Reject alias
   conflicts and references to undeclared dependencies.
3. Emit one deterministic configuration fragment. Remote cells use a
   logical `.buckmod/<canonical-cell>` mount. A local override points
   directly at its working tree. Unused overrides fail
   resolution to catch misspelled names.

The lock captures source selection. Buck2 still selects configurations.
Two paths through a diamond share a configured target when they reach the
same label and configuration. The same source can be compiled more than
once for different target platforms or build variants.

## Replaying exact records

A fresh checkout reuses the lock, the root declaration and direct source
locks. Registry discovery happens only when someone imports records.
For example, after declaring `"codec": "acme/codec@1"`, supply a JSON file
whose keys identify exact releases.

```json
{
  "acme/codec@1": {
    "url": "https://example.org/codec.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  }
}
```

Run `./buckmod sync` to extract the build fields from a verified catalog.
To supply the [release records](data-model.md#release-lookup) directly, use
`./buck2 mod resolve --records records.json` with a project-relative file. Supply all required
transitive releases in that file. The resolver looks up
exact keys during one evaluation. It checks the selected records against
locks from the workspace and its dependencies. A conflict for a required
key aborts resolution. An existing lock can still supply a withdrawn key.

A library may override a dependency locally while consumers need its
declared version. The public graph follows the original declarations.
The workspace graph follows root policy and includes development tools.
Both projections use the same release lookup.
Unrelated releases leave the project lock unchanged. Removing the final use of a record prunes it.
Adding that dependency back may require another explicit import.

The [HTTP import client](workspaces.md#select-a-registry) can prepare this
input automatically. A normal `mod resolve` replays the stored selection.
A missing release produces a diagnostic. The project needs no registry
cell, latest pointer or local registry cache. Git and archive cells may
still require downloads. Review the source and digest of imported records.
The lock check verifies consistency. Authentication of new release metadata
belongs to the import and publication process.

## Lock verification

Run `./buck2 mod check` to check the root workspace.
Buckmod evaluates the manifest and exact records to derive
the same settings as `:resolve`. It checks the following views of that selection.

| View | What the check catches |
| --- | --- |
| Effective configuration | Missing or changed versions, mappings, strict mode and source pins. It also catches unexpected archive prefixes, Git object formats and external sources for local overrides. |
| Buck2 cell table | Missing or conflicting canonical cell paths and leftover `.buckmod/<name>` mounts. The bootstrap cell `buckmod` can use this layout. Keep independent project cells outside it. |
| Root `.buckconfig.d/modules.lock` | Any difference from the generated file, including extra sections, duplicate keys, whitespace and changes hidden by another configuration layer. |

[BXL aliases](../README.md#bxl-aliases) use the consuming root's configuration.
A producer's private tools and aliases stay in its own workspace.

The `inputs` digest covers the declaration, exact release metadata and
producer records, including requests masked by an override. Editing ordinary
library source files leaves the selection unchanged. When the checker reports
a section and key, inspect overrides in `.buckconfig.local`, `--config-file` and
`-c`. A line number identifies the first file difference.

## Inspect the installed selection

`./buck2 mod graph` prints the locked workspace graph. Pass a root alias or
package identity to `./buck2 mod explain NAME` to see its source, requesters,
visible cells and override status. Both commands read the graph from the
project lock. They work in a cold checkout with no cached dependencies,
including when `MODULE.bzl` is missing or contains an error. Use `mod check`
to check freshness. Checking a source pin can trigger a download.

## Inspect a package interface

Check `./buck2 mod --help` for `inspect` in the project's pinned client.
Once the package is locked, query it by root alias or package identity.

```sh
./buck2 mod inspect regex
./buck2 mod inspect buckmod/re2 --targets
./buck2 mod inspect acme/codec --bindings
./buck2 mod inspect acme/codec --json
```

The report lists the selected version, source, canonical cell, root aliases,
public targets and binding points. Buck2 reads the selected cell's BUCK files
and their Starlark imports, which may require a download. A local checkout
reflects BUCK file edits immediately. Inspection leaves the lock unchanged.

With `deps = {"regex": "buckmod/re2@2026.12.8.1"}`, the target list includes
`regex//:re2`. Pass `--targets` for sorted labels alone. These are normal rules
with unrestricted public visibility. A package that supplies only Starlark
files can have an empty list. When the package has several root aliases,
pass the one you want to use. The package identity selects the first alias
in lexical order. For a transitive dependency, the CLI prints canonical
labels suitable for queries. Add a direct dependency before using its targets
in root BUCK files.

The workspace can supply a dependency through a
[`bindable_alias`](https://github.com/buckmod/buck2/blob/buckmod/docs/concepts/buckconfig.md#label_bindings)
even when the alias is private or transitive. Copy the canonical binding key
from `--bindings` into the root's `[label_bindings]` section or try it with
`--bind`. The root resolves the replacement label using its direct mappings.
For example, if the reported key is `acme.codec//:compression`, try
the system library defined by the root project.

```sh
./buck2 mod inspect acme/codec --bindings --bind acme.codec//:compression=//system:zlib
./buck2 cquery 'deps(acme.codec//:compression, 1)' --bind acme.codec//:compression=//system:zlib
```

All three queries support `--json`. `graph` returns the root mapping and
locked nodes. `explain` reports one selection, including its requests and
root aliases. `inspect` adds `targets` and `bindings` unless a filter omits
one of them. Each binding contains its canonical `label`, the package's
`default`, the current `actual` and an `overridden` flag. The values preserve
unconfigured `select()` expressions. Use `cquery` to check the selected
dependency under a particular configuration.

## Update the lock

`./buck2 mod resolve` takes a workspace writer lock shared by all daemon
isolation directories. The client snapshots `MODULE.bzl`, the optional
project-relative `--records` file and the existing lock. It rechecks the
files before installing the result. If any contents changed, review the
edits and retry. Keep local producer locks stable while resolving.

The client stages the result outside `.buckconfig.d`, preserves an existing
lock's permissions and replaces it atomically. Identical output leaves
the file in place. Direct BXL execution prints the proposed lock.

## Recover a damaged lock

A syntax error in a generated configuration file can prevent daemon startup.
Restore a known good lock from version control when possible. To keep a
damaged copy for inspection, run `./buck2 mod recover`. This client-only
command moves the lock to `modules.lock.bak` at the workspace root. Move
any earlier backup aside first. Review and remove the backup after recovery.

Restore the saved selection or regenerate it with `./buck2 mod resolve`.
For registry pins, restore the original exact records with `--records FILE`
or import available records with `./buckmod sync`. A withdrawn record may
only be available in an older lock. Run `./buck2 mod check` after recovery.

## Loading boundaries

Buck2 fixes the cell map before BXL executes. The bundled resolver's
`resolve` and `check` entry points use `ctx.module_sources` to evaluate
the declaration and read producer locks. Buck2 checks the bundle identity,
script path and entry point. A local cell with the same label cannot use
this interface. Ordinary `ctx.fs.read_text` reads a regular file within
the specified cell.

For each direct Git or archive pin, the external cell implementation can
materialize the tree. The resolver reads its lock and leaves the producer's
manifest unevaluated. Local pins read the same file from the checkout.
The next Buck2 invocation uses the new mappings.

The [lock projections](data-model.md#what-the-lock-stores) separate public
requirements, replay inputs and the graph used for offline inspection.
Two branches may request different revisions of a source. The root can
override that conflict. Contradictory descriptions of the same identity
and pin fail before replacement.

The root controls all generated mappings. Under strict mode a missing or
empty row grants self access only. A dependency's own `[cell_aliases]`
cannot widen its mapping. `buck2 audit cell --aliases` shows build aliases
for the current cell. CLI target patterns also accept canonical names, which
take precedence over conflicting aliases on the command line. Buck2 still
loads each requested target with its own build aliases. Target visibility and
execution sandboxing remain separate concerns.

Keep application-only imports in files loaded by the application. When
publishing a library, its `PACKAGE` and `BUCK` files must load successfully
with only the declared dependencies. Starlark resolves top-level imports
even when a later function would skip the call.
