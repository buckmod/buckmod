"""Workspace declarations and the public metadata read from source modules."""

load("//internal:identity.bzl", "selection")

def _sorted(d: dict):
    return {k: d[k] for k in sorted(d)}

def module(
        name,
        *,
        version = None,
        deps = {},
        dev_deps = {},
        overrides = {},
        bootstrap = ["buckmod", "prelude", "toolchains"],
        platform = ["prelude", "toolchains"]):
    """Declare exact dependencies and root policy. Each dependency names one cell."""
    fields = dict(
        name = name,
        deps = _sorted(deps),
        dev_deps = _sorted(dev_deps),
        overrides = _sorted(overrides),
        bootstrap = sorted(bootstrap),
    )
    # A consumer reads only the public projection. Development policy stays local.
    public = {"deps": fields["deps"], "platform": platform}
    if version != None:
        public["version"] = version
    inputs = struct(fields = fields, public = public)
    digest = sha256(json.encode(inputs))
    checkouts = {k: v["checkout"] for k, v in overrides.items() if type(v) == "dict" and "checkout" in v}
    sources = {}
    for alias, value in (deps | dev_deps).items():
        name, pin = selection(alias, value)
        if type(pin) == "dict" and name not in overrides:
            sources[name] = pin
    sources.update({k: v for k, v in overrides.items() if type(v) == "dict" and k not in checkouts})
    return struct(
        digest = digest,
        sources = sources,
        checkouts = checkouts,
        public = public,
        **fields
    )
