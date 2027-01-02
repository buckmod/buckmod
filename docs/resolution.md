# Dependency Resolution and `MODULE.bzl`

Buckmod resolves a workspace's `MODULE.bzl` manifest into a deterministic Buck2 configuration fragment at `.buckconfig.d/modules.lock`. Every package identity receives **at most one source tree** in a workspace, while each package sees only the direct aliases it declared.

For the internal schema of release records and lockfile sections, see the [Resolver Data Model](data-model.md). For editing `MODULE.bzl` from the terminal, see the [Buckmod CLI Reference](cli.md).

---

## Package Identity, Local Aliases, and Canonical Cells

Consider a workspace that depends on two different formatting packages and overrides one locally:

```python
module(
    "app",
    deps = {
        "fmt": "acme/fmt@1.0.0",
        "legacy_fmt": "vendor/fmt@2.1.0",
    },
    overrides = {
        "acme/fmt": local("vendor/acme-fmt"),
    },
)
```

Three distinct names appear in this setup, each with a specific job:

| Name Kind | Example | Where It Is Used |
| --- | --- | --- |
| **Local alias** (dict key in `deps` / `dev_deps`) | `fmt`, `legacy_fmt` | Inside **this cell's** `BUCK`, `PACKAGE`, and `.bzl` files (`fmt//:fmt`, `load("@fmt//:defs.bzl", ...)`). Scoped privately to the declaring cell. |
| **Package identity** | `acme/fmt`, `vendor/fmt` | Across `MODULE.bzl` and the resolver to identify packages globally and key `overrides`. Different owners (`acme/fmt` vs. `vendor/fmt`) remain distinct packages. |
| **Canonical cell name** | `acme.fmt`, `vendor.fmt` | Mounted in `[cells]` inside `modules.lock` (`owner/package` → `owner.package`, preserving dots such as `buckmod/boost.asio` → `buckmod.boost.asio`; flat modules keep `name`). Accepted on the **Buck2 CLI** for queries and used in `[label_bindings]` keys. |

Key naming rules:
* **Always use full `owner/package@version` selectors** for namespaced packages, even across sibling repositories under the same owner (`"fmt": "1.0.0"` requests an unqualified flat module `fmt`, which will not match `acme/fmt@1.0.0`).
* **Self-alias:** A published package `acme/calc` keeps `calc` (when unclaimed) and `acme.calc` pointing to itself, so choose a different local alias if `acme/calc` depends on another owner's `other/calc`.
* **Cell collisions fail fast:** Resolution fails if two packages—or a package and a workspace cell in `.buckconfig`—claim the same canonical cell name.

---

## Root declaration

Buck2 must evaluate `MODULE.bzl` **before** any external dependency cells exist on disk. To guarantee hermeticity, the bundled resolver runs `MODULE.bzl` in an isolated Starlark evaluator:

* **Available:** Standard Starlark data types and expressions (`dict`, `list`, comprehensions, string formatting, variables) plus five predeclared constructors: `module`, `git`, `archive`, `local`, and `checkout`.
* **Disallowed:** `load()`, `def`, `lambda`, filesystem reads, `read_config()`, Prelude symbols, or inspecting the previous cell graph. Put build logic and `select()` expressions in `BUCK` / `.bzl` files instead.

Bind any shared constants first and finish `MODULE.bzl` with **one `module(...)` call**:

```python
TOOLCHAIN_VERSION = "0.2.1"

module(
    name = "app",
    version = "0.1.0",
    deps = {
        "regex": "buckmod/re2@2026.12.8.1",
        "wire": "acme/codec@3.1.0",
    },
    dev_deps = {
        "cxx_rules": "buckmod/rules_cpp_toolchain@" + TOOLCHAIN_VERSION,
        "cpp_devtools": "buckmod/cpp_devtools@0.2.0",
    },
    overrides = {
        "acme/codec": checkout("libs/codec"),
    },
    platform = ["prelude", "toolchains"],
)
```

### `module(...)` Parameters

