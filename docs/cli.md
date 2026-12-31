# Edit dependencies and root overrides

Run `./buckmod` from the directory containing `MODULE.bzl`. To manage
another project with that launcher, pass `-C DIR`. The CLI edits the
root declaration. The selected project's `./buck2` supplies the resolver
that generates `.buckconfig.d/modules.lock`.

## Install the CLI

The [C++ starter](workspaces.md#create-a-workspace) includes `./buckmod`
for both Registry and Git projects. Run `./buckmod --version` to check
the CLI pinned by the project. DotSlash fetches it on first use.

Each [GitHub Release](https://github.com/buckmod/buckmod/releases) includes
a `buckmod` launcher for [DotSlash](https://dotslash-cli.com/docs/installation/).
To add it to another project, download the launcher next to `./buck2`
and commit it with its executable bit.

```sh
tag=v0.1.0
curl -fsSL "https://github.com/buckmod/buckmod/releases/download/$tag/buckmod" -o buckmod
chmod +x buckmod
./buckmod --version
./buckmod outdated --json
```

DotSlash verifies the platform archive against the launcher's SHA-256
digest and caches the executable. Replace the launcher to update the CLI.
The CLI pin can change independently of the Buck2 launcher and project lock.

For a standalone installation, download the matching archive and
`SHA256SUMS` from the same release. Check the archive's SHA-256 digest
and extract the `buckmod` executable. The Linux builds link musl statically.

| Platform | Archive |
| --- | --- |
| Linux x86_64 | `buckmod-x86_64-unknown-linux-musl.tar.gz` |
| Linux ARM64 | `buckmod-aarch64-unknown-linux-musl.tar.gz` |
| macOS ARM64 | `buckmod-aarch64-apple-darwin.tar.gz` |

To build from source, run `cargo build --release --locked --manifest-path cli/Cargo.toml`
from a Buckmod checkout with stable Rust, a C compiler and CMake. The
binary is `cli/target/release/buckmod`.
Check `./buckmod unify --help` for version unification. If the pinned
launcher lacks this command, use the binary built from this checkout.

## Inspect dependencies

The [C++ starter](workspaces.md#create-a-workspace) uses literal Registry
versions by default. Run `./buckmod outdated --json` to inspect them and
`./buckmod update --dry-run` to preview changes. Projects generated with
`--data dependency_source=git` show pinned commits. Git and archive pins
need an explicit replacement. Bulk `update` considers literal registry
versions only. For computed values such as `versions["rules_cpp_toolchain"]`,
edit the binding in `MODULE.bzl` and run `./buckmod sync`. For an existing checkout
with no dependency changes, use `./buck2 mod check` directly.

## Review or apply an edit

By default, `add`, `remove`, `update` and `unify` show a unified diff of
`MODULE.bzl` and ask for confirmation. Answer `y` or `yes` to proceed.
Press Enter to cancel. Scripts must choose an explicit mode.

| Mode | Result |
| --- | --- |
| Default in a terminal | Review the declaration diff, then accept or cancel |
| `--dry-run` | Write the diff to stdout and stop before resolution |
| `-y` or `--yes` | Apply directly and verify the lock |

A preview can refresh the registry cache. It leaves project files alone.
The CLI can detect conflicts in literal registry requests during preview.
Buck2 checks the full graph after confirmation. To inspect the resulting graph
and review both files after applying an edit, run these commands.

```sh
./buck2 mod graph
git diff -- MODULE.bzl .buckconfig.d/modules.lock
```

On acceptance, the CLI checks for concurrent changes, replaces the manifest,
runs `./buck2 mod resolve` and then runs `./buck2 mod check`. It uses the
project's `./buck2` launcher when present, then `BUCK2` or `buck2` on
`PATH`. Use a trusted checkout. These commands run project code.

Keep builds and other editors idle during this step. The CLI serializes its
own writes and restores its edits on a resolver or verification error.
It preserves concurrent edits it detects. Each file is replaced atomically.
If the process is killed between writes, inspect the manifest and run
`./buck2 mod check` before building. Commit the declaration and lock together.

## Registry packages

The following examples use an illustrative `acme` registry namespace.
The local dependency name defaults to the package's last segment. Use
`--as` to choose an alias and `--dev` to add the package to `dev_deps`.
The same package can appear in another project’s public `deps`.

```sh
./buckmod add acme/log@1.2.0 --as logging
./buckmod add acme/harness --dev --dry-run
./buckmod add acme/harness --dev --yes
./buckmod outdated
./buckmod outdated --json
./buckmod update logging harness --dry-run
./buckmod update logging@1.3.0 harness@2.0.0
./buckmod remove harness
```

A name in `remove` or `update` can be a local key or a unique package
identity. Removing a direct edge leaves other requests for the same package
intact. To change several packages that require a common version of a
transitive dependency, pass all their names to one `update`. Buckmod
resolves the proposed declarations together.

The default endpoint is `https://registry.buckmod.dev`. Set
`BUCKMOD_REGISTRY` or pass `--registry URL` for a private catalog. Use
HTTPS or loopback HTTP. Use complete selectors such as
`"log": "acme/log@1.2.0"` even when the project belongs to `acme`.

For a source that also appears as a namespaced transitive dependency,
use its full identity, for example `./buckmod add acme/log --path vendor/log`.
Use `--as logging` to write `"logging": local("vendor/log", package = "acme/log")`.
Both the alias and unique package identity work for update and removal.

Online lookups refresh `latest.json` once per command and reuse the verified
archive for its digest. The cache is scoped to the endpoint under
`$BUCKMOD_CACHE`, defaulting to `$XDG_CACHE_HOME/buckmod` or
`~/.cache/buckmod`. Use `--offline` to require a cached index.
Buck2 may still fetch external cells.

### Choose a registry version

`./buckmod add owner/package` writes the highest numeric release as an
exact pin. The CLI compares one to four decimal components numerically,
padding missing components with zeros for comparison only. Each component
must fit in a `u64` and have no leading zeros. The spelling in the catalog
is preserved. Use `@VERSION` to request a specific release, including a
downgrade, prerelease, build suffix or custom version. A shorter selector
such as `@12.1.1` always means that exact release.

Four-part pins separate an upstream release from a packaging revision.
For example, `12.1.1.3` packages upstream `12.1.1` for the third time.
A date tag such as `2025-11-05` can use `2025.11.5.1`. See the
[publishing convention](registry.md#version-third-party-build-rules).

Suppose a catalog lists `acme/fmt` at `12.1.1.1`, `12.1.1.2` and
`13.0.0.1`. The update examples each start at `12.1.1.1`.

| Command | Selected pin |
| --- | --- |
| `./buckmod add acme/fmt` | `13.0.0.1` |
| `./buckmod update fmt` | `12.1.1.2` |
| `./buckmod update fmt --upstream` | `13.0.0.1` |
| `./buckmod update fmt@12.1.1.2` | `12.1.1.2` |

With no names, `./buckmod update` considers all literal registry pins in
`deps` and `dev_deps`. For four-part pins it keeps the first three
components fixed, even when the catalog only lists newer upstream releases.
Pass `--upstream` to allow upstream upgrades for the selected packages.
One- to three-part pins already follow the highest numeric release, which
can cross major versions. Preview the combined diff with `--dry-run`.

Check `./buckmod update --help` for `--upstream` before relying on this
policy. Upgrade the [CLI launcher](#install-the-cli) if the flag is missing.

### Unify version requests

Two libraries can require different packaging revisions of one upstream
release. Run `./buckmod unify --dry-run` to preview the smallest version
that meets both requests. The CLI implements minimal version selection
(MVS) by choosing the highest **requested** version of each conflicting
package. For example, if `acme/client@1` requires `acme/fmt@12.2.1.2` and
`acme/server@1` requires `acme/fmt@12.2.1.10`, revision 10 wins even when
the catalog already offers revision 11.

```python
module(
    "app",
    deps = {"client": "acme/client@1", "server": "acme/server@1"},
    overrides = {"acme/fmt": "12.2.1.10"},
)
```

| Command | Direct pins | Conflicts eligible for a root override |
| --- | --- | --- |
| `./buckmod unify` | Keep all declarations | Four-part versions sharing the first three components |
| `./buckmod unify --upstream` | Keep all declarations | Numeric versions, including different upstream releases |
| `./buckmod add acme/server@1` | Add the requested pin | Same policy as `unify` |
| `./buckmod update client` | Update the selected direct pin | Same policy as `unify` |

Pass `--upstream` to Registry `add` or `update` to allow the wider policy
across the resulting graph. For `update`, the flag also permits upstream
upgrades of the named direct pins. A direct pin stays exact even if a root
override changes the effective version. Non-numeric conflicts and distinct
spellings that compare equal, such as `1` and `1.0`, require a manual choice.
Check source and ABI compatibility in the consuming project.

The CLI starts at the proposed root's `deps` and `dev_deps`, follows public
`deps` in one verified registry index and groups requests by package
identity across aliases. It follows selected versions again until the
choices stabilize. Requests unique to discarded branches drop out. A
conflict that remains outside the policy stops the edit before any write.
Direct edits and overrides share one diff, confirmation and rollback.

Existing overrides always win. An exact override supplies the selected
release's dependencies. A `checkout` keeps the original requests. Direct
sources and computed override values stay under Buck2's control. The CLI
cannot inspect dependencies available only in source locks or withdrawn
records missing from the index. Buck2 verifies these inputs on acceptance.
With computed direct pins or override keys, `unify` requires a manual edit
and Registry `add` and `update` skip automatic unification.

Review the result with `./buck2 mod explain acme/fmt`. The new override
is ordinary root policy. The public lock still records the original
requirements for downstream consumers. When a later change makes an
override unnecessary, remove it by hand. Buck2 rejects unused overrides.
`sync` imports exact records and leaves these decisions untouched.

### Read the update report

`./buckmod outdated` compares each direct pin with the selected catalog.
For the example above, `REVISION` shows `12.1.1.2` and `UPSTREAM` shows
`13.0.0.1`. After upgrading to `12.1.1.2`, the status changes from
`outdated` to `upstream`. A default update can act on the former. The
latter requires `--upstream` or an exact selector.

`./buckmod outdated --json` includes the group, alias, package, current
pin, status and available releases. The three version fields use `null`
when no matching release exists.

| Field | Meaning |
| --- | --- |
| `revision` | Highest four-part release on the pinned upstream version, including the current revision if it is the highest. Only set for four-part pins. |
| `upstream` | Highest release on a newer upstream version. For ordinary numeric pins, the highest newer release. |
| `latest` | Highest numeric release across the entire package, independent of update policy. |

A proposed release can still conflict with another dependency. Buck2
checks exact versions across the graph when you accept the edits.

### Import after manual edits

Run `./buckmod sync` to import metadata for exact declarations, including
computed Starlark values. It verifies the catalog and extracts the source
pin, public dependencies and platform imports for each release. It sends
that map to `./buck2 mod resolve --records` once and runs `./buck2 mod check`.
Only the required records enter the lock. The manifest stays unchanged.
Use `./buckmod sync --snapshot SHA256` for a reviewed archive or
`./buckmod sync --offline` to reuse the locally cached index.

## Git, archives and local directories

The source lock declares the package name, such as `log` for either
`log` or `acme/log`. Pin Git to a
full lowercase commit ID and archives to a lowercase SHA-256 digest.
Use a normalized directory below the workspace root for a local checkout.

```sh
./buckmod add log --git https://github.com/acme/log.git --rev "$COMMIT"
./buckmod update log --rev "$NEW_COMMIT"
./buckmod add fmt --archive "$URL" --sha256 "$SHA256" --strip-prefix fmt-1
./buckmod update fmt --sha256 "$NEW_SHA256"
./buckmod add harness --path vendor/harness --dev
```

Git and archive updates change only the specified pin. Edit a URL or a
local directory directly in the manifest. Source edits and removals skip
registry discovery. Each source must supply its own Buckmod lock.

## Editable Starlark

The editor uses `starlark_syntax` to locate the final `module(...)` call
and its literal `deps`, `dev_deps` and `overrides` dictionaries. It edits source spans
and parses the result again. Source constructors are predeclared in
[the manifest environment](resolution.md#root-declaration).

Keep keys literal and unique across both groups. Computed values such as
`versions["log"]` are reported as manual and skipped by bulk updates.
Computed dictionaries and unpacked arguments require a manual edit.
For shared bindings, existing overrides and launcher updates, follow
[workspace updates](workspaces.md#update-a-project).

## Test the client

From the repository root, run the Rust tests and the integration suite.
The latter uses the repository's Buck2 launcher, temporary workspaces,
a local Git repository and a loopback registry.

```sh
cargo test --locked --manifest-path cli/Cargo.toml
cargo build --locked --manifest-path cli/Cargo.toml
python3 cli/tests/test_cli.py -v
```

Set `BUCKMOD_CLI` to the absolute path of the binary if using a custom
Cargo target directory.

## Publish a CLI release

Set the package version in `cli/Cargo.toml`, refresh `cli/Cargo.lock`
and run the client tests. Push a stable `vMAJOR.MINOR.PATCH` tag on
the tested commit. The [release workflow](../.github/workflows/cli-release.yml)
checks each native binary against the tag and runs the Rust tests on
each platform. Once all three builds pass, it publishes the archives,
their shared DotSlash launcher and `SHA256SUMS` in one GitHub Release.
