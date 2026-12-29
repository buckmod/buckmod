"""Resolve root registrations against explicit or registry-provided artifact records."""

load(":validate.bzl", "archive_error", "check_deps")

def _plan(tc, lookup, role, explicit):
    if tc.implementation == None:
        return {"artifacts": {}, "profiles": [], "options": {}}

    missing = []
    def release(package):
        name, _, version = package.partition("@")
        if check_deps({name: version}):
            fail("Expected a component@version release: " + package)
        if tc.releases == None:
            record = lookup(package)
        else:
            record = tc.releases.get(package)
            explicit.setdefault(role, {})[package] = record
        if type(record) != "dict" or type(record.get("artifacts")) != "dict":
            missing.append(package)
            return {}
        return record["artifacts"]

    plan = tc.implementation(struct(role = role, inputs = tc.inputs, release = release))
    if missing:
        return "Missing SDK release " + missing[0] + ". Supply its complete target set."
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
        item = release(package).get(target)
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

def registrations(toolchains, nodes, lookup, explicit):
    selected = {}
    if not toolchains:
        return selected
    for tc in toolchains:
        role = nodes[tc.name].entry["toolchain"]
        if tc.releases != None and type(tc.releases) != "dict":
            return "Expected artifact release records for " + tc.name
        plan = _plan(tc, lookup, role, explicit)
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