| Parameter | Type | Default | Scope & Behavior |
| --- | --- | --- | --- |
| `name` | `str` *(positional or keyword)* | *(required)* | Module name (unqualified identifier: starts with `[A-Za-z0-9_]`, followed by `[A-Za-z0-9_.-]*`). |
| `version` | `str \| None` | `None` | Optional exact version string (`+` also allowed after first char). Required when publishing to a Registry or satisfying an exact version request via a direct source pin. |
| `deps` | `dict[str, str \| Source]` | `{}` | Public direct dependencies, keyed by local alias. Exported to downstream consumers in `# buckmod.package`. |
| `dev_deps` | `dict[str, str \| Source]` | `{}` | Root-only development dependencies (toolchains, linters, test frameworks). Ignored when another workspace consumes this module. |
| `overrides` | `dict[str, str \| Source]` | `{}` | Root-only graph-wide replacements, keyed by **package identity** (such as `"buckmod/re2"` or `"codec"`). Unused overrides fail resolution. |
| `platform` | `list[str]` | `["prelude", "toolchains"]` | Infrastructure cells supplied by the consuming root workspace that this module's `PACKAGE`, `BUCK`, and macro call sites load or reference. |
| `bootstrap` | `list[str]` | `["buckmod", "prelude", "toolchains"]` | Root-only list of infrastructure cells visible to the root cell itself. Omit from published release records. |

> **Keeping libraries consumable:** Because `dev_deps` exist only when a module is the workspace root, never reference `dev_deps` aliases in top-level `load()` statements inside files that downstream consumers evaluate (such as a shared root `PACKAGE` or public `BUCK` file). Place test-only rules or root configuration helpers in packages or files that consumers do not load, or guard rule calls inside functions whose top-level `load()` statements only touch `prelude` and local files.

---

## Source dependencies

Values in `deps`, `dev_deps`, and `overrides` can freely mix exact version strings (`"owner/pkg@version"` or `"pkg@version"`) with direct source constructors:

| Constructor | Parameters | When to Use |
| --- | --- | --- |
| `git(url, *, commit, package = None)` | `url`: HTTPS, SSH, or `file:///` URL (no embedded credentials)<br>`commit`: 40-char SHA-1 or 64-char SHA-256 lowercase hex | Pin a Git repository commit whose root contains `.buckconfig.d/modules.lock`. (64-char hashes automatically configure `object_format = sha256`.) |
| `archive(url, *, sha256, strip_prefix = None, package = None)` | `url`: HTTP/HTTPS URL (no query/fragment) to `.tar`, `.tar.gz`, or `.tar.zst`<br>`sha256`: 64-char lowercase hex<br>`strip_prefix`: normalized subdirectory inside archive | Pin a release tarball containing `.buckconfig.d/modules.lock` at its root (or inside `strip_prefix`). |
| `local(path, *, package = None)` | `path`: normalized workspace-relative path | Use a local directory **and read its `.buckconfig.d/modules.lock`** for public dependencies. Allowed in `deps`, `dev_deps`, and `overrides`. |
| `checkout(path)` | `path`: normalized workspace-relative path | Valid **only in `overrides`**. Replaces a Registry or locked release's **files** with a local working tree while **keeping the locked release's dependency edges** (no local lock read needed). |

### Binding Source Identity with `package = ...`

When you pull a namespaced package from Git, an archive, or a local directory instead of a Registry string, pass `package = "owner/name"` so the resolver knows it satisfies requests for `owner/name` rather than creating a separate cell:

```python
module(
    "app",
    deps = {
        "format": local("vendor/fmt", package = "buckmod/fmt"),
        "client": "acme/client@1.0.0", # Also depends on buckmod/fmt
    },
)
```

Without `package = "buckmod/fmt"`, `format` would mount as flat cell `format` while `acme/client` loaded `buckmod.fmt`—potentially loading the same Starlark providers twice under incompatible identities.

### Local Path Security Boundary

Transitive producer locks are **never** allowed to reach into directories on a consumer's machine. Any `local(...)` dependency or `file:///` Git URL encountered transitively fails resolution unless the consuming root explicitly confirms it with a matching direct pin or `overrides` entry.

### `local(...)` vs. `checkout(...)` in `overrides`

* Use **`overrides = {"acme/codec": checkout("vendor/codec")}`** when quick-editing or debugging a published Registry release locally without changing its dependencies.
* Use **`overrides = {"acme/codec": local("vendor/codec")}`** when modifying `vendor/codec/MODULE.bzl` as well—remember to run `./buck2 mod resolve` inside `vendor/codec` first so its `.buckconfig.d/modules.lock` reflects the updated public edges.

