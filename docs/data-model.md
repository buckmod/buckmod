# Resolver data model

Buckmod selects one source tree per package identity. It needs the package's
public dependencies to make that selection. An exact release supplies them in
a release record. A direct source dependency supplies them in its own lock.
The resolver uses the same selection rules regardless of how records arrived.

## From a requirement to a source tree

Consider a library that declares a public dependency and tests it against a
newer release.

```python
module(
    "calc",
    deps = {"wire": "acme/codec@1"},
    overrides = {"acme/codec": "2"},
)
```

| Concept | Meaning in this example |
| --- | --- |
| Requirement | The declaring package binds its local alias `wire` to a request for `acme/codec@1`. Its BUCK files can refer to targets such as `wire//:codec`. |
| Package identity | `acme/codec` groups all requests for the same package, even under different aliases. A flat identity such as `codec` is distinct. |
| Canonical cell | Buckmod mounts `acme/codec` as `acme.codec` for every source and version. Workspace binding keys use canonical labels such as `acme.codec//:compression`. |
| Module key | `acme/codec@1` identifies one exact release. The override selects a different key, `acme/codec@2`, for this workspace. |
| Source pin (`SourcePin`) | The information Buck2 needs to locate a tree. An archive pin includes the URL, SHA-256 and optional `strip_prefix`. A Git pin includes the origin and commit. A local pin names a workspace directory. |

A **release record** (`ReleaseRecord`) associates a module key with a remote
source pin and the package's public `deps` and `platform` imports. The key
carries the version. The record stores the pin fields alongside the optional
public fields. For example, this map provides both releases used by `calc`.

```json
{
  "acme/codec@1": {
    "url": "https://example.org/codec-1.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "platform": ["prelude"]
  },
  "acme/codec@2": {
    "git": "https://example.org/codec.git",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "platform": ["prelude"]
  }
}
```

The producer's **public declaration** describes what a consumer needs.
It contains direct requirements (`deps`), infrastructure imports (`platform`)
and an optional `version`. A release record carries the dependency and
platform fields directly. Selecting a release by version lets Buckmod
resolve its edges before downloading the package.

When a requirement pins a source directly, Buckmod reads the producer's
`# buckmod.package` record. It pairs the requested identity and pin with
the producer's declaration to form a **source record** (`name`, `pin`,
`public`). The producer supplies the transitive records needed to follow
its public edges. Local paths and `file:///` Git origins require a binding
in the consuming root.

Use `local()` to take both files and metadata from a checkout. Use
`checkout()` in an override to replace only the files of a selected release.
See [source selection](resolution.md#source-dependencies) for pin matching
and local path rules.

## Release lookup

The [registry client](registry.md) verifies a snapshot and extracts the
fields in [Buck2's release record contract](https://github.com/buckmod/buck2/blob/buckmod/BUCKMOD.md#release-records)
from each catalog entry. A project can supply the same map directly via
`buck2 mod resolve --records FILE`.
The client owns the registry URL, snapshot digest and cache path. Given the
same declaration, source records and exact releases, either input produces
the same lock.

[Release lookup](https://github.com/buckmod/buck2/blob/buckmod/buckmod/internal/closure.bzl) combines the root lock, records
inherited from direct sources and the optional import. Each producer must
supply a complete public branch before Buckmod merges it with another
branch. Records for the same key must agree. Buckmod consults imported
entries only for reachable keys. An unrelated addition to the index leaves
the lock unchanged. Replaying a withdrawn release is possible while the
lock retains its record. Building it still requires the source tree.

## What the lock stores

[Resolution](resolution.md) applies root overrides and includes
`dev_deps` in the workspace graph. The public closure follows the original
`deps`. In the example, `calc` builds against version `2` but still requests
version `1` when another project consumes it. Copying the selected graph
into the public record would export the developer's override.

| Part of `.buckconfig.d/modules.lock` | Consumer and purpose |
| --- | --- |
| `# buckmod.package` | Downstream workspaces read `name`, `public`, transitive portable `sources` and the public release map. The `buckmod.package/v1` field `registry` holds that map, including `acme/codec@1` here. The root also reuses it during replay. |
| `# buckmod.records` | Root resolution reuses additional selected releases, such as `acme/codec@2` and development tools. A release shared with the public closure appears only in the public map. |
| `# buckmod.graph` | `mod graph` and `mod explain` inspect the locked selection offline, including requesters, overrides and visible cells. Use `mod check` to verify freshness. |
| Buck configuration sections | Buck2 loads the selected cells, source settings and per-cell mappings before analysis. `mod check` verifies the effective configuration and the generated file. |

A source consumer reads only the public projection. All three comments are
visible to anyone who can read the file. Keep credentials out of the lock.
See [replay and recovery](resolution.md#replaying-exact-records) for the
commands to regenerate it.
