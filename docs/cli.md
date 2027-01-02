# Buckmod CLI Reference

The `buckmod` CLI manages `MODULE.bzl` in a workspace root and imports package metadata from an HTTP Registry.

**Division of responsibilities:**
* **`./buckmod`** discovers versions in a Registry, edits literal declarations (`deps`, `dev_deps`, and `overrides`) in `MODULE.bzl`, computes Minimal Version Selection (MVS) overrides for conflicting Registry versions, and hands exact release records to Buck2.
* **`./buck2`** (from the [`buckmod/buck2` fork](buck2-fork.md)) evaluates `MODULE.bzl`, validates the full dependency graph, fetches external cells, and atomically writes `.buckconfig.d/modules.lock`.

Run `./buckmod` from the directory containing `MODULE.bzl`, or pass `-C <DIR>` to operate on another workspace.

---

## Install the CLI

Projects created from [`buck2-cpp-starter`](https://github.com/buckmod/buck2-cpp-starter) already include an executable `./buckmod` [DotSlash](https://dotslash-cli.com/docs/installation/) launcher in the workspace root (for both Registry and Git workspaces). DotSlash downloads, verifies, and caches the matching platform binary on first run.

### Add or Upgrade the DotSlash Launcher

To install `./buckmod` in an existing workspace—or upgrade it independently of `./buck2` and `modules.lock`—download the `buckmod` launcher from a [GitHub Release](https://github.com/buckmod/buckmod/releases) and commit it with its executable bit set:

```sh
tag=v0.2.0
curl -fsSL "https://github.com/buckmod/buckmod/releases/download/$tag/buckmod" -o buckmod
chmod +x buckmod
./buckmod --version
```

### Standalone Archives and Building from Source

Each release also publishes standalone tarballs alongside `SHA256SUMS` (Linux binaries are statically linked against musl):

| Platform | Release Archive |
| --- | --- |
| Linux x86_64 | `buckmod-x86_64-unknown-linux-musl.tar.gz` |
| Linux ARM64 | `buckmod-aarch64-unknown-linux-musl.tar.gz` |
| macOS ARM64 | `buckmod-aarch64-apple-darwin.tar.gz` |

To build the CLI from a `buckmod` checkout (requires stable Rust, a C compiler, and CMake):

```sh
cargo build --release --locked --manifest-path cli/Cargo.toml
# Binary output: cli/target/release/buckmod
```

---

## Global Options and Confirmation Modes

All subcommands accept these global flags:

| Flag | Environment / Default | Description |
| --- | --- | --- |
| `-C, --project <DIR>` | `.` | Workspace root containing `MODULE.bzl`. |
| `--registry <URL>` | `BUCKMOD_REGISTRY` (`https://registry.buckmod.dev`) | Base URL of the HTTP Registry (HTTPS, or `http://127.0.0.1` / `localhost` for local testing). |
| `--offline` | `false` | Reuse the locally cached Registry snapshot (`$BUCKMOD_CACHE`, defaulting to `$XDG_CACHE_HOME/buckmod` or `~/.cache/buckmod`). Buck2 may still fetch uncached external source cells during resolution. |
| `--dry-run` | `false` | Print the unified diff of `MODULE.bzl` to stdout and exit before running Buck2 (not applicable to `sync`). |
| `-y, --yes` | `false` | Apply `MODULE.bzl` edits without prompting, then run `buck2 mod resolve` and `buck2 mod check`. Cannot be combined with `--dry-run`. |

### Safe Editing Workflow

1. **Interactive review (default):** `add`, `remove`, `update`, and `unify` print a unified diff of `MODULE.bzl` and prompt for confirmation (`y` / `yes` to apply; Enter to cancel). Non-interactive scripts must pass either `--dry-run` or `--yes`.
2. **Atomic resolution and rollback:** Once confirmed, the CLI checks that `MODULE.bzl` has not changed concurrently, writes the updated manifest atomically, invokes the workspace's `./buck2` launcher (falling back to `$BUCK2` or `buck2` on `PATH`) to run `mod resolve` and `mod check`, and automatically restores the previous `MODULE.bzl` if Buck2 rejects the graph.
3. **Commit together:** Keep builds and other manifest edits idle while running `./buckmod`, then review and commit `MODULE.bzl` and `.buckconfig.d/modules.lock` in the same commit:

   ```sh
   ./buck2 mod graph
   git diff -- MODULE.bzl .buckconfig.d/modules.lock
   ```

---

## Commands Overview

| Subcommand | Purpose |
| --- | --- |
| [`add`](#add-dependencies-buckmod-add) | Add a Registry package (latest numeric or exact `@VERSION`), Git commit, HTTP archive, or local directory to `deps` or `dev_deps`. |
| [`remove`](#remove-dependencies-buckmod-remove) | Remove one or more direct dependencies by local alias or unique package identity. |
| [`outdated`](#inspect-available-updates-buckmod-outdated) | Compare direct dependencies against the Registry catalog (table or `--json`). |
| [`update`](#update-dependencies-buckmod-update) | Upgrade direct Registry dependencies (or update a single Git `--rev` / archive `--sha256`). |
| [`unify`](#unify-version-requests) | Resolve conflicting transitive Registry requests by adding Minimal Version Selection (MVS) entries to root `overrides`. |
| [`sync`](#import-records-after-manual-edits-buckmod-sync) | Import missing Registry release records into `modules.lock` without editing `MODULE.bzl`. |

---

## Command Guide

### Add Dependencies (`buckmod add`)

#### Registry Packages

By default, `buckmod add` adds an entry to `deps` using the package's last segment as the local alias (for example, `buckmod/re2` gets alias `re2`, addressable as `re2//...` in `BUCK` files). Use `--as <ALIAS>` to pick a custom local alias and `--dev` to place the dependency in `dev_deps`:

```sh
# Pin the highest numeric release of buckmod/re2 under alias "re2" in deps
./buckmod add buckmod/re2

# Pin an exact version under custom alias "regex"
./buckmod add buckmod/re2@2026.12.8.1 --as regex

# Preview adding a development-only dependency, then apply non-interactively
./buckmod add buckmod/cpp_devtools --dev --dry-run
./buckmod add buckmod/cpp_devtools --dev --yes
```

Always write complete `owner/package@version` selectors for namespaced Registry packages, even when two packages belong to the same owner.

#### Git, HTTP Archive, and Local Directory Sources

`buckmod add` can also write `git(...)`, `archive(...)`, and `local(...)` entries directly without querying the Registry. Each source tree must contain its own committed `.buckconfig.d/modules.lock`:

```sh
# Git repository (requires full 40-char SHA-1 or 64-char SHA-256 lowercase commit hash)
./buckmod add acme/log --git https://github.com/acme/log.git --rev "$COMMIT"

# HTTP tarball (.tar, .tar.gz, or .tar.zst with 64-char lowercase SHA-256)
./buckmod add acme/fmt --archive "$URL" --sha256 "$SHA256" --strip-prefix fmt-12.1.1

# Workspace-relative local directory
./buckmod add harness --path vendor/harness --dev

# Bind a local checkout to a qualified package identity under a custom alias
# Writes: "logging": local("vendor/log", package = "acme/log")
./buckmod add acme/log --path vendor/log --as logging
```

---

### Remove Dependencies (`buckmod remove`)

Pass one or more local aliases or unique package identities to remove them from `deps` or `dev_deps`:

```sh
./buckmod remove harness
./buckmod remove buckmod/re2
```

Removing a direct dependency only deletes the root's direct edge; if another direct dependency still requires that package transitively, it stays in `modules.lock` as a transitive cell.

---

### Inspect Available Updates (`buckmod outdated`)

Compare every direct entry in `deps` and `dev_deps` against the Registry:

```sh
./buckmod outdated
./buckmod outdated --json
```

Example terminal output:

```text
GROUP        ALIAS                    PACKAGE                        CURRENT          REVISION         UPSTREAM
deps         fmt                      buckmod/fmt                    12.1.1.1         12.1.1.2         13.0.0.1 (outdated)
dev_deps     cxx_rules                buckmod/rules_cpp_toolchain    0.2.1            -                - (current)
deps         calc                     calc                           git              -                - (pinned)
```

#### Status Values

| Status | Meaning |
| --- | --- |
| `current` | Already on the highest numeric release in the catalog. |
| `outdated` | A newer release is eligible for default `./buckmod update` (a newer packaging revision `A.B.C.R` on the same upstream version, or a newer 1–3 part release). |
| `upstream` | Already on the highest packaging revision for the current upstream version, while a newer upstream release is available via `./buckmod update <name> --upstream`. |
| `pinned` | Direct `git(...)`, `archive(...)`, or `local(...)` source, or a non-numeric / custom version pin that requires an explicit target version. |
| `unlisted` | The pinned Registry version is not listed in the current snapshot (for example, withdrawn); locked builds remain reproducible, and available versions are printed below the row. |
| `manual` | Uses a computed Starlark expression in `MODULE.bzl`; edit by hand and run `./buckmod sync`. |

#### JSON Output Fields (`--json`)

Each element in the JSON array includes `group` (`"deps"` or `"dev_deps"`), `alias`, `package`, `current`, `status`, `available` (all listed versions), plus three computed version fields (`null` when not applicable):

* **`revision`** — For four-part pins (`A.B.C.R`), the highest packaging revision matching `A.B.C.*` (including `current` if already highest). `null` for 1–3 part pins.
* **`upstream`** — For four-part pins, the highest release on a newer `A.B.C` upstream version. For 1–3 part numeric pins, the highest release newer than `current`.
* **`latest`** — Highest numeric release across the entire package regardless of update policy.

---

### Update Dependencies (`buckmod update`)

```sh
# Preview updates across all literal Registry pins in deps and dev_deps
./buckmod update --dry-run

# Update specific packages (pass multiple names together if they must move in lockstep)
./buckmod update logging harness

# Allow four-part pins to upgrade across upstream releases
./buckmod update fmt --upstream --dry-run

# Pin specific versions (including downgrades or non-numeric tags)
./buckmod update logging@1.3.0 harness@2.0.0

# Update a single Git commit or HTTP archive SHA-256
./buckmod update calc --rev "$NEW_COMMIT"
./buckmod update codec --sha256 "$NEW_SHA256"
```

### Choose a registry version

Buckmod compares numeric versions containing **1 to 4 decimal `u64` components** without leading zeros (padding missing trailing components with `0` for comparison while preserving the catalog's exact string).

Third-party ports in Buckmod use **four-part versions (`A.B.C.R`)** to separate the upstream library version (`A.B.C`) from the Buck2 packaging revision (`R`; see [Versioning third-party build rules](registry.md#version-third-party-build-rules)). For example, `12.1.1.2` is the second packaging revision of upstream `fmt` `12.1.1`, and date tags such as `2026-12-08` map to `2026.12.8.1`.

Default `update` protects workspaces from accidental upstream breaking changes on four-part pins:

* **Four-part pins (`A.B.C.R`):** `./buckmod update` keeps `A.B.C` fixed and advances **only** the packaging revision `R`. Pass `--upstream` (or an explicit `@VERSION`) to upgrade to a newer upstream release.
* **One- to three-part pins (`X`, `X.Y`, `X.Y.Z`):** Packages that own their own Buck2 build files advance to the highest numeric release by default, which can cross major versions—always review `--dry-run` first.

Suppose the catalog lists `acme/fmt` at `12.1.1.1`, `12.1.1.2`, and `13.0.0.1`, and your project currently pins `12.1.1.1`:

| Command | Resulting Pin | Reason |
| --- | --- | --- |
| `./buckmod add acme/fmt` *(new dependency)* | `13.0.0.1` | Unversioned `add` selects the highest numeric release |
| `./buckmod update fmt` | `12.1.1.2` | Advances packaging revision `R` on `12.1.1` |
| `./buckmod update fmt --upstream` | `13.0.0.1` | `--upstream` permits moving to upstream `13.0.0` |
| `./buckmod update fmt@12.1.1.2` | `12.1.1.2` | Explicit `@VERSION` always selects the exact version |

---

### Unify version requests

Buckmod allows **only one source tree per package identity** in a workspace. When two dependencies request different versions of the same transitive package, resolution fails unless the root selects a single version in `overrides`.

`./buckmod unify` automates this using **Minimal Version Selection (MVS)**: for each conflicting package, it selects the **highest version actually requested** anywhere in the active dependency graph—never jumping to an unrequested newer version in the catalog.

#### Example

Suppose `acme/client@1` requires `acme/fmt@12.2.1.2`, `acme/server@1` requires `acme/fmt@12.2.1.10`, and the Registry catalog already lists `12.2.1.11`. Running `./buckmod unify` selects `12.2.1.10` (the minimum version satisfying both requests):

```sh
./buckmod unify --dry-run
./buckmod unify
```

Resulting `MODULE.bzl`:

```python
module(
    "app",
    deps = {
        "client": "acme/client@1",
        "server": "acme/server@1",
    },
    overrides = {
        "acme/fmt": "12.2.1.10",
    },
)
```

#### Unification Policy and Automatic Integration

Registry `add` and `update` run the exact same MVS pass automatically and include any required `overrides` changes in the same proposed diff and rollback transaction:

| Command | Direct `deps` / `dev_deps` | Transitive Conflicts Eligible for Root `overrides` |
| --- | --- | --- |
| `./buckmod unify` | Unchanged | Four-part pins (`A.B.C.R`) sharing the same `A.B.C` upstream version |
| `./buckmod unify --upstream` | Unchanged | Any numeric versions (1–4 parts), including across different upstream releases |
| `./buckmod add <pkg>` | Adds requested pin | Same as `unify` (or `unify --upstream` when `--upstream` is passed) |
| `./buckmod update [names...]` | Updates selected pins | Same as `unify` (or `unify --upstream` when `--upstream` is passed) |

Important rules to keep in mind:

* **Existing overrides always win:** `unify` respects entries already present in `overrides`. If a later dependency upgrade makes an override redundant, delete the unused override entry from `MODULE.bzl` manually (Buck2 fails resolution on unused overrides so stale entries never linger silently).
* **Downstream isolation:** Adding a root `override` affects only this workspace's build; if your project is also consumed as a library, your public lock record still advertises your original `deps` versions.
* **Inspecting the result:** Run `./buck2 mod explain acme/fmt` to see every requester and confirm the active override, then run your test suite to verify ABI and source compatibility.
* **Scope limits:** Non-numeric version conflicts, ambiguous equal-valued spellings (such as `1` vs. `1.0`), computed Starlark expressions, or transitive edges hidden inside non-Registry Git/local source locks cannot be unified automatically by the CLI and require a manual `overrides` entry.

---

### Import Records After Manual Edits (`buckmod sync`)

Whenever you edit Registry version strings in `MODULE.bzl` by hand—or compute selectors from shared Starlark variables—run `./buckmod sync` to populate `.buckconfig.d/modules.lock`:

```sh
./buckmod sync
./buckmod sync --offline
./buckmod sync --snapshot 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
```

`sync` never modifies `MODULE.bzl`. It verifies the Registry snapshot (`latest.json`, or an audited immutable snapshot digest via `--snapshot`), converts catalog entries into `ReleaseRecord` objects, invokes `./buck2 mod resolve --records <tmpfile>` once, verifies the result with `./buck2 mod check`, and prints the snapshot SHA-256 digest. Only records reachable from your workspace or public graph are written into `modules.lock`.

---

## Editable `MODULE.bzl` Syntax

The CLI parses `MODULE.bzl` with `starlark_syntax` to locate the final `module(...)` call and perform span-preserving edits on literal `deps`, `dev_deps`, and `overrides` dictionaries while keeping comments and surrounding formatting intact.

* **Keep dictionary keys literal and unique** across `deps` and `dev_deps`.
* **Computed values** (such as `"cxx_rules": VERSIONS["cxx_rules"]`) are supported by Buck2 and `./buckmod sync`, and appear as `(manual)` in `./buckmod outdated`. Bulk `update` skips them, and `unify` asks you to edit `overrides` manually when declarations or override keys are computed expressions.

---

## Testing and Releasing the CLI

From the `buckmod` repository root:

```sh
cargo test --locked --manifest-path cli/Cargo.toml
cargo build --locked --manifest-path cli/Cargo.toml
python3 cli/tests/test_cli.py -v
```

Set `BUCKMOD_CLI=/abs/path/to/buckmod` if testing a binary built in a custom Cargo target directory.

To publish a new CLI release, bump `version` in `cli/Cargo.toml`, update `cli/Cargo.lock`, run the test suites above, and push a `vMAJOR.MINOR.PATCH` tag. The [`cli-release.yml`](../.github/workflows/cli-release.yml) workflow builds and tests native binaries on Linux x86_64, Linux ARM64, and macOS ARM64, then publishes the platform archives, shared DotSlash `buckmod` launcher, and `SHA256SUMS` to GitHub Releases.