---

## How Resolution and Record Replay Work

1. **Graph traversal:** Starting from root `deps` and `dev_deps`, the resolver applies root `overrides` before looking up each package, then recursively follows public `deps`. Conflicting versions or distinct source pins for the same package identity report both requesters and abort; dependency cycles report the closed cycle path; unused `overrides` entries fail resolution.
2. **Scoped alias binding:** Each cell receives mappings strictly for itself, its direct `deps` aliases, and its declared `platform` cells. Remote cells mount logically at `.buckmod/<canonical-cell>`, while local trees point directly to their workspace-relative directories.
3. **Two projections in one lock:** If a library overrides a dependency `B@1` to `B@2` (or adds `dev_deps`) for local testing, Buckmod resolves the **workspace graph** with `B@2` and `dev_deps`, while computing the **public graph** (`# buckmod.package`) from the un-overridden `deps` (`B@1`). Downstream consumers never inherit a library author's local overrides or test tools.

### Importing and Replaying Exact Release Records

For Git, archive, and local source pins, Buck2 fetches the cell and reads its committed `.buckconfig.d/modules.lock` directly. For exact version strings (`"owner/package@version"`), Buckmod looks up a JSON `ReleaseRecord` combining:
1. Records already saved in the workspace's `.buckconfig.d/modules.lock`
2. Public records carried in direct source dependencies' locks
3. Optional newly imported records passed via `--records <file.json>` (or fetched by `./buckmod sync`)

```json
{
  "acme/codec@1.0.0": {
    "url": "https://example.org/codec-1.0.0.tar.gz",
    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "strip_prefix": "codec-1.0.0",
    "deps": {"zlib": "buckmod/zlib@1.3.1.1"},
    "platform": ["prelude", "toolchains"]
  }
}
```

```sh
# Import from the configured HTTP Registry via the Buckmod CLI:
./buckmod sync

# Or pass a project-relative release map directly to Buck2 without the CLI:
./buck2 mod resolve --records records.json
```

Once resolved, `modules.lock` retains every `ReleaseRecord` needed by the workspace and its public closure. Subsequent `./buck2 mod check` and `./buck2 mod resolve` runs replay those locked records without needing Registry access or a local Registry cache (even if a release is later withdrawn from the Registry index). Pruning the last reference to a package removes its record from `modules.lock`.

---

## Inspecting the Locked Graph and Package Interfaces

### Offline Lock Queries (`mod graph` and `mod explain`)

`mod graph` and `mod explain` read `# buckmod.graph` straight from `.buckconfig.d/modules.lock`. They work completely offline in a cold checkout—even before any external cells are downloaded or when `MODULE.bzl` currently contains an edit error:

```sh
./buck2 mod graph
./buck2 mod graph --json
./buck2 mod explain cxx_rules
./buck2 mod explain buckmod/rules_cpp_toolchain --json
```

`explain` accepts either a root alias (`cxx_rules`) or a package identity (`buckmod/rules_cpp_toolchain`) and shows the selected version, source pin, canonical cell, visible cell aliases, all requesting packages, and whether a root override is active.

### Inspect a package interface

When you add a dependency and want to know **which public targets you can depend on** in `BUCK` files—or **which internal dependencies the package lets you swap out**—run `buck2 mod inspect`:

```sh
./buck2 mod inspect regex
./buck2 mod inspect buckmod/re2 --targets
./buck2 mod inspect acme/codec --bindings
./buck2 mod inspect acme/codec --json
```

Unlike `graph` and `explain`, `inspect` loads the package's `BUCK` files and Starlark imports (fetching external cells if not yet cached), without running build actions or modifying `modules.lock`:

* **Public targets (`--targets`):** Lists ordinary build rules with unrestricted `PUBLIC` visibility (accounting for package-level visibility defaults).
  * For a direct dependency such as `deps = {"regex": "buckmod/re2@2026.12.8.1"}`, it prints labels using your direct alias (`regex//:re2`), ready to paste into `BUCK` files. (If multiple root aliases point to the same package, pass the alias you want; passing the package identity picks the first alias lexically.)
  * For a **transitive** dependency, it prints canonical labels (`buckmod.abseil//strings:strings`) suitable for CLI queries. Declare the package in root `deps` first if you want to depend on it directly in root `BUCK` files.
