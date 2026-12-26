"""Declarations evaluated only by the root workspace resolver."""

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
        extensions = {}):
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
    inputs = struct(
        fields = fields,
        extensions = {k: extensions[k].version for k in sorted(extensions)},
        toolchains = [(t.name, t.version, t.revision, t.inputs) for t in toolchains],
        registry = _REGISTRY,
        resolver = _RESOLVER,
    )
    return struct(toolchains = toolchains, extensions = extensions, digest = sha256(json.encode(inputs)), **fields)
