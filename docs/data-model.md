# Resolver Data Model

Buckmod selects **at most one source tree per package identity** across a workspace. To resolve the dependency graph deterministically—without executing arbitrary package Starlark—every dependency provides its public metadata through one of two uniform records:

* An **exact release** (`"owner/package@version"`) supplies a JSON **`ReleaseRecord`** (imported from a Registry or `--records` file and cached inside `modules.lock`).
* A **direct source dependency** (`git(...)`, `archive(...)`, or `local(...)`) supplies a **`SourceRecord`** read from that source tree's own committed `.buckconfig.d/modules.lock`.

Once loaded, the resolver applies identical selection, override, and visibility rules to both record types.

---

## Core Concepts: From a Requirement to a Mounted Cell

Consider a library `calc` that depends publicly on `acme/codec@1`, while overriding it to version `2` for local development and testing:

```python
module(
    "calc",
    deps = {"wire": "acme/codec@1"},
    overrides = {"acme/codec": "2"},
)
```

| Term | Value in Example | Role |
| --- | --- | --- |
| **Requirement** | `"wire": "acme/codec@1"` | Binds the declaring package's local alias `wire` (`wire//:codec` in `BUCK` files) to a package request. |
| **Package identity** | `acme/codec` | Canonical package key used to unify requests across all aliases and key `overrides`. Distinct from an unqualified flat name `codec` or another owner's `other/codec`. |
| **Canonical cell** | `acme.codec` | The single Buck2 cell name in `[cells]` where `acme/codec` is mounted (`owner/package` → `owner.package`). Used on the CLI and in `[label_bindings]` keys (`acme.codec//:compression`). |
| **Module key** | `acme/codec@1` (declared)<br>`acme/codec@2` (workspace) | Identifies one exact release (`<package-identity>@<version>`). |
| **Source pin (`SourcePin`)** | Archive (`url`, `sha256`, `strip_prefix`), Git (`git`, `commit`), or Local (`path`) | Exact coordinates Buck2 uses to materialize the cell's directory tree. |

### `ReleaseRecord` Schema

A `ReleaseRecord` maps an exact module key (`owner/package@version` or `name@version`) to its remote `SourcePin` (either HTTP archive or Git commit) plus its optional public `deps` and `platform` cells:

```json
{
  "acme/codec@1": {
    "url": "https://example.org/codec-1.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "strip_prefix": "codec-1",
    "deps": {"zlib": "buckmod/zlib@1.3.1.1"},
    "platform": ["prelude", "toolchains"]
  },
  "acme/codec@2": {
    "git": "https://example.org/codec.git",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "platform": ["prelude", "toolchains"]
  }
}
```

Because `deps` and `platform` travel inside the `ReleaseRecord`, Buckmod resolves the entire transitive release graph **before** Buck2 downloads any package archives. Buck2 strictly rejects unknown fields on reachable `ReleaseRecord` entries; descriptive catalog fields (such as `homepage`) stay in the Registry index.

### `SourceRecord` and Local Overrides

When a dependency pins a source directly via `git(...)`, `archive(...)`, or `local(...)`, Buck2 materializes that cell and reads the `# buckmod.package` header from its `.buckconfig.d/modules.lock` to construct a `SourceRecord` (`name`, `pin`, `public` declaration, plus transitive public records).

* **`local("path")`** (in `deps`, `dev_deps`, or `overrides`) replaces **both** the source files and the dependency metadata by reading `path/.buckconfig.d/modules.lock`.
* **`checkout("path")`** (in `overrides` only) replaces **only** the source files on disk while retaining the locked `ReleaseRecord`'s dependency edges.
* Transitive `local(...)` paths and `file:///` Git origins are rejected unless explicitly confirmed in the consuming root's `MODULE.bzl`.

---

## Release lookup

During [`buck2 mod resolve`](https://github.com/buckmod/buck2/blob/buckmod/buckmod/internal/closure.bzl), the resolver builds its exact release lookup table by merging three sources:

1. **Existing root lock:** Public and root records already stored in `.buckconfig.d/modules.lock`.
2. **Direct source locks:** Public release maps inherited from direct `git(...)`, `archive(...)`, and `local(...)` dependencies (each direct source must carry a self-contained public closure rather than relying on another diamond branch to supply missing metadata).
3. **Imported records (`--records FILE`):** Exact release records supplied by `./buckmod sync` (projected from a verified Registry snapshot) or passed manually via `./buck2 mod resolve --records records.json`.

Key lookup guarantees:
* **Equivalence:** Given the same `MODULE.bzl`, source locks, and `ReleaseRecord` entries, `./buckmod sync` and `./buck2 mod resolve --records` produce byte-identical lockfiles. The Registry URL, snapshot digest, and cache directory belong solely to the CLI.
* **Conflict detection:** If two sources provide contradictory `ReleaseRecord` definitions for a reachable module key, resolution fails immediately.
* **Minimal lock footprint:** Unreferenced records in an imported `--records` file are ignored and never bloat `modules.lock`.
* **Offline replay of withdrawn releases:** As long as `modules.lock` retains a `ReleaseRecord` (and its archive URL remains reachable or cached), workspaces can replay `mod check` and `mod resolve` even if that version is later withdrawn from active Registry discovery.

---

## What the lock stores

In the `calc` example above, `calc` builds locally against `acme/codec@2` (due to `overrides`) and any root `dev_deps`, yet downstream consumers of `calc` must still see `calc`'s declared public dependency `acme/codec@1` without inheriting `calc`'s local overrides or test tools.

To keep these concerns cleanly separated in a single committed file, `.buckconfig.d/modules.lock` stores **three structured JSON comment headers** followed by **standard Buck2 configuration sections**:

| Section in `.buckconfig.d/modules.lock` | Who Reads It | Purpose |
| --- | --- | --- |
| `# buckmod.package <json>` | Downstream source consumers & root replay | `buckmod.package/v1` public contract: module `name`, `public` declaration (`version`, `deps`, `platform`), transitive portable `sources`, and `registry` (the `ReleaseRecord` map for the un-overridden public closure, such as `acme/codec@1`). |
| `# buckmod.records <json>` | Root workspace replay only | Additional `ReleaseRecord` entries selected only by this root workspace—such as overridden versions (`acme/codec@2`) and `dev_deps`. Records already present in `# buckmod.package` are not duplicated here. |
| `# buckmod.graph <json>` | `buck2 mod graph` & `buck2 mod explain` | Complete resolved workspace graph (selected pins, canonical cells, visible aliases, requesters, and override status) enabling instant offline inspection in a cold checkout. |
| INI sections (`[buck2]`, `[cells]`, `[external_cells]`, `[external_cell_*]`, `[cell_mappings]`, `[buckmod_packages]`, `[buckmod_versions]`) | Buck2 daemon before build/query analysis | Configures `strict_cell_mappings = true`, mounts `.buckmod/<canonical-cell>` or local paths, sets Git/archive fetch coordinates, and enforces per-cell alias boundaries. Verified by `buck2 mod check`. |

> **Security note:** All sections of `.buckconfig.d/modules.lock`—including `# buckmod.records` and `# buckmod.graph`—are plain text committed to version control. Never embed credentials or secret tokens in repository or archive URLs.
