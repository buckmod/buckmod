# Registry Transport and Publishing Packages

A Buckmod Registry distributes immutable package archives and `ReleaseRecord` snapshots over HTTP/HTTPS. The [`buckmod` CLI](cli.md) verifies snapshots by SHA-256, caches them locally, and passes selected release records to Buck2's bundled resolver (see the [Resolver Data Model](data-model.md)).

You can publish packages using either of two workflows:

* **[Official Registry (`https://registry.buckmod.dev`)](#publish-from-github)** — Open-source packages publish directly from GitHub Actions using keyless **GitHub OIDC** authentication. The [Registry Worker](https://github.com/buckmod/registry) validates package locks, enforces ownership, and handles withdrawals or restorations.
* **[Private Static Catalog](#prepare-a-private-static-catalog)** — Any team can generate a static directory of immutable snapshots and tarballs with `python3 -m registry.publish` and host it on any HTTPS file server or object store (pointing consumers at it with `BUCKMOD_REGISTRY` or `--registry`).

---

## Publish from GitHub

### 1. Register Your Namespace and Prepare the Package

1. Register your GitHub user or organization once in the official Registry's [`namespaces.json`](https://github.com/buckmod/registry/blob/main/namespaces.json). By default, GitHub repository `acme/log` publishes package identity `acme/log`.
2. Ensure the repository root is a Buck2 cell with `MODULE.bzl` declaring its `name`, exact `version`, public `deps` (using full `owner/package@version` selectors, even for sibling repositories under `acme/`), and `platform` cells:

   ```python
   module(
       "log",
       version = "1.2.0",
       deps = {"fmt": "acme/fmt@1.0.0"},
       platform = ["prelude", "toolchains"],
   )
   ```

3. Publish any new dependencies first, then sync and verify your package's lockfile before committing and tagging:

   ```sh
   ./buckmod sync
   ./buck2 mod check
   ```

   `dev_deps` and `overrides` remain local to your repository and are excluded from the published public metadata. Keep top-level `load()` statements in shared `PACKAGE` and `BUCK` files free of `dev_deps` (see [Workspace Toolchains](toolchains.md#share-a-library-through-git)).

### 2. Add the GitHub Actions OIDC Workflow

Add `.github/workflows/publish.yml`, pinning `BUCKMOD_COMMIT` to a reviewed full commit SHA of `buckmod/buckmod`:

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

> **Public archive contents:** Every tracked regular file in the tagged Git commit enters the public `.tar.gz` package archive. Review tracked files and protect `v*` release tags before enabling publication.

### 3. Tag to Publish (or Dispatch to Withdraw / Restore)

* **Publish:** Push tag `v1.2.0` matching `version = "1.2.0"`. The Worker verifies the GitHub OIDC token, binds the package to your numeric GitHub owner and repository IDs on first publication, reads `# buckmod.package` from `.buckconfig.d/modules.lock` (never evaluating Starlark on the server), verifies all reachable dependencies against Registry history, and advances the snapshot. Retrying the exact same tag/commit is idempotent; any change to files or metadata requires a new version.
* **Withdraw or restore:** Trigger the workflow manually (`workflow_dispatch`) from `main` with `operation` (`withdraw` or `restore`), `version`, and `reason` (withdraw dependent packages first). Withdrawing removes a version from new snapshots (`latest.json`), while keeping old snapshots and archives online so existing locked workspaces continue building reproducibly.

---

## Publish a package set

A single repository with a delegated [component family prefix](https://github.com/buckmod/registry/blob/main/README.md#delegate-a-component-family) (for example, repository `acme/net` delegated `acme/net.*`) can publish multiple independently locked packages—such as `acme/net.core` and `acme/net.http`—atomically from one Git tag:

1. **Build archives in topological dependency order** inside a read-only CI job (install GNU `gzip` for reproducible archives). Resolve every package's lock against the **final public Registry origin** (`https://registry.buckmod.dev`), never a temporary loopback URL.
2. Stage each archive at `modules/<owner>/<package>/<sha256>.tar.gz` alongside a `release.json` manifest listing packages in dependency order:

   ```json
   {
     "origin": "https://registry.buckmod.dev",
     "version": "1.2.0",
     "packages": [
       {"package": "acme/net.core", "sha256": "<64-hex-sha256>"},
       {"package": "acme/net.http", "sha256": "<64-hex-sha256>"}
     ]
   }
   ```

3. Upload the staged directory as a workflow artifact, then run the publishing job with `id-token: write` pointing `manifest` at `release.json`:

   ```yaml
   - uses: buckmod/buckmod/publish@BUCKMOD_COMMIT
     with:
       manifest: release/release.json
   ```

The action verifies digests, uploads the staged tarballs, and calls `POST /v1/publish-set`. Readers observe a single new snapshot once every package in the set passes validation. To withdraw or restore one member of a set later, pass `package: acme/net.http` alongside `operation`, `version`, and `reason`.

---

## Version third-party build rules

When packaging Buck2 build rules for an upstream third-party library, use **four-part numeric versions (`A.B.C.R`)**:
* `A.B.C` identifies the upstream release (convert date or two-part tags to three numeric components).
* `R` is the Buckmod packaging revision, starting at `1` for each new upstream version and incrementing (`2`, `3`, …) whenever `BUCK` files, visibility, bindings, or patches change for that upstream release.

| Upstream Release Tag | First Buckmod Release | Revised Build Rules / Patches |
| --- | --- | --- |
| `12.2.1` | `12.2.1.1` (tag `v12.2.1.1`) | `12.2.1.2` (tag `v12.2.1.2`) |
| `2025-11-05` | `2025.11.5.1` | `2025.11.5.2` |
| `20250814.1` | `20250814.1.0.1` | `20250814.1.0.2` |

Keep the upstream source archive URL and SHA-256 pinned inside the port's `BUCK` file. Because [`buckmod update` and `buckmod unify`](cli.md#choose-a-registry-version) understand four-part pins natively, consumers automatically receive packaging fixes (`12.2.1.1` → `12.2.1.2`) without accidentally jumping across upstream releases until they pass `--upstream`. First-party libraries with native Buck2 builds can use standard three-part `X.Y.Z` versions.

---

## HTTP Registry Protocol and Index Format

A Registry is a plain HTTPS endpoint (or `http://127.0.0.1` / `localhost` for local tests) with no query strings, fragments, or embedded URL credentials. A static file server is sufficient:

| Relative Path | Format & Limits | Consumer |
| --- | --- | --- |
| `latest.json` | Mutable JSON pointer `{"schema": "buckmod.registry/v1", "sha256": "<64-hex>"}` | `buckmod` CLI during online refresh (skipped when `--snapshot <sha256>` is passed) |
| `snapshots/<sha256>.tar.gz` | Immutable gzip tarball (≤ 64 MiB compressed and uncompressed) containing a single regular file `index.json` | `buckmod` CLI (verified against `<sha256>` before reading `index.json`) |
| `modules/<owner>/<package>/<sha256>.tar.gz` | Immutable package source archive | Buck2 `archive` external cell fetcher on first build/inspect |

### `index.json` Projection

The CLI caches the verified snapshot and projects each version entry onto Buck2's [`ReleaseRecord` fields](data-model.md) (`url`, `sha256`, `strip_prefix`, `git`, `commit`, `deps`, and `platform`), stripping descriptive catalog metadata such as `homepage` before invoking `buck2 mod resolve --records`:

```json
{
  "acme/calc@1.0.0": {
    "url": "https://example.org/calc-1.0.0.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "strip_prefix": "calc-1.0.0",
    "deps": {"wire": "acme/codec@1.0.0"},
    "platform": ["prelude", "toolchains"]
  }
}
```

Official Registry packages always use `owner/package@version`; private static catalogs may also use flat `name@version` keys.

---

## Prepare a private static catalog

To host an internal Registry without running the Cloudflare Worker:

### 1. Author Catalog Metadata

Create a catalog directory with entries at `modules/<owner>/<package>/<version>/metadata.json` (or `modules/<name>/<version>/metadata.json` for flat names):
* **`source`:** Either a local Git repository name + full commit hash (optionally with a relative `path` subdirectory that acts as a Buck2 cell root), or an external tarball (`url`, `sha256`, optional `strip_prefix`).
* **`"manifest": true`:** For Git sources with a committed `.buckconfig.d/modules.lock`, set `"manifest": true` so the publisher extracts and validates `name`, `version`, `deps`, and `platform` directly from the lock. Otherwise, declare `deps` and `platform` alongside `source` (see [`tests/metadata.json`](../tests/metadata.json)).

### 2. Build and Test Locally

From a `buckmod` checkout, run `registry.publish` (`--sources` points to the parent directory containing any referenced local Git repositories; pass `--base-url https://registry.internal.example` when generating for a shared server):

```sh
python3 -m registry.publish ../catalog --sources .. --output dist
python3 -m http.server 8137 --bind 127.0.0.1 --directory dist
```

In a consumer workspace:

```sh
./buckmod sync --registry http://127.0.0.1:8137
./buck2 run //app:app
```

### 3. Deploy Safely

`dist/history.json` is the append-only ledger of every published version definition (including withdrawn versions omitted from new snapshots). **Back up `history.json` and retain it across runs**—if `dist/latest.json` exists without `history.json`, the publisher refuses to run to prevent accidental history rewrite.

1. Run `python3 -m registry.publish` against your persistent `dist` directory using a single writer.
2. Upload all new immutable files under `modules/` and `snapshots/` first, keeping all previously published archives and snapshots online for existing locked checkouts.
3. Verify the uploaded objects at their public URLs, then upload `latest.json` **last** (configure HTTP caching to revalidate `latest.json`). To roll back discovery, point `latest.json` at an earlier snapshot digest while preserving `history.json`.

---

## Test

Run the CLI and Registry test suites from the `buckmod` repository root:

```sh
cargo build --locked --manifest-path cli/Cargo.toml
python3 cli/tests/test_cli.py -v
python3 -m unittest discover -v -s registry/tests

# Optional: verify compiler switching (Clang <-> GCC) against an existing lock
BUCKMOD_TEST_GCC=1 python3 -m unittest discover -v -s registry/tests

# Optional: verify Linux clangup SDK profiles, cross codegen (x86_64 -> ARM64), and `import std`
BUCKMOD_TEST_SDK=1 python3 -m unittest discover -s registry/tests -p test_sdk.py -v
```

For cross-repository integration tests, place sibling checkouts of `buck2-cpp-starter`, `rules_cpp_toolchain`, and `cpp_devtools` in the parent directory (or set `BUCKMOD_SOURCES=/path/to/parent`). CI pins the tested starter commit in [`registry/tests/fixtures/starter.rev`](../registry/tests/fixtures/starter.rev) (overridable via `STARTER_TEST_REF` in GitHub Actions).
