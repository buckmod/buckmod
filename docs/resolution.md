# Resolution and extensions

Buckmod assigns one version and one Cell to each module name. A root
project can combine registry records and source modules. A registry record
supplies published dependency edges. A source override supplies a
`MODULE.bzl` that describes those edges. The root selects the sources,
build rules and toolchains for the entire graph.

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
  including extensions. A [source override](#source-overrides) replaces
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
  `["buckmod", "prelude", "toolchains"]`. The resolver's own example uses
  `registry` in place of `buckmod` because the example hosts the resolver.

A registry maps `name@version` to an object with optional `deps`,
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
Only use trusted registry snapshots and build rules.

Names are workspace-wide cell names. Use ASCII letters, digits and
underscores, with dots and hyphens allowed after the first character.
Versions also allow a plus sign after the first character. Each version
is an opaque exact identifier. Local paths use the same name syntax for
each component. Choose unique paths and avoid existing cell roots. The
resolver reserves the bootstrap names and standard Prelude aliases.

## Source overrides

Use an override to develop against a working tree, consume an unpublished
commit or pin an upstream release archive. The value in `deps` records
the version the caller requested. The root pin takes precedence over
every request for that name, so the requested version needs no registry
entry. An override alone grants no visibility.

```python
load("@buckmod//:defs.bzl", "archive_override", "git_override", "local_path_override", "module")

manifest = module(
    "app",
    deps = {"client": "2", "server": "1"},
    overrides = {
        "client": git_override(
            remote = "https://example.org/client.git",
            commit = "0123456789abcdef0123456789abcdef01234567",
        ),
        "server": archive_override(
            url = "https://example.org/server-1.tar.gz",
            sha256 = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            strip_prefix = "server-1",
        ),
        "codec": local_path_override("libs/codec"),
    },
)
```

For example, `client` and `server` can both request `codec`. Both see the
same local tree. The application sees only `client` and `server`.
Each selected tree must contain a root `MODULE.bzl` like this one.

```python
load("@buckmod//:defs.bzl", "module")

manifest = module("client", deps = {"codec": "3"}, platform = ["prelude", "toolchains"])
```

The declared name must match the override key. A manifest can load helpers
from its own cell and Buckmod. Buck2 evaluates these files as Starlark.
Use trusted sources. Keep imports needed only by a development workspace
out of the manifest's top-level loads.

The resolver reads `deps`, `rename`, `tags`, `use_repo` and `platform`.
A package may set `dev_only = True` or declare a role such as
`toolchain_role = "cxx"` for a root registration. The consumer supplies
its own development dependencies, toolchain selections, extension
implementations, bootstrap cells and overrides. A library's private pins
never redirect another caller's fetches. Pin each unpublished transitive
module at the root. Remaining dependencies use the registry.

Git and archive pins follow the URL and digest rules above. Local paths
must be normalized directories under the workspace. Use `local_paths` for
a working copy that retains registry metadata, including trees that lack
a manifest. Choose one method per name. For upstream projects with only
BUCK files, publish a registry record describing their dependencies.

Run `./buck2 mod resolve` after editing the declaration and `./buck2 mod check`
in CI. The launcher accepts Buck2 options after the command, for example
`./buck2 mod check -c cell_mappings.client=codec`. Use `./buck2 mod explain codec`
to see all requests and the selected source. The lock identifies a Git
revision as `git.<commit>`, an archive as `archive.<sha256>` and a local
tree as `local`. It also records the URL, archive prefix or local path.
The `_bm_` cell prefix is reserved for discovery.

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

## Lock verification

Run `./buck2 mod check` to check the root workspace.
Buckmod evaluates the manifest, registry and extension functions to derive
the same settings as `:resolve`. It checks three views of that selection.

| View | What the check catches |
| --- | --- |
| Effective configuration | Missing or changed versions, mappings, strict mode, source pins, toolchain roles, artifacts and ordered SDK profiles. It also catches unexpected archive prefixes, Git object formats and external sources for local overrides. |
| Buck2 cell table | Missing or conflicting canonical cell paths and leftover `.buckmod/<name>` mounts. The bootstrap cells `buckmod` and `registry` can use this layout. Keep independent project cells outside it. |
| Root `.buckconfig.d/modules.lock` | Any difference from the generated file, including extra sections, duplicate keys, whitespace and changes hidden by another configuration layer. |

The file check uses a Buck2 source artifact and a BXL dynamic action.
Keep a build file at the project root so Buck2 can assign the lock to a
package. The default name is `BUCK`. Register an execution platform for
the action, for example `prelude//platforms:default` in
`[build] execution_platforms`. Platform resolution can load rules imported
by the root `PACKAGE`. Application targets and their source archives stay
lazy. Buck2 verifies archive contents on first use.

The `inputs` field summarizes root declarations, extension versions,
toolchain revisions and arguments, resolver and registry pins, and source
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
input for this extension. A function returns ordinary version requests.
In the example the registry supplies both adapter releases and the full
adapter declares its framework dependencies. A library importing that output can load
`@project_tests//:defs.bzl`. The stub returns no test declarations.
The actual rule call stays in the library's BUCK file.

## Loading boundaries

Buck2 fixes the cell map before BXL executes, and Starlark resolves
`load()` before calling a macro. Keep all extension imports in the
bootstrap environment. Use an explicit lock update when adding a cell.
The client first asks BXL for a temporary cell table. Buck2 fetches
reachable source overrides as the resolver reads their manifests.
Registry-backed packages keep their metadata in the index and can defer
source downloads until the build. The checker captures the build's cell
table and effective settings before applying the discovery configuration.

With no workspace `PACKAGE` or `BUCK_TREE`, BXL evaluates independent
manifest requests together using temporary `PACKAGE` files and
`ctx.lazy.read_package_value`. Buck2 inherits workspace package settings
across cell boundaries. Those settings can import toolchains that the
first lock has yet to register. In workspaces with a root package file,
BXL therefore emits ordinary Starlark loads for each newly reached batch
of source modules. Each additional batch needs a new BXL request. Both
paths use the same graph traversal, validation and lock format. The
temporary cells disappear when the command exits.

With [workspace commands](../README.md#workspace-commands), the client
runs these requests over one connection under a single build ID. It
selects the command from the root configuration before loading provider
code. For example, a library may register its own `mod.resolve` and a
command from a private development tool. When an application consumes
that library, only the application's registrations apply. Resolving the
library's public dependencies never requires that private tool.

The client stores generated Starlark and configuration inputs under
`.buck2-commands/<digest>/`. Buck2 must be able to read them as sources.
Ignore the directory in Git and keep it visible to Buck2. Repeating a
query reuses matching files. Old snapshots can be removed when no command
is running. Only `mod.resolve` in the example has an output registration.
The client checks the original lock for concurrent edits before replacing
it and preserves the file when its contents match. The Python launcher
uses a temporary directory and separate invocations for the same steps.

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
