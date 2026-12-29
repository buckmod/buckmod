"""Workspace declarations and the public metadata read from source modules."""

load("//internal:identity.bzl", "selection")

def _source(pin, package):
    return pin if package == None else {"package": package} | pin

def git(remote, *, commit, package = None):
    """Select a Git tree at an immutable commit."""
    return _source({"git": remote, "commit": commit}, package)

def archive(url, *, sha256, strip_prefix = None, package = None):
    """Select a pinned HTTP archive."""
    source = {"url": url, "sha256": sha256}
    if strip_prefix != None:
        source["strip_prefix"] = strip_prefix
    return _source(source, package)

def local(path, *, package = None):
    """Read both sources and module metadata from a working tree."""
    return _source({"path": path}, package)

def checkout(path):
    """Override a catalog package's files while keeping its published dependency edges."""
    return {"checkout": path}

def toolchain(name, version, *, implementation = None, inputs = {}, releases = None):
    """Request a rule package and optionally resolve its artifact inputs."""
    if type(version) == "string" and "@" in version:
        if "/" in name or "/" not in version.partition("@")[0]:
            fail("Use one owner/package identity per toolchain registration")
        name, version = selection(name, version)
    return struct(name = name, version = version, implementation = implementation, inputs = inputs, releases = releases)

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
        bootstrap = ["buckmod", "prelude", "toolchains"],
        platform = [],
        dev_only = False,
        toolchain_role = None):
    """Declare exact dependencies and root policy. Each dependency names one cell."""
    fields = dict(
        name = name,
        deps = _sorted(deps),
        dev_deps = _sorted(dev_deps),
        overrides = _sorted(overrides),
        bootstrap = sorted(bootstrap),
    )
    # A consumer reads only the public projection. Development policy stays local.
    public = {"deps": fields["deps"]}
    public.update(platform = platform, dev_only = dev_only)
    if version != None:
        public["version"] = version
    if toolchain_role != None:
        public["toolchain"] = toolchain_role
    inputs = struct(
        fields = fields,
        public = public,
        toolchains = [(t.name, t.version, t.inputs, t.implementation != None, t.releases != None) for t in toolchains],
    )
    digest = sha256(json.encode(inputs))
    checkouts = {k: v["checkout"] for k, v in overrides.items() if type(v) == "dict" and "checkout" in v}
    sources = {}
    for alias, value in (deps | dev_deps | {tc.name: tc.version for tc in toolchains}).items():
        name, pin = selection(alias, value)
        if type(pin) == "dict" and name not in overrides:
            sources[name] = pin
    sources.update({k: v for k, v in overrides.items() if type(v) == "dict" and k not in checkouts})
    return struct(
        toolchains = toolchains,
        digest = digest,
        sources = sources,
        checkouts = checkouts,
        public = public,
        **fields
    )
