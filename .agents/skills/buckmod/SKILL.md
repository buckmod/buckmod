---
name: buckmod
description: Set up Buck2 workspaces with Buckmod, resolve MODULE.bzl dependencies, verify modules.lock, debug scoped cell mappings, and import and replay exact release records. Use for workspace questions, Git pins, registry sync, MVS and add, remove, update, unify or outdated with the optional Rust CLI. Use buck2-cpp for C++ module compilation and editor diagnostics.
---

# Buckmod workspaces

For a new C++ project follow [bootstrap](#bootstrap-or-publish). In an
existing checkout inspect `.buckconfig`, `MODULE.bzl` and
`.buckconfig.d/modules.lock`. `./buck2` selects the build client and its bundled resolver.
Keep `buckmod = .buckmod/buckmod` in `[cells]`, `buckmod = bundled` in
`[external_cells]` and `buckmod = root` in `[cell_mappings]`. Verify
`./buck2 mod --help` before resolving the first lock. Edit the resolver
in the [Buck2 fork](https://github.com/buckmod/buck2/tree/buckmod/buckmod).
The Buckmod repository owns the CLI, registry transport and publishing tools.

Use one final `module(...)` call in `MODULE.bzl`. Bind shared values above
the call. The dedicated evaluator provides `module`, `git`, `archive`,
`local` and `checkout`. Keep `load()`, functions and Buck configuration
reads in build files.

## Build or update a checkout

Build a locked checkout directly. In CI run `./buck2 mod check` before
any regeneration. Inspect `./buck2 --version` and the DotSlash launcher
when the project lacks `mod`. Use the executable `buck2` asset from a
[pinned fork release](https://github.com/buckmod/buckmod/blob/main/docs/workspaces.md#pin-the-buck2-release).
Review its URLs and digests before committing it. The launcher pins Buck2,
Prelude and the resolver together. Inspect the installed selection offline with
`./buck2 mod graph` and `./buck2 mod explain NAME`. Check for drift with
`./buck2 mod check`. If lock syntax prevents startup, restore the tracked
file or run `./buck2 mod recover` to save it as `modules.lock.bak` before
regenerating. Use `./buck2 mod explain cxx_rules` for provider
selection and `./buck2 bxl explain -- --target root//app:app` for the
configured compiler and runtime.

For literal `deps` and `dev_deps`, use the optional
[dependency editor](https://github.com/buckmod/buckmod/blob/main/docs/cli.md#install-the-cli).
Run `./buckmod --version` from the project root. The starter includes
the launcher. For other projects, use the executable `buckmod` asset
from a [CLI release](https://github.com/buckmod/buckmod/releases).
Keep this pin independent of the project's `./buck2` resolver.
Inspect `./buckmod outdated --json`. Preview `./buckmod add OWNER/NAME@VERSION`,
`./buckmod remove ALIAS` or `./buckmod update ALIAS` with `--dry-run`.
Use `--dev` on add to put the dependency in `dev_deps`.
Use `deps` when downstream projects need the package. Use `--registry URL` for
a private catalog. Use explicit `owner/package@version` selectors for
namespaced dependencies, including siblings from the same owner. For direct sources,
put the qualified identity in `package` and keep the alias as the key.
The Rust CLI defaults to the final path component. Use `--as` to change it.
Expect Git dependencies to appear as `pinned`. Supply a full commit to
`./buckmod update ALIAS --rev COMMIT`. Bulk updates consider literal
registry versions only.

Check `./buckmod update --help` for `--upstream` before applying the
[version policy](https://github.com/buckmod/buckmod/blob/main/docs/cli.md#choose-a-registry-version).
Unversioned `add` chooses the highest numeric release. Exact selectors
always pin the given version. For four-part pins such as `12.2.1.1`,
default updates keep the first three components fixed. Compare `revision`
and `upstream` in `./buckmod outdated --json`. To upgrade upstream too,
preview `./buckmod update ALIAS --upstream --dry-run`. One- to three-part
versions can advance across major releases by default.
Confirm interactively or use `--yes` for an authorized scripted edit.
The client resolves and verifies accepted edits. Check the resulting
manifest and lock diff together.

For version conflicts, check `./buckmod unify --help` and preview
[minimal version selection](https://github.com/buckmod/buckmod/blob/main/docs/cli.md#unify-version-requests)
with `./buckmod unify --dry-run`. The CLI proposes root `overrides` at
the highest requested revision of each upstream release. Registry `add`
and `update` include this step in their diff. Default unification requires
four-part requests with matching first three components. Use `--upstream`
only after reviewing compatibility across upstream versions. On `update`
it also affects direct upgrades. Keep existing overrides under manual
control. Check the effective selection with `./buck2 mod explain OWNER/NAME`
and test the consumer. Remove obsolete overrides by hand.

Edit computed pins and source conflicts at their
definitions, then regenerate the lock. Use `./buckmod sync` to supply missing
registry records. Commit the manifest and lock together.

```sh
./buck2 mod resolve
./buck2 mod check
```

The root owns [BXL aliases](https://github.com/buckmod/buckmod/blob/main/README.md#bxl-aliases). Inspect
`[bxl_aliases]` and run `./buck2 bxl compdb -- --help` after changing a
provider. Remove unused aliases when dropping a development dependency.
The toolchain supplies `explain` independently. Keep Buck2 options before
`--` and script arguments after it. Use `./buck2 bxl buckmod//mod.bxl:resolve`
to preview a lock. Only the native `mod resolve` installs it.

Run the check with the build's overrides. It compares generated bytes,
effective settings and cell paths. Verification can run before loading a
root BUCK file or execution platform. Inspect local overrides for a section/key mismatch.
Run the resolver check even when the recorded inputs digest matches.

Check `./buck2 mod --help` for `inspect` before querying a
[package interface](https://github.com/buckmod/buckmod/blob/main/docs/resolution.md#inspect-a-package-interface).
Use `./buck2 mod inspect NAME --targets` for public targets and `--bindings`
for workspace binding keys. Inspection loads BUCK files and can fetch cells.
Map `owner/package` to the canonical cell `owner.package`. For example,
`buckmod/boost.asio` maps to `buckmod.boost.asio`. Copy the canonical key
such as `acme.codec//:compression` for `--bind` even for transitive packages.
Use direct aliases in BUCK files. The root's direct mappings resolve the
replacement. Compare `default` and `actual` in
`mod inspect NAME --json`, then use `cquery` to evaluate configured selections.

If a direct query or build of a dependency reports `<unspecified>`, check
`[parser] default_target_platform` in the root `.buckconfig` (Buck2
`2027-01-01.2` or later). Use `toolchains//config:default` in the C++ starter
or `prelude//platforms:default` in a standalone port. An explicit
`--target-platforms` option, the target's own platform and matching detector
entries take precedence, in that order. Verify the resolved platform with
`./buck2 cquery 'regex//:re2'` for a workspace with the `regex` alias.

Use `./buck2 mod graph` and `./buck2 mod explain <module>` to follow requests, pins and
visible aliases. A label accepted by the CLI may still be invisible in a
BUCK file. Check that cell's direct `deps` keys and
`platform` imports. Keep the selected toolchain and `dev_deps` at the root.
Guard test-only labels in shared Starlark code before declaring rules.
Top-level loads resolve before those guards. The resolver defaults
`platform` to `["prelude", "toolchains"]`. The C++ starter relies on
this default. If a library overrides `platform`, verify that the list
still includes the cells used by its `PACKAGE` and build rules.
Check a real importer in a second workspace. A valid lock can still omit
a cell used only when Buck2 loads a package.

Use `git(remote, commit=...)`, `archive(url, sha256=..., strip_prefix=...)`
or `local("libs/name")` directly in `deps` or
`dev_deps`. A string requests an exact version.
Each source tree needs a committed `.buckconfig.d/modules.lock` with a
`buckmod.package/v1` public record.
A direct source can satisfy an exact version if its public record declares that
version. Use root `overrides` for graph-wide replacements. Confirm transitive
local paths and file Git origins at the root. Keep local paths project-relative.
Key `deps` and `dev_deps` by local alias. Keep identity explicit with
`"wire": "acme/codec@1"` or `"wire": local("libs/codec", package = "acme/codec")`.
Use `overrides = {"acme/codec": checkout("libs/codec")}` to keep the
published edges while editing files.

The starter defaults to an installed compiler. For the optional clangup
adapter, check the `compiler_inputs` load in `buck/rules.bzl`, the target
profiles in `buck/sdk.bzl` and release records in `buck/pins.json`.
These files are direct build inputs. Check the [toolchain
guide](https://github.com/buckmod/buckmod/blob/main/docs/toolchains.md).
Run `./buck2 mod resolve` in
each producer and check its lock before tagging. The bundled resolver reads
direct producer locks through Buck2. Transitive source edges come from their locks.

## Bootstrap or publish

Use [buck2-cpp-starter](https://github.com/buckmod/buck2-cpp-starter) for a new C++ workspace.
Install Git, uv, DotSlash, Python 3.11+ and a C++ toolchain. Review the template before
granting task execution. Run from the parent of the destination directory.

```sh
uvx copier copy --trust --defaults gh:buckmod/buck2-cpp-starter demo
cd demo
./buck2 run //app:app
./buck2 test //...
```

Pass `--data project_name=calc` to override the directory name. Copier
defaults to Registry versions and supplies the exact release records
to `./buck2 mod resolve --records`. `./buck2` can initialize and check
this selection on its own. Pass `--data dependency_source=git` to select
Git pins. Inspect `.copier-answers.yml` for the saved choice and
`MODULE.bzl` for the project's current dependency sources. The starter
repository checkout uses Git for its development workspace.
Commit the answers file, both launchers and the lock. For template updates between
tags start with a clean checkout, review the template, run
`uvx copier update --trust` and inspect the diff.

For an existing project, select exact releases in `MODULE.bzl` first.
[Import the selected records](https://github.com/buckmod/buckmod/blob/main/docs/workspaces.md#select-a-registry).
Run `./buckmod sync` from the project root to import missing releases
from `https://registry.buckmod.dev`.
Set `BUCKMOD_REGISTRY` or pass `--registry URL` on each private import.
`--offline` reuses cached metadata. Buck2 can still fetch source archives. For a
project-relative JSON release map, run `./buck2 mod resolve --records FILE`
in the project. Pass only source pins, `deps` and `platform` in each value.
Review the manifest and lock together. Subsequent checks
reuse locked metadata. The [resolver data model](https://github.com/buckmod/buckmod/blob/main/docs/data-model.md)
distinguishes a release record from a direct source pin. Inspect
`# buckmod.package` for the declared public requirements. Its `registry`
field holds exact releases from any origin. The root replays additional
releases from `# buckmod.records`, including overrides and development tools.
`mod graph` and `mod explain` read `# buckmod.graph` offline. Verify the
origin of records before trusting a lock.

The root uses `rules_cpp_toolchain` as `cxx_rules` and can add
`cpp_devtools` in `dev_deps`. Prelude supplies the named module rules. Check
`./buck2 bxl compdb -- --help` for compdb arguments. Use `root//` target labels
and follow the buck2-cpp skill for module builds and developer tools.

For a private catalog follow [the protocol](https://github.com/buckmod/buckmod/blob/main/docs/registry.md).
Run `python3 -m registry.publish DATA --sources .. --output dist` from
Buckmod. Use the public `--base-url` for shared hosting. Serve `dist` at
that same URL. Keep `history.json` with the publisher and back it up. Use one
writer and upload immutable package archives and snapshots before updating
`latest.json`. Verify discovery with `./buckmod sync --registry URL` in a consumer
workspace. A loopback URL only works on the serving machine.
The [official registry](https://github.com/buckmod/registry) admits GitHub
namespaces. Use `deps = {"wire": "acme/codec@1.0.0"}` and refer to
`wire//:codec`. Key overrides by `acme/codec`.

For resolver edits, rebuild Buck2 from the fork and run
`python3 tools/buckmod/verify_commands.py "$BUCK2"` there with `BUCK2`
set to the rebuilt binary's absolute path. This exercises the bundled
resolver and native command lifecycle. For Buckmod integration tests,
use its pinned launcher or set `BUCK2` to a candidate binary. With sibling
checkouts of the starter, toolchain and developer tools, run
`BUCKMOD_SOURCES=.. python3 -m unittest discover -s tests` in Buckmod.
Build the client with `cargo build --locked --manifest-path cli/Cargo.toml` before running
`BUCKMOD_TEST_GCC=1 python3 -m unittest discover -s registry/tests`
in Buckmod with the pinned test fixtures. Verify that a fresh consumer builds
with its own configuration and skips the library's development dependencies.

Follow the C++ [configuration model](https://github.com/buckmod/rules_cpp_toolchain/blob/main/README.md#configuration-model)
when reviewing the root's modifier aliases in `buck/config.bzl`.
Use `buck/rules.bzl` to share settings between the constraint declarations
and `clang_toolchain` or `gcc_toolchain`. The starter opts into
`project_settings` and `project_options` and registers matching module
tools and supporting tools in the root's `toolchains` cell. Runtime
suppliers belong to the project. Inspect the configured compiler with
`./buck2 bxl explain -- --target root//app:app`.

Check that a library's `PACKAGE` loads only its own files and Prelude.
A guard inside a function runs after imports. Verify `targets <alias>//...`
and build a consumer using its own Prelude toolchains for both Git and
Registry sources.

For publication, register the GitHub owner once
in `namespaces.json`. Use the [OIDC release workflow](https://github.com/buckmod/buckmod/blob/main/docs/registry.md#publish-from-github)
at `.github/workflows/publish.yml` with a reviewed action pin. Match
`module("codec", version = "1.0.0")` in `acme/codec` to the tag `v1.0.0`.
For [third-party build rules](https://github.com/buckmod/buckmod/blob/main/docs/registry.md#version-third-party-build-rules),
use `A.B.C.R` with packaging revision `R` starting at 1 for each upstream
version. Pair a date tag such as `2025-11-05` with `2025.11.5.1`.
Publish dependencies first and use fully qualified cross-owner selectors.
For a [package set](https://github.com/buckmod/buckmod/blob/main/docs/registry.md#publish-a-package-set),
check the reserved stem and numeric repository ID in `namespaces.json`.
Build the archives with the destination registry URL in dependency order.
Pass the generated release manifest to the action's `manifest` input. Use
`package` for manual withdrawal or restoration of an individual component.
A withdrawal hides a version from new snapshots and preserves prior locks.
