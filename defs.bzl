"""Workspace declarations and the public metadata read from source modules."""

def git_override(*, remote, commit):
    """Select a Git tree at an immutable commit."""
    return struct(source = {"git": remote, "commit": commit})

def archive_override(*, url, sha256, strip_prefix = None):
    """Select a pinned HTTP archive."""
    source = {"url": url, "sha256": sha256}
    if strip_prefix != None:
        source["strip_prefix"] = strip_prefix
    return struct(source = source)

def local_path_override(path):
    """Read both sources and module metadata from a working tree."""
    return struct(source = {"path": path})


def toolchain(name, version, *, implementation = None, inputs = {}, revision = "1"):
    """Request a registry rule package and optionally resolve its artifact inputs."""
    return struct(name = name, version = version, implementation = implementation, inputs = inputs, revision = revision)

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

_REGISTRY = _pin("registry")
_RESOLVER = _pin("buckmod")

def _sorted(d: dict):
    return {k: d[k] for k in sorted(d)}

def module(
        name,
        *,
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
    sources = {}
    versions = {}
    for key, value in sorted(overrides.items()):
        if type(value) == "struct" and hasattr(value, "source"):
            sources[key] = value.source
        else:
            versions[key] = value
    fields = dict(
        name = name,
        deps = _sorted(deps),
        dev_deps = _sorted(dev_deps),
        overrides = versions,
        local_paths = _sorted(local_paths),
        tags = _sorted(tags),
        use_repo = _sorted(use_repo),
        rename = _sorted(rename),
        bootstrap = sorted(bootstrap),
    )
    # A consumer reads only the public projection. Development policy stays local.
    public = {k: fields[k] for k in ["deps", "rename", "tags", "use_repo"]}
    public.update(platform = platform, dev_only = dev_only)
    if toolchain_role != None:
        public["toolchain"] = toolchain_role
    inputs = struct(
        fields = fields,
        extensions = {k: extensions[k].version for k in sorted(extensions)},
        toolchains = [(t.name, t.version, t.revision, t.inputs) for t in toolchains],
        registry = _REGISTRY,
        resolver = _RESOLVER,
    )
    digest = sha256(json.encode([inputs, sources] if sources else inputs))
    return struct(
        toolchains = toolchains,
        extensions = extensions,
        digest = digest,
        sources = sources,
        public = public,
        **fields
    )
