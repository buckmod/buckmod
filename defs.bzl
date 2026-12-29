"""Workspace declarations and the public metadata read from source modules."""

load("//internal:identity.bzl", "selection")

def git(remote, *, commit):
    """Select a Git tree at an immutable commit."""
    return {"git": remote, "commit": commit}

def archive(url, *, sha256, strip_prefix = None):
    """Select a pinned HTTP archive."""
    source = {"url": url, "sha256": sha256}
    if strip_prefix != None:
        source["strip_prefix"] = strip_prefix
    return source

def local(path):
    """Read both sources and module metadata from a working tree."""
    return {"path": path}

def toolchain(name, version, *, implementation = None, inputs = {}, revision = "1", releases = None):
    """Request a rule package and optionally resolve its artifact inputs."""
    if type(version) == "string" and "@" in version:
        if "/" in name or "/" not in version.partition("@")[0]:
            fail("Use one owner/package identity per toolchain registration")
        name, version = selection(name, version)
    return struct(name = name, version = version, implementation = implementation, inputs = inputs, revision = revision, releases = releases)

def extension(*, version, implementation):
    """Register a statically loaded function and its lock input version."""
    if type(version) != "string" or not version:
        fail("An extension needs a non-empty version string")
    return struct(version = version, implementation = implementation)

def _pin(cell):
    section = "external_cell_" + cell
    return [read_root_config("external_cells", cell, "")] + [
        read_root_config(section, k, "")
        for k in ["git_origin", "commit_hash", "object_format", "url", "sha256", "strip_prefix"]
    ]

_REGISTRY = _pin("registry") + [read_root_config("buckmod", "owner", "")]
_RESOLVER = _pin("buckmod")

def _sorted(d: dict):
    return {k: d[k] for k in sorted(d)}

def module(
        name,
        *,
        version = None,
        deps = {},
        dev_deps = {},
        toolchains = [],
        overrides = {},
        local_paths = {},
        tags = {},
        use_repo = {},
        rename = {},
        bootstrap = ["buckmod", "prelude", "toolchains"],
        extensions = {},
        platform = [],
        dev_only = False,
        toolchain_role = None):
    """Declare exact dependencies and root policy. Each dependency names one cell."""
    fields = dict(
        name = name,
        deps = _sorted(deps),
        dev_deps = _sorted(dev_deps),
        overrides = _sorted(overrides),
        local_paths = _sorted(local_paths),
        tags = _sorted(tags),
        use_repo = _sorted(use_repo),
        rename = _sorted(rename),
        bootstrap = sorted(bootstrap),
    )
    # A consumer reads only the public projection. Development policy stays local.
    public = {k: fields[k] for k in ["deps", "rename", "tags", "use_repo"]}
    public.update(platform = platform, dev_only = dev_only)
    if version != None:
        public["version"] = version
    if toolchain_role != None:
        public["toolchain"] = toolchain_role
    inputs = struct(
        fields = fields,
        public = public,
        extensions = {k: extensions[k].version for k in sorted(extensions)},
        toolchains = [
            (t.name, t.version, t.revision, t.inputs) if t.releases == None else
            (t.name, t.version, t.revision, t.inputs, t.releases)
            for t in toolchains
        ],
        resolver = _RESOLVER,
    )
    digest = sha256(json.encode(inputs))
    requirements = deps | dev_deps | {tc.name: tc.version for tc in toolchains}
    sources = {k: v for k, v in (requirements | overrides).items() if type(v) == "dict"}
    return struct(
        toolchains = toolchains,
        extensions = extensions,
        digest = digest,
        registry_pin = _REGISTRY,
        sources = sources,
        public = public,
        **fields
    )
