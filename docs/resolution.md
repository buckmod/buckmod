# Resolution and extensions

Buckmod assigns one version and one canonical cell to each package identity. A root
project can combine registry records and source modules. A registry record
supplies published dependency edges. A source override supplies a
producer lock that describes those edges. The root selects the sources,
build rules and toolchains for the entire graph.

## Package identity and local names

```python
manifest = module(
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
`overrides` and `local_paths` by the complete identity. In this example
`checkout/MODULE.bzl` declares `module("fmt", ...)`.

The lock records package identities in `[buckmod_packages]`. Generated cell
names start with the reserved prefix `_bmr_`. The owner and repository
are separated by two underscores. A published cell keeps its repository
name as a self alias when that name is available. Explicitly choose a
different alias for a same-named dependency. Use `mod explain` with a root
alias or the full identity. Extension hooks see the full identity.

The same selectors work in `dev_deps` and toolchain registrations.
Use `toolchain("buckmod/rules_cpp_toolchain", "0.1.2")` or pass
`rules = "buckmod/rules_cpp_toolchain@0.1.2"` to the clangup extension.
The toolchain role still selects the workspace alias such as `cxx_rules`.

## Root declaration

```python
load("@buckmod//:defs.bzl", "extension", "module")
load("//tools:tests.bzl", "tests")

manifest = module(
    name = "app",
    deps = {"client": "1", "codec": "3.1", "server": "2"},
    dev_deps = {"test_runner": "1"},
    overrides = {"codec": "3.1"},
    local_paths = {"client": "libs/client"},
    tags = {"testing": "enabled"},
    use_repo = {"testing": ["project_tests"]},
    rename = {"codec": "wire"},
    extensions = {"testing": extension(version = "1", implementation = tests)},
)
```

* `deps` and `dev_deps` contribute direct root requirements. Only the root
  contributes development dependencies. A library's own tests must keep
  unavailable labels out of rules it declares in a consuming workspace.
* [`toolchains`](toolchains.md) registers one implementation for each
  requested role. The root selects the implementation and its version.
  Each rule module resolves its ordinary dependencies through the same graph.
* A string in `overrides` selects one registry version for all callers,
  including extensions. A [source override](#source-dependencies) replaces
  both the release and its metadata.
  The root takes responsibility for compatibility.
* `local_paths` replaces the selected source with a project-relative
  working tree. The same registry record still determines the dependencies.
  Local content can change independently of the lock. A registry record
  may omit the source fields when the root supplies a local path.
* `extensions` assigns a function and an explicit version to each hook.
  Bump the version when changing a local implementation. `tags` holds
  JSON-compatible inputs for the registered hooks.
* `use_repo` maps each extension name to the list of selected outputs the
  caller imports. `rename` maps a direct or imported name to its local alias.
  The example declares `codec` and refers to its targets as `wire//...`.
* `bootstrap` selects the infrastructure visible in the root. It defaults to
  `["buckmod", "prelude", "toolchains"]`. The resolver example uses
  `["prelude", "toolchains"]` because the root hosts Buckmod itself.

