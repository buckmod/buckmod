# Static registry protocol

A project chooses its resolver and registry independently. The resolver
is executable Starlark selected by the project. A registry serves
package metadata over HTTP. A private registry can publish its own
catalog and refer to upstream archives. The
[official registry](https://github.com/buckmod/registry) is one deployment.

## Discovery and identity

Use an HTTPS base URL, including any path prefix. Local tests can use
HTTP on `127.0.0.1` or `localhost`. Supply a plain URL with no credentials,
query string or fragment. A static file server is sufficient.

| Object relative to the base | Contents | Reader |
|---|---|---|
| `latest.json` | Current snapshot pointer | Explicit bootstrap or refresh |
| `snapshots/<sha256>.tar.gz` | Immutable archive with one file, `index.json` | Bootstrap client and Buck2 |
| `modules/<name>/<sha256>.tar.gz` | Optional package archive | Buck2 on first use |
| `history.json` | Reserved version records | Publisher only |

The pointer has exactly two fields. The digest covers the compressed
snapshot bytes. Use 64 lowercase hexadecimal digits.

```json
{
  "schema": "buckmod.registry/v1",
  "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}
```

The [client](../registry/protocol.py) derives the snapshot URL from the
base and digest. It rejects duplicate keys, unknown schemas and extra
fields. An explicit `--snapshot` bypasses `latest.json`. The client checks
the archive digest before updating the project. Review the endpoint and
snapshot before accepting new packages. Package archives can contain
executable build rules.

The starter pins the resolver in `.buckconfig.d/buckmod`. The bootstrap client
stores the base URL in `[buckmod] registry` and the immutable archive URL and
digest in `[external_cell_registry]`, both in `.buckconfig.d/registry`.
Only the bootstrap client uses the base URL for discovery. Buck2 loads
the pinned index as `@registry//:index.json` during version resolution.
A normal build uses the committed cell table. See
[workspace updates](workspaces.md#update-a-project).

## Index format

Each key is an exact `name@version`. An ordinary package supplies an
archive URL and SHA-256, an optional `strip_prefix` and its public
dependency metadata. The following example points to an upstream archive.

```json
{
  "calc@1": {
    "url": "https://example.org/calc-1.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "strip_prefix": "calc-1",
    "platform": ["prelude", "toolchains"]
  }
}
```

See [resolution](resolution.md) for dependency, alias and visibility rules.
Toolchain inputs use [artifact release records](toolchains.md) keyed by the
same exact identity. Their binaries can remain on the original server.

## Prepare a catalog

Choose a data directory. Add a record at `modules/<name>/<version>/metadata.json`. Use a new
version when changing a published package. The `source` object accepts
either a local Git repository name and full commit, or
an existing archive with `url`, `sha256` and optional `strip_prefix`.
For a Git source, omit `path` or set it to `"."` to publish the repository
root. Use a relative subdirectory such as `"rules"` to publish only that
tree. The selected directory must be a Buck2 cell root. Published metadata
supplies direct dependencies, platform bindings and any root-only role.


Set `"manifest": true` alongside a pinned Git source to derive the public
contract from its `MODULE.bzl`. The publisher validates the module name
and exact version and projects public edges. For packages that only
provide build files, declare the public metadata beside `source`.

## Publish locally

From a Buckmod checkout, run the publisher with a catalog directory and
an output directory. A registry of upstream archive references needs no
Git checkouts for package sources. For Git records, `--sources` points to
the parent of the repositories. Only committed content enters the archives.

```sh
python3 -m registry.publish ../buckmod-registry --sources .. --output dist
python3 -m http.server 8137 --bind 127.0.0.1 --directory dist
```

In another terminal, create a disposable project from the same checkout.
Replace its example manifest with the registry example before attaching
the loopback catalog.

```sh
uvx copier copy --trust --defaults --vcs-ref v0.1.0 gh:buckmod/buck2-cpp-starter ../demo
cp examples/registry/MODULE.bzl examples/registry/versions.json ../demo/
python3 -m tools.bootstrap ../demo --registry http://127.0.0.1:8137
(cd ../demo && ./buck2 run //app:app)
```

Use `--base-url` for a shared endpoint. Its value determines the URLs for
Git archives in the index. The [publisher](../registry/publish.py) uses the
local Buckmod validator to check native manifests, aliases, dependency
roles and cycles. It emits package archives, the snapshot and the version
history, then replaces `latest.json`. Configure the server to revalidate
the pointer and retain immutable objects for locked projects.

## Release identity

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

Run these commands in Buckmod with the official data checkout at
`../buckmod-registry` or set `BUCKMOD_DATA` to its path.

```sh
python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_GCC=1 python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_R2=1 python3 -m unittest discover -v -s registry/tests
BUCKMOD_TEST_SDK=1 python3 -m unittest discover -s registry/tests -p test_sdk.py -v
```

Check out `buck2-cpp-starter` at v0.1.0 alongside the three rule repositories.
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
