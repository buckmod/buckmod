"""Resolve root registrations against explicit or registry-provided artifact records."""

load(":validate.bzl", "archive_error", "check_deps")

def _plan(tc, catalog, role):
    if tc.implementation == None:
        return {"artifacts": {}, "profiles": [], "options": {}}
    plan = tc.implementation(struct(role = role, inputs = tc.inputs, catalog = catalog))
    if type(plan) == "string":
        return plan
    artifacts = {}
    for key, spec in sorted(plan.artifacts.items()):
        if check_deps({key: "1"}):
            return "Invalid artifact name: " + repr(key)
        package, target = spec
        name, _, version = package.partition("@")
        if check_deps({name: version}) or check_deps({target: "1"}):
            return "Invalid artifact selector: " + repr(spec)
        item = catalog.get(package, {}).get(target)
        if type(item) != "dict":
            return "Missing artifact {}#{}".format(package, target)
        error = archive_error(item)
        if error:
            return package + ": " + error
        artifacts[key] = {
            "package": package,
            "target": target,
            "url": item["url"],
            "sha256": item["sha256"],
        }
        if "sdk" in item:
            artifacts[key]["sdk"] = item["sdk"]
        if "strip_prefix" in item:
            artifacts[key]["strip_prefix"] = item["strip_prefix"]
    # JSON object keys can be sorted. Preserve the project default as the first pair.
    for name in plan.profiles:
        if check_deps({name: "1"}) or name == "_exec":
            return "Invalid target profile: " + repr(name)
    return {"artifacts": artifacts, "profiles": plan.profiles.items(), "options": plan.options}

def registrations(toolchains, nodes, index):
    selected = {}
    if not toolchains:
        return selected
    for tc in toolchains:
        role = nodes[tc.name].entry["toolchain"]
        releases = index if tc.releases == None else tc.releases
        if type(releases) != "dict":
            return "Expected artifact release records for " + tc.name
        catalog = {k: v["artifacts"] for k, v in releases.items() if type(v) == "dict" and type(v.get("artifacts")) == "dict"}
        plan = _plan(tc, catalog, role)
        if type(plan) == "string":
            return tc.name + ": " + plan
        row = {"module": tc.name, "version": nodes[tc.name].version}
        for field, value in plan.items():
            encoded = json.encode(value)
            if "$(" in encoded or "\n" in encoded or "\r" in encoded:
                return "Unsafe toolchain setting: " + field
            row[field] = encoded
        selected[role] = row
    return {k: selected[k] for k in sorted(selected)}