A Git library's public lock record determines its direct dependencies and
`platform` imports. In a C++ starter, [declare both platform cells](toolchains.md#share-a-library-through-git)
so that its `PACKAGE` can load the consuming toolchain. The consuming
root owns the launcher, command registrations and selected compiler.

A registry maps `owner/package@version` to an object with optional `deps`,
`dev_deps`, `tags`, `rename` and `use_repo` in the same forms. Rule packages
can request infrastructure through `"platform": ["prelude", "toolchains"]`.
Declare the names used in explicit loads and default attributes. A macro
passing a label string to a rule also needs that name to be visible at the
call site.

A record marked `"toolchain": "cxx"` requires an explicit root registration.
A record marked `"dev_only": true` can only be a direct root development
dependency. Both restrictions apply to extension outputs and local paths.
Records with `artifacts` supply toolchain inputs. The resolver rejects attempts
to import them as source cells. The root owns `toolchains`, `extensions`,
`overrides`, `local_paths` and `bootstrap`. Omit these fields from published
module records.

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

## Source dependencies

Each value in `deps`, `dev_deps`, a toolchain registration or an extension
result selects a source or requests an exact version. The root can mix them.

```python
load("@buckmod//:defs.bzl", "archive", "git", "local", "module")

manifest = module(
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
load("@buckmod//:defs.bzl", "archive", "module")

manifest = module(
    "client",
    version = "2",
    deps = {"codec": archive("https://example.org/codec.tar.gz", sha256 = "a" * 64)},
    platform = ["prelude", "toolchains"],
)
```

Buckmod reads the public name, optional version, dependencies, aliases,
tags, extension imports, platform imports and role. Only the root chooses
development dependencies, toolchain registrations, overrides and
extension implementations. Declare a development tool with `dev_only = True`
and a compiler package with `toolchain_role = "cxx"`.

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
machine. Use `local_paths` to replace files while retaining a registry
record's edges. For a source cell use `local(...)` to read its own edges.

## Selection

1. Start with the root requirements. Follow the selected records' normal
   dependencies, applying root overrides before looking up each record.
   Conflicting requests identify both callers. Cycles report a closed path.
2. Run registered extensions in name order. Every extension sees the same
   resolved application graph. A missing handler for a tag is an error.
3. Merge extension requests and follow their transitive dependencies with
   the same version and conflict rules. Packages introduced during this
   step cannot introduce new tags. Declare a tagged package in the initial
   graph when its tags need processing.
4. Bind each caller's `use_repo` imports and rename its direct dependencies.
   Check for unknown outputs, alias conflicts and cycles including those
   introduced by the imports.
5. Emit one deterministic configuration fragment. The cell name is the
   module name. Remote cells use a logical `.buckmod/<name>` mount. A local
   override points directly at its working tree. Unused overrides fail
   resolution to catch misspelled names.

The lock captures source selection. Buck2 still selects configurations.
Two paths through a diamond share a configured target when they reach the
same label and configuration. The same source can be compiled more than
once for different target platforms or build variants.

## Replaying exact records

A fresh checkout reuses the lock, the root declaration and direct source
locks. Registry discovery happens only when someone imports records.
For example, after declaring `"codec": "acme/codec@1"`, supply a JSON file
whose keys are exact identities.

```json
{
  "acme/codec@1": {
    "url": "https://example.org/codec.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  }
}
```

Run `./buck2 mod resolve --records records.json` from the project root.
The path is project-relative. Include transitive records, extension outputs
and complete SDK releases needed by the new graph. The resolver merges
these inputs with locked and inherited records. Contradictory records for
the same identity abort resolution. Releasing an unrelated package leaves
the project lock unchanged. Removing the final use of a record prunes it.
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
Buckmod evaluates the manifest, exact records and extension functions to derive
the same settings as `:resolve`. It checks the following views of that selection.

| View | What the check catches |
| --- | --- |
| Effective configuration | Missing or changed versions, mappings, strict mode, source pins, toolchain roles, artifacts and ordered SDK profiles. It also catches unexpected archive prefixes, Git object formats and external sources for local overrides. |
| Buck2 cell table | Missing or conflicting canonical cell paths and leftover `.buckmod/<name>` mounts. The bootstrap cell `buckmod` can use this layout. Keep independent project cells outside it. |
| Root `.buckconfig.d/modules.lock` | Any difference from the generated file, including extra sections, duplicate keys, whitespace and changes hidden by another configuration layer. |

[Command groups](../README.md#workspace-commands) follow the root cell mapping.
Only the consuming workspace registers groups. Buckmod reads a dependency's
public record as data. The producer can load local helpers and register
commands that the consuming workspace does not have.

Buck2 tracks the lock with `ctx.fs.read_text`. This works before loading
the root package or configuring an execution platform. A source dependency
can change a local helper without changing its public requirements. Regenerate
the producer lock first so a consumer sees any resulting dependency changes.

The `inputs` field summarizes root declarations, extension versions,
toolchain revisions and arguments, the resolver pin, exact release metadata and source
overrides. It includes the public records read from source trees, even
when a root override masks a changed version request. Editing ordinary
files in a local tree leaves the lock valid. Buck2 tracks those files
and loaded Starlark helpers separately. A change to a local helper can
alter the resolved graph while `inputs` stays the same. The checker always
uses the resolved settings and the full file. It never treats a matching
`inputs` digest as proof that the lock is current.

When the checker reports a section and key, inspect overrides in
`.buckconfig.local`, `--config-file` and `-c`. A line number identifies
the first file difference. Run `./buck2 mod resolve` to replace the whole
lock atomically. A failed resolution leaves the old file intact.
If malformed configuration prevents Buck2 from starting,
move the broken lock outside `.buckconfig.d` first. The bootstrap cells
in the project configuration let the resolver start with no lock.

## Extension example

A library supplies a tag to configure a hook and imports the result it uses.

```json
{
  "tags": {"testing": "inline"},
  "use_repo": {"testing": ["project_tests"]}
}
```

The application supplies a function
in a statically loaded Starlark file such as `tools/tests.bzl`.

```python
def tests(ctx):
    if ctx.tags.get(ctx.root) == "enabled":
        return {"project_tests": "full"}
    if ctx.tags:
        return {"project_tests": "stub"}
    return {}
```

`ctx.root` is the application name. `ctx.versions` maps selected module
names to versions. `ctx.tags` maps each participating module name to its
input for this extension. A function returns dependency requests, including source pins.
In the example the registry supplies both adapter releases and the full
adapter declares its framework dependencies. A library importing that output can load
`@project_tests//:defs.bzl`. The stub returns no test declarations.
The actual rule call stays in the library's BUCK file.

## Loading boundaries

Buck2 fixes the cell map before BXL executes, and Starlark resolves
`load()` before calling a macro. Keep all extension imports in the
bootstrap environment. Use an explicit lock update when adding a cell.
Workspace Commands v1 lets a command prepare one temporary cell table.
Buckmod evaluates the root declaration and asks the client to mount its
source pins, including overrides. Buck2 fetches each cell through the
ordinary external cell mechanism. The same BXL entry then reads the
producer locks with `ctx.fs.read_text`. It checks the root digest again
and returns the result. A graph with no source pins completes in one call.

Format 5 retains a `# buckmod.package` JSON record on the second line of
the native configuration file. Its `public` field preserves the original
requirements, `sources` carries portable transitive pins and their public
edges, and `registry` carries reachable exact versions. Each source branch
must supply its own transitive pins. Buckmod merges matching records by
identity and pin. Two branches may request different revisions of one
library. The consuming root resolves that conflict with an override.
A contradictory description of the same pin fails before replacement.

The third line, `# buckmod.records`, stores additional inputs for replay
at this root. These include development dependencies, extension outputs,
private selections and SDK release metadata. Public records are reused
from the second line. Consumers read only the public projection of a
producer lock. Root-only records are still readable by anyone with the
source tree, so keep credentials out of both sections.

With [workspace commands](../README.md#workspace-commands), the client
runs these requests over one connection under a single build ID. It
selects the command from the root configuration before loading provider
code. For example, a library may register its own `mod.resolve` and a
command from a private development tool. When an application consumes
that library, only the application's registrations apply. Resolving the
library's public dependencies never requires that private tool.

The client caches completion hints under `.buck2-commands/`.
Ignore it in Git. Only `mod.resolve` writes the registered lock. It checks
for concurrent edits and preserves the file when its contents match.

One extension can return several version requests. The resolver selects
them all, but each caller sees only the ones named in its own `use_repo`.
Tags alone grant no names. A caller can import an output without supplying
a tag. For example, when an extension returns both `full_tests` and `stub`,
a library can set `"use_repo": {"testing": ["stub"]}` and
`"rename": {"stub": "project_tests"}`. Its BUCK file keeps loading
`@project_tests//:defs.bzl`. No sibling gets this binding automatically.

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

When a local path already belongs to a managed cell, the client reuses
that cell for the read.
