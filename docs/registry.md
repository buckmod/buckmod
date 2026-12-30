# Registry transport and publication

A registry distributes release records and package archives over HTTP.
The Rust client verifies a snapshot, caches it by digest and passes the
release map to Buck2. The [resolver data model](data-model.md) defines
the records and their use in the project lock. For the consumer workflow,
see [selecting a registry](workspaces.md#select-a-registry).

Choose a publishing workflow based on who controls the catalog.

* For the [official registry](https://github.com/buckmod/registry), package
  owners publish from GitHub Actions. The Worker controls publication,
  withdrawal, restoration and rollback.
* For a [private static catalog](#prepare-a-private-static-catalog), a single
  publisher generates a directory. Serve it directly or deploy it with your
  own hosting tools. Archive URLs can point to upstream releases.

## Publish from GitHub

Register the GitHub user or organization once through the
[namespace policy](https://github.com/buckmod/registry/blob/main/namespaces.json).
The official endpoint is `https://registry.buckmod.dev`. By default the owner and
repository name form a lowercase package identity. For `acme/log`, the
repository root must be a Buck2 cell with a manifest like this one.

```python
module(
    "log",
    version = "1.2.0",
    deps = {"fmt": "acme/fmt@1.0.0"},
    platform = ["prelude", "toolchains"],
)
```

Publish dependencies first. The [release client](../registry/release.py)
reads the public record from the tagged `.buckconfig.d/modules.lock`.
Import missing records with `./buckmod sync` or resolve from the locked records with
`./buck2 mod resolve`. Commit the lock before tagging and run
`./buck2 mod check` on that commit in CI. The Worker streams the archive, verifies
the package name, version and declared metadata, and checks each reachable
dependency against registry history before binding a name or advancing
the snapshot. The publisher never evaluates package Starlark.

Use a full selector for every published dependency, including packages
from the same owner. In `acme/log`, write `{"fmt": "acme/fmt@1.0.0"}`.
The key `fmt` is a local alias. The public lock must carry that exact
release and its transitive records. Development dependencies and overrides stay local.

Install the following workflow as `.github/workflows/publish.yml`.
Replace `BUCKMOD_COMMIT` with the reviewed full commit containing the
[publishing action](../publish/action.yml). The action checks out the
triggering commit. All regular files in its Git archive become public,
including workflow files and tracked configuration. Review the archive
and protect release tags before granting publication rights.

```yaml
name: Publish
on:
  push:
    tags: ['v*']
  workflow_dispatch:
    inputs:
      operation:
        type: choice
        options: [withdraw, restore]
        required: true
      version:
        required: true
        type: string
      reason:
        required: true
        type: string
permissions:
  contents: read
  id-token: write
jobs:
  publish:
    runs-on: ubuntu-24.04
    steps:
      - uses: buckmod/buckmod/publish@BUCKMOD_COMMIT
        with:
          operation: ${{ inputs.operation || 'publish' }}
          version: ${{ inputs.version }}
          reason: ${{ inputs.reason }}
```

Push `v1.2.0` to publish the example. The Worker verifies the
[GitHub OIDC identity](https://docs.github.com/en/actions/reference/security/oidc),
tag and workflow. It binds the package to the numeric owner and repository
IDs on first publication. An identical retry returns the current snapshot.
A change to the commit, archive or public metadata requires a new version.

Dispatch the workflow from `main` with `withdraw` or `restore`, an exact
version and a reason to change discovery. Withdraw dependents first.
Withdrawal removes a version from the current index. The registry keeps
earlier snapshots and package archives available to locked workspaces.
To stop using a release, change the project declaration and regenerate the lock.

## Publish a package set

A repository can generate several independently locked packages at the same
version. Register the repository's [family prefix](https://github.com/buckmod/registry/blob/main/README.md#delegate-a-component-family)
before pushing a release tag. Each package keeps its own identity, archive,
digest, lock and withdrawal history. For example, `acme/net` can publish
`acme/net.core` and `acme/net.http` together.

Generate the archives in dependency order. Use the final registry origin in
every dependency record when resolving each lock. A local registry URL in a
lock would disagree with the records the Worker verifies. Store each
compressed archive under `modules/<owner>/<package>/<sha256>.tar.gz` beside
a release manifest such as `release.json`.

```json
{
  "origin": "https://registry.buckmod.dev",
  "version": "1.2.0",
  "packages": [
    {"package": "acme/net.core", "sha256": "<core archive SHA-256>"},
    {"package": "acme/net.http", "sha256": "<http archive SHA-256>"}
  ]
}
```

Prepare the files in a read-only job and transfer them as a workflow artifact.
Give the publishing job `id-token: write` and call the pinned action with
the path to that manifest. The action uses the generated files directly.

```yaml
- uses: buckmod/buckmod/publish@BUCKMOD_COMMIT
  with:
    manifest: release/release.json
```

The client checks the tag, destination, names and local archive digests
before uploading. It reads back each staged object and sends the ordered
`packages` array to `POST /v1/publish-set`. The Worker derives metadata from
the archived locks and the version from the signed tag. List each package
once, with its dependencies already published or earlier in the set.
Readers see one new snapshot only after all members pass. A failed attempt
can leave public content-addressed objects outside the catalog. Re-running
the same tag reuses identical objects and published records.

For a manual withdrawal or restoration, supply the action's `package` input
with the qualified name, along with `operation`, `version` and `reason`.
The repository itself remains the default package when this input is empty.

## Version third-party build rules

When a package supplies Buck2 rules for an upstream library, use
`A.B.C.R`. The first three components identify the upstream release.
Start `R` at 1 and increment it when the rules or patches change for
that release. Reset it to 1 for a new upstream release. Keep the exact
upstream tag, URL and source digest in the package's `BUCK` file.

| Upstream tag | First packaging release | Revised build rules |
| --- | --- | --- |
| `12.2.1` | `12.2.1.1` | `12.2.1.2` |
| `2025-11-05` | `2025.11.5.1` | `2025.11.5.2` |
| `20250814.1` | `20250814.1.0.1` | `20250814.1.0.2` |

For example, tag `module("fmt", version = "12.2.1.2")` as `v12.2.1.2`.
Packages with their own release cycle can keep three-part versions.
The [CLI update policy](cli.md#choose-a-registry-version) treats every
four-part numeric pin as a packaging revision. The registry and resolver
use the full version as the exact release identity.

## Discovery and identity

Use an HTTPS base URL, including any path prefix. Local tests can use
HTTP on `127.0.0.1` or `localhost`. Supply a plain URL with no credentials,
query string or fragment. A static file server is sufficient.

| Object relative to the base | Contents | Reader |
|---|---|---|
| `latest.json` | Current snapshot pointer | Rust client during refresh |
| `snapshots/<sha256>.tar.gz` | Immutable archive with one file, `index.json` | Rust client |
| `modules/<owner>/<package>/<sha256>.tar.gz` | Optional package archive | Buck2 on first use |

The pointer has exactly two fields. The digest covers the compressed
snapshot bytes. Use 64 lowercase hexadecimal digits.

```json
{
  "schema": "buckmod.registry/v1",
  "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}
```

The [Rust client](../cli/src/registry.rs) derives the snapshot URL from
the base and digest. It rejects duplicate keys, unknown pointer schemas
and extra pointer fields. An explicit `--snapshot` bypasses `latest.json`.
Review the endpoint and snapshot before accepting new packages. Package
archives can contain executable build rules.

The client limits both the download and the decompressed archive to 64 MiB.
It verifies the compressed digest before reading the single regular
`index.json` member. It converts the entries into a map of
[release records](data-model.md#release-lookup) and supplies this map to
`buck2 mod resolve --records` once. The resolver selects the records to
keep. The CLI checks the resulting lock and removes the temporary file.
The project stores the
[exact records needed for replay](resolution.md#replaying-exact-records).
Another client can supply the same map directly from a local directory or
a per-package service. See [workspace updates](workspaces.md#update-a-project).

## Index format

The [CLI](../cli/src/registry.rs) projects each entry onto `url`, `sha256`,
`strip_prefix`, `git`, `commit`, `deps` and `platform`, preserving the
values and omitting absent fields. Descriptive fields such as `homepage`
stay in the catalog. The cached snapshot
retains the complete index. Use the projected map for direct `--records`
imports. Buck2 validates the build fields for the releases it uses.
A new field that affects the build requires support in both the client
and the [resolver](https://github.com/buckmod/buck2/blob/buckmod/BUCKMOD.md#release-records).

Official module keys use `owner/package@version`. Private static catalogs
can also use `name@version`. An ordinary package supplies an
archive URL and SHA-256, an optional `strip_prefix` and its public
dependency metadata. The `deps` keys are local aliases. For namespaced
packages their values must be fully qualified, even for another package
under the same owner. A package such as `acme/calc` reserves `calc` and
`acme.calc` for itself. Use another alias for dependencies with the same
name. Development dependencies belong to the root lock.
The [shared examples](../tests/metadata.json) exercise the same public
record contract in the resolver, publisher and Registry Worker.

```json
{
  "acme/calc@1": {
    "url": "https://example.org/calc-1.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "strip_prefix": "calc-1",
    "deps": {"wire": "acme/codec@1"},
    "platform": ["prelude", "toolchains"]
  }
}
```

See [resolution](resolution.md) for dependency, alias and visibility rules.
The [workspace](toolchains.md) selects its own compiler and runtime artifacts.

## Prepare a private static catalog

Choose a data directory. Add a record at `modules/<owner>/<package>/<version>/metadata.json`. A flat catalog uses `modules/<name>/<version>/metadata.json`. Use a new
version when changing a published package. The `source` object accepts
either a local Git repository name and full commit, or
an existing archive with `url`, `sha256` and optional `strip_prefix`.
For a Git source, omit `path` or set it to `"."` to publish the repository
root. Use a relative subdirectory such as `"rules"` to publish only that
tree. The selected directory must be a Buck2 cell root. Published metadata
supplies direct dependencies and platform bindings. Each consumer decides
whether to expose a dependency to downstream projects.

Set `"manifest": true` alongside a pinned Git source to derive the public
contract from its committed lock. The publisher validates the module name
and exact version and projects public edges. For packages that only
provide build files, declare the public metadata beside `source`.

## Publish locally

From a Buckmod checkout, run the publisher with a catalog directory and
an output directory. A registry of upstream archive references needs no
Git checkouts for package sources. For Git records, `--sources` points to
the parent of the repositories. Only committed content enters the archives.

```sh
python3 -m registry.publish ../catalog --sources .. --output dist
python3 -m http.server 8137 --bind 127.0.0.1 --directory dist
```

Select versions from this catalog in the consumer's `MODULE.bzl`.
In a second terminal, start in the Buckmod checkout and switch to the
consumer workspace to import records with the [project CLI](cli.md#install-the-cli).

```sh
cd ../demo
./buckmod sync --registry http://127.0.0.1:8137
./buck2 run //app:app
```

Use `--base-url` for a shared endpoint. Its value determines the URLs for
Git archives in the index. The [publisher](../registry/publish.py) uses the
public lock record to check package identities, aliases, platform imports,
exact dependencies and cycles. It emits package archives, the snapshot and the version
history, then replaces `latest.json`. Configure the server to revalidate
the pointer and retain immutable objects for locked projects.

## Deploy a static catalog

Keep `history.json` in the publisher's output directory and back it up.
It records the first published definition of each version, including
versions removed from the current index. A snapshot only lists the
currently available versions. If the directory contains `latest.json` but
the history is missing, publication stops. Restore the ledger from backup
before retrying. Clients only need the public files listed above.

Use one writer per catalog. To change a digest, URL or dependency contract,
publish a new version. Republishing an identical record is safe.

1. Generate the catalog using the existing output directory.
2. Upload new package archives and snapshots. Keep existing immutable files
   available for consumers with older locks.
3. Verify the uploaded files at the public URL and replace `latest.json`
   last. To roll back discovery, point it at an earlier snapshot and keep
   the complete version history.

## Test

Run these commands in Buckmod. The static tests use pinned fixtures under
`registry/tests/fixtures`. Set `BUCKMOD_DATA` to select equivalent test records.

```sh
cargo build --locked --manifest-path cli/Cargo.toml
python3 cli/tests/test_cli.py -v
python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_GCC=1 python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_SDK=1 python3 -m unittest discover -s registry/tests -p test_sdk.py -v
```

Check out `buck2-cpp-starter`, `rules_cpp_toolchain` and `cpp_devtools` together.
Use `BUCKMOD_SOURCES` to override the parent of these Git checkouts.
Both the CLI and Worker workflows test the Starter commit recorded in
[`starter.rev`](../registry/tests/fixtures/starter.rev). When changing the
workspace API, update this revision and the corresponding package commits
in the fixture metadata together. Set `STARTER_TEST_REF` in GitHub Actions
to try a candidate template.
The Git tests build a standalone starter and import its public `math`
target from a second workspace. The CLI tests exercise invalid pointers
and archives through the Rust client. The static tests run the CLI against a
loopback server, record archive requests and repeat queries with the
server stopped.

The GCC option tests a compiler switch with the existing lock.
The SDK option runs a native x86-64 generator for an ARM64 target and
builds an `import std` consumer for all five prebuilt profiles.
It checks the ELF architecture with GNU `readelf`, verifies that Clang
finds the selected runtime's `libc++.modules.json` and checks the compilation
database for its `std.cppm`. The default tests resolve all profiles and
inspect the action graph locally.