* **Workspace binding points (`--bindings`):** Lists every [`bindable_alias`](buck2-fork.md#workspace-dependency-injection-bindable_alias-and-label_bindings) declared in the package, including private ones:
  * Shows the canonical binding key (for example, `acme.codec//:compression`), the package's declared `default`, the workspace's `actual` target, and whether it is `overridden`.
  * Copy the canonical key into `[label_bindings]` in the root `.buckconfig`, or test a replacement on the CLI with `--bind`:

    ```sh
    ./buck2 mod inspect acme/codec --bindings --bind acme.codec//:compression=//system:zlib
    ./buck2 cquery 'deps(acme.codec//:compression, 1)' --bind acme.codec//:compression=//system:zlib
    ```

  * `inspect` preserves `select()` expressions in `actual`. Use `buck2 cquery` to evaluate them under a specific platform or `-m` modifier. If a direct query of a dependency fails with `<unspecified>`, check the [workspace target platform](buck2-fork.md#workspace-target-platform) in the root `.buckconfig`.

---

## Lock verification

Always run `./buck2 mod check` in CI **before** building (and before running any tool that could regenerate the lock), passing the exact same `-c` or `--config-file` overrides used by the build:

```sh
./buck2 mod check
```

`mod check` re-evaluates `MODULE.bzl`, locked/source records, and merged Buck configuration, verifying three layers simultaneously:

| Checked Layer | What It Catches |
| --- | --- |
| **1. Generated lockfile bytes** | Any byte-for-byte drift between `.buckconfig.d/modules.lock` and fresh resolver output (including extra keys, manual edits, whitespace, trailing newline, or settings masked by higher config layers). Reports the exact first differing line number. |
| **2. Effective merged Buckconfig** | Overrides in `.buckconfig`, `.buckconfig.local`, `--config-file`, or `-c` that alter locked cell versions, `[cell_mappings]`, `strict_cell_mappings`, archive prefixes, Git object formats, or external cell origins. Reports the conflicting `[section]` and `key`. |
| **3. Buck2 cell table** | Missing or conflicting canonical cell paths and stale `.buckmod/<name>` mounts left behind when a dependency was removed. |

> **Replacing the lock cleanly:** Always let `./buck2 mod resolve` (or `./buckmod`) replace `.buckconfig.d/modules.lock` in place. Passing a new lock via `--config-file` without replacing the old file merges INI sections by key and leaves removed cells registered. Keep personal machine tweaks (such as `[cxx] compiler = gcc` or `llvm_prefix`) in `.buckconfig.local`, never in `modules.lock`.

### Atomic Lock Updates (`buck2 mod resolve`)

When updating the lock, `./buck2 mod resolve` acquires an exclusive workspace lock across all Buck2 daemon isolation directories, snapshots `MODULE.bzl`, `--records` (if supplied), and the existing `modules.lock`, runs resolution in BXL, stages the new file outside `.buckconfig.d/`, re-verifies that no input file changed concurrently during evaluation, and atomically renames the staged file into `.buckconfig.d/modules.lock`.

---

## Recover a damaged lock

Because Buck2 parses all files inside `.buckconfig.d/` during daemon startup, a corrupted `.buckconfig.d/modules.lock` (for example, from an unresolved Git merge conflict markers inside the lockfile) can prevent the Buck2 daemon from starting at all.

1. If the workspace uses Git, you can simply restore a clean version (`git checkout -- .buckconfig.d/modules.lock`) and re-run `./buck2 mod resolve` (or `./buckmod sync`).
2. If you want to preserve the damaged lockfile for inspection—or there is no clean copy in version control—run the **daemon-free** recovery command:

   ```sh
   ./buck2 mod recover
   ```

   `mod recover` runs purely in the client without starting `buckd`. It atomically hard-links `.buckconfig.d/modules.lock` to `modules.lock.bak` at the workspace root (failing safely rather than clobbering an existing `modules.lock.bak`) and removes `.buckconfig.d/modules.lock`.

3. Once unblocked, regenerate and verify the lock, then delete `modules.lock.bak`:

   ```sh
   # For Git / archive / local workspaces (or when replaying records from an intact backup):
   ./buck2 mod resolve
   # Or, to re-import Registry release metadata:
   ./buckmod sync

   ./buck2 mod check
   rm modules.lock.bak
   ```
