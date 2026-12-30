# Edit direct dependencies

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

By default, `add`, `remove` and `update` show a unified diff of
`MODULE.bzl` and ask for confirmation. Answer `y` or `yes` to proceed.
Press Enter to cancel. Scripts must choose an explicit mode.

| Mode | Result |
| --- | --- |
| Default in a terminal | Review the declaration diff, then accept or cancel |
| `--dry-run` | Write the diff to stdout and stop before resolution |
| `-y` or `--yes` | Apply directly and verify the lock |

A preview can refresh the registry cache. It leaves project files alone.
Graph conflicts appear during resolution. To inspect the resulting graph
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

* `add owner/package` chooses the highest stable numeric release and writes
  an exact version. `update` with no names proposes newer stable releases
  for all literal registry pins in both groups. Selection can cross major
  versions. Review the diff for API changes.
* Automatic selection compares one to three numeric components and treats
  missing components as zero. Choose a version explicitly with `@VERSION`
  for a downgrade, a prerelease, a build suffix or a custom version.
* `outdated` reports direct declarations. The JSON rows include the group,
  alias, package, current value, latest stable version, available versions
  and status. A newer candidate can still conflict with the rest of the
  graph. A manual expression needs an edit at its definition.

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
and its literal `deps` and `dev_deps` dictionaries. It edits source spans
and parses the result again. Source constructors are predeclared in
[the manifest environment](resolution.md#root-declaration).

Keep keys literal and unique across both groups. Computed values such as
`versions["log"]` are reported as manual and skipped by bulk updates.
Computed dictionaries and unpacked arguments require a manual edit.
For shared bindings, overrides and launcher updates, follow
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
