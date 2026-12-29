# Registry transport and publication

The Buck2 binary includes the resolver. The import client selects the registry. The resolver
is executable Starlark selected by the project. A registry serves
package metadata over HTTP. A private registry can publish its own
catalog and refer to upstream archives. The
[official registry](https://github.com/buckmod/registry) is one deployment.

## Publish from GitHub

Register the GitHub user or organization once through the
[namespace policy](https://github.com/buckmod/registry/blob/main/namespaces.json).
The official endpoint is `https://registry.buckmod.dev`. The owner and
repository name form a lowercase package identity. For `acme/log`, the
repository root must be a Buck2 cell with a manifest like this one.

```python
load("@buckmod//:defs.bzl", "module")

manifest = module(
    "log",
    version = "1.2.0",
    deps = {"fmt": "acme/fmt@1.0.0"},
    platform = ["prelude", "toolchains"],
)
```

Publish dependencies first. The [release client](../registry/release.py)
reads the public record from the tagged `.buckconfig.d/modules.lock`.
Run `./buck2 mod resolve`, check the result with `./buck2 mod check` in CI
and commit the lock before tagging. The Worker streams the archive, verifies
the package name, version and declared metadata, and checks each reachable
dependency against registry history before binding a name or advancing
the snapshot. The publisher never evaluates package Starlark.

Use a full selector for every published dependency, including packages
from the same owner. In `acme/log`, write `{"fmt": "acme/fmt@1.0.0"}`.
The key `fmt` is a local alias. The public lock must carry that exact
release and its transitive records. Development dependencies, overrides
and root registrations stay local.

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
The registry retains prior snapshots and their bytes. Existing locks retain the records they selected. A withdrawal affects discovery.
To stop using a release, change the project declaration and regenerate the lock.

## Discovery and identity

Use an HTTPS base URL, including any path prefix. Local tests can use
HTTP on `127.0.0.1` or `localhost`. Supply a plain URL with no credentials,
query string or fragment. A static file server is sufficient.

| Object relative to the base | Contents | Reader |
|---|---|---|
| `latest.json` | Current snapshot pointer | Explicit bootstrap or refresh |
| `snapshots/<sha256>.tar.gz` | Immutable archive with one file, `index.json` | Import client |
| `modules/<owner>/<package>/<sha256>.tar.gz` | Optional package archive | Buck2 on first use |
| `history.json` | Reserved version records | Static publisher only |

The pointer has exactly two fields. The digest covers the compressed
snapshot bytes. Use 64 lowercase hexadecimal digits.

```json
{
  "schema": "buckmod.registry/v1",
  "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}
```

The [client](../cli/src/registry.rs) derives the snapshot URL from the
base and digest. It rejects duplicate keys, unknown schemas and extra
fields. An explicit `--snapshot` bypasses `latest.json`. The client checks
the archive digest before updating the project. Review the endpoint and
snapshot before accepting new packages. Package archives can contain
executable build rules.

The snapshot is a transfer format between the server and the import client.
The client checks the compressed digest before reading the single regular
`index.json` member. It limits both the download and decompressed archive
to 64 MiB. It passes the verified index to `mod resolve --records`
once. The resolver selects the records to keep. The CLI checks the
resulting lock and removes the temporary file. The project stores the
[exact records needed for replay](resolution.md#replaying-exact-records).
Another client can supply the same map directly from a local directory or
a per-package service. See [workspace updates](workspaces.md#update-a-project).

## Index format

Official module keys use `owner/package@version`. Private static catalogs can also use `name@version`. An ordinary package supplies an
archive URL and SHA-256, an optional `strip_prefix` and its public
dependency metadata. The `deps` keys are local aliases. For namespaced
packages their values must be fully qualified, even for another package
under the same owner. Development dependencies belong to the root lock.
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
Toolchain inputs use [artifact release records](toolchains.md) keyed by the
component and release. Their binaries can remain on the original server.

## Prepare a private static catalog

Choose a data directory. Add a record at `modules/<owner>/<package>/<version>/metadata.json`. A flat catalog uses `modules/<name>/<version>/metadata.json`. Use a new
version when changing a published package. The `source` object accepts
either a local Git repository name and full commit, or
an existing archive with `url`, `sha256` and optional `strip_prefix`.
For a Git source, omit `path` or set it to `"."` to publish the repository
root. Use a relative subdirectory such as `"rules"` to publish only that
tree. The selected directory must be a Buck2 cell root. Published metadata
supplies direct dependencies, platform bindings and any root-only role.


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

For an existing workspace whose resolver supports namespaced dependencies,
select versions available in this catalog and import their records.

```sh
buckmod -C ../demo sync --registry http://127.0.0.1:8137
(cd ../demo && ./buck2 run //app:app)
```

Use `--base-url` for a shared endpoint. Its value determines the URLs for
Git archives in the index. The [publisher](../registry/publish.py) uses the
public lock record to check package identities, aliases, dependency
roles and cycles. It emits package archives, the snapshot and the version
history, then replaces `latest.json`. Configure the server to revalidate
the pointer and retain immutable objects for locked projects.

## Static release history

Keep `history.json` with the distribution tree. It records the first resolved
record for each `name@version`, including artifact metadata, aliases, roles
and dependencies. The publisher compares complete records before promoting
a candidate. A removed version remains reserved. Changing a digest, a
source URL or the dependency contract requires a new version. Republishing
an identical record is safe. Retain the immutable archives for locked
consumers even when a version leaves the current snapshot.

The [promotion helper](../registry/promote.py) takes a storage adapter
with `read(key)` and `write(key, content, immutable)`. Serialize writers.
The helper checks the deployed history, verifies immutable objects through
the public route, persists the merged history and moves discovery last.
To roll back, supply an earlier snapshot digest. The helper verifies
existing objects and preserves reserved versions.

## Test

Run these commands in Buckmod. The static tests use pinned fixtures under
`registry/tests/fixtures`. Set `BUCKMOD_DATA` to select equivalent test records.

```sh
cargo build --locked --manifest-path cli/Cargo.toml
python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_GCC=1 python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_R2=1 python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_SDK=1 python3 -m unittest discover -s registry/tests -p test_sdk.py -v
```

Check out `buck2-cpp-starter` alongside the three rule repositories.
Use `BUCKMOD_SOURCES` to override the parent of these Git checkouts.
The Git tests build a standalone starter and import its public `math`
target from a second workspace. The snapshot tests start a temporary
loopback server, record archive requests and repeat queries with the
server stopped. The GCC option tests a compiler
switch with the existing lock. The R2 option downloads the pinned Linux
x86-64 compiler and checks the compilation database for its path.
The SDK option runs a native x86-64 generator for an ARM64 target and
builds an `import std` consumer for all five prebuilt profiles.
It checks the ELF architecture with GNU `readelf`, verifies that Clang
finds the selected runtime's `libc++.modules.json` and checks the compilation
database for its `std.cppm`. The default tests resolve all profiles and
inspect the action graph locally.
