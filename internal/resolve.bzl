"""Resolve one version per cell. Return a diagnostic string on invalid input."""

load(":identity.bzl", "edges", "selection")
load(":toolchains.bzl", "registrations")
load(":validate.bzl", "bind_imports", "check_deps", "check_entry", "check_root")

def _requests(owner, deps):
    return [(owner,) + selection(alias, deps[alias]) for alias in sorted(deps)]

def pin_label(source):
    if type(source) == "string":
        return source
    if "git" in source:
        return "git." + source["commit"]
    if "url" in source:
        return "archive." + source["sha256"]
    return "local"

def _select(m, name, request):
    if name in m.overrides:
        return m.overrides[name]
    if type(request) == "string":
        return m.sources.get(name, request)
    return request

def _manifest_error(name, source, record):
    if record["name"] != name.split("/")[-1]:
        return "Expected MODULE.bzl to declare {}. Got {}".format(name, record["name"])
    if record.get("pin", source) != source:
        return "Source conflict for {}. Set overrides in MODULE.bzl.".format(name)
    public = record["public"]
    allowed = ["deps", "rename", "use_repo", "platform", "tags", "toolchain", "dev_only", "version"]
    if type(public) != "dict" or any([k not in allowed for k in public]):
        return "Invalid public metadata for " + name
    if "version" in public:
        return check_deps({name: public["version"]}, identities = True)
    return None

def _source_error(m, owner, name, source):
    if name in m.local_paths:
        return "Conflicting source and local_paths for " + name
    if name in m.sources:
        if source != m.sources[name]:
            return "Source conflict for {} between the root and {}. Set overrides in MODULE.bzl.".format(name, owner)
    elif "path" in source or source.get("git", "").startswith("file:"):
        return "{} requests a local source for {}. Pin it in root overrides.".format(owner, name)
    return None

def _expand(m, index, pending, nodes, records, allowed = None):
    # Each round consumes at least one known record or requests another batch.
    for _ in range(len(index or {}) + len(records or {}) + 2):
        if not pending:
            return None
        frontier = pending
        pending = []
        missing = {}
        for owner, name, requested in frontier:
            if name == m.name:
                return "{} depends on the root module {}".format(owner, name)
            selected = _select(m, name, requested)
            source = selected if type(selected) == "dict" else None
            version = pin_label(selected)
            label = name + "@" + version
            public = None
            if source:
                error = _source_error(m, owner, name, source)
                if error:
                    return error
                if records == None:
                    return "Source dependencies need staged resolution. Run ./buck2 mod resolve."
                if name in missing and missing[name] != source:
                    return "Source conflict for {}. Set overrides in MODULE.bzl.".format(name)
                if name not in records:
                    missing[name] = source
                    continue
                record = records[name]
                error = _manifest_error(name, source, record)
                if error:
                    return error
                public = record["public"]
                if name not in m.overrides and type(requested) == "string" and public.get("version") != requested:
                    return "{} requires {}@{}, but the root source declares {}. Set overrides in MODULE.bzl.".format(
                        owner, name, requested, public.get("version"),
                    )
            if name in nodes:
                first = nodes[name]
                if first.entry.get("toolchain") or first.entry.get("dev_only"):
                    return "{} cannot import root-only package {}".format(owner, label)
                if first.selected != selected:
                    return "Version conflict: {} requires {}@{}, but {} requires {}@{}. Set overrides in MODULE.bzl.".format(
                        first.requests[0][0], name, first.selected, owner, name, selected,
                    )
                first.requests.append((owner, requested))
                continue
            path = m.local_paths.get(name)
            if source:
                path = source.get("path")
                entry = {k: v for k, v in public.items() if k != "version"} | ({} if path else source)
            elif index == None:
                return struct(pending = {}, registry = True)
            elif label in index:
                entry = index[label]
            else:
                return "{} requires {}. Provide a source or a registry record.".format(owner, label)
            if type(entry) == "dict" and "artifacts" in entry:
                return label + " is an artifact release, not a module"
            error = check_entry(entry, path != None, source_deps = source != None)
            if error:
                return label + ": " + error
            if entry.get("toolchain") and allowed != "toolchain":
                return label + " must be registered by the root in toolchains"
            if allowed == "toolchain" and not entry.get("toolchain"):
                return label + " does not provide a toolchain role"
            if entry.get("dev_only") and allowed != "dev":
                return label + " is restricted to root dev_deps"
            deps = entry.get("deps", {})
            if "/" in name:
                # A short version in a published manifest refers to its own namespace.
                owner_prefix = name.partition("/")[0] + "/"
                deps = {k: owner_prefix + k + "@" + v if type(v) == "string" and "@" not in v else v for k, v in deps.items()}
                error = check_deps(deps, sources = source != None)
                if error:
                    return label + ": " + error
            nodes[name] = struct(
                selected = selected,
                public = public,
                version = version,
                requests = [(owner, requested)],
                entry = entry,
                deps = dict(deps),
                aliases = {},
                path = path,
            )
            pending.extend(_requests(label, deps))
        if missing:
            return struct(pending = missing, registry = False)
        allowed = None
    return "Module discovery did not converge"

def _cycle(nodes):
    # Remove leaves. Every remaining node has a successor in the remaining graph.
    parents = {name: [] for name in nodes}
    remaining = {}
    for name, node in nodes.items():
        children = edges(node.deps)
        remaining[name] = len(children)
        for child in children:
            parents[child].append(name)
    leaves = [name for name, n in remaining.items() if n == 0]
    for _ in range(len(nodes)):
        if not leaves:
            break
        leaf = leaves.pop()
        remaining.pop(leaf)
        for parent in parents[leaf]:
            remaining[parent] -= 1
            if remaining[parent] == 0:
                leaves.append(parent)
    if not remaining:
        return None
    name = sorted(remaining)[0]
    visited = {}
    path = []
    for _ in range(len(remaining) + 1):
        if name in visited:
            return "Dependency cycle: " + " -> ".join(path[visited[name]:] + [name])
        visited[name] = len(path)
        path.append(name)
        name = sorted([d for d in edges(nodes[name].deps) if d in remaining])[0]

    return None

def _extend(m, index, nodes, records):
    # Each extension sees the same application graph. Merge all requests together.
    tags = {m.name: m.tags}
    for name in sorted(nodes):
        tags[name] = nodes[name].entry.get("tags", {})
    for owner, values in tags.items():
        for key in values:
            if key not in m.extensions:
                return "{} requires an unregistered extension: {}".format(owner, key)
    outputs = {}
    requests = []
    for key in sorted(m.extensions):
        ctx = struct(
            root = m.name,
            versions = {n: nodes[n].version for n in sorted(nodes)},
            tags = {n: values[key] for n, values in tags.items() if key in values},
        )
        deps = m.extensions[key].implementation(ctx)
        error = check_deps(deps, sources = True)
        if error:
            return "Extension {}: {}".format(key, error)
        outputs[key] = deps
        requests.extend(_requests("extension " + key, deps))
    error = _expand(m, index, requests, nodes, records)
    if error:
        return error
    for name, node in nodes.items():
        if name not in tags and node.entry.get("tags"):
            return "Extension dependency {} adds new tags. Declare it in deps instead.".format(name)

    return outputs

def _bind(m, nodes, outputs):
    for name, node in nodes.items():
        entry = node.entry
        bindings = bind_imports(
            name,
            node.deps,
            entry.get("use_repo", {}),
            entry.get("rename", {}),
            entry.get("platform", []),
            outputs,
        )
        if type(bindings) == "string":
            return name + ": " + bindings
        node.aliases.update(bindings)
    root = bind_imports("root", m.deps | m.dev_deps, m.use_repo, m.rename, m.bootstrap, outputs)
    if type(root) == "string":
        return root
    roles = {}
    for tc in m.toolchains:
        role = nodes[tc.name].entry["toolchain"]
        if role in roles:
            return "Multiple toolchains provide " + role
        roles[role] = True
        alias = role + "_rules"
        if alias in root or tc.name in root:
            return "Toolchain alias conflict: " + tc.name
        root[alias] = tc.name
    return root

def resolve(m, index = {}, records = None):
    """Return the graph, a request for more inputs, or a diagnostic string.

    An empty index describes a source-only workspace. None defers loading a
    configured index until a version or toolchain actually needs it.
    """
    error = check_root(m)
    if error:
        return error
    if index != None and type(index) != "dict":
        return "Expected a registry indexed by name@version"
    nodes = {}
    for owner, deps, kind in [
        (m.name + " (toolchain)", {t.name: t.version for t in m.toolchains}, "toolchain"),
        (m.name + " (dev)", m.dev_deps, "dev"),
        (m.name, m.deps, None),
    ]:
        error = _expand(m, index, _requests(owner, deps), nodes, records, kind)
        if error:
            return error
    error = _cycle(nodes)
    if error:
        return error
    outputs = _extend(m, index, nodes, records)
    if type(outputs) != "dict":
        return outputs
    aliases = _bind(m, nodes, outputs)
    if type(aliases) == "string":
        return aliases
    error = _cycle(nodes)
    if error:
        return error
    for name in list(m.overrides) + list(m.local_paths):
        if name not in nodes:
            return "Unused root override: " + str(name)
    if index == None and any([t.implementation != None and t.releases == None for t in m.toolchains]):
        return struct(pending = {}, registry = True)
    selected = registrations(m.toolchains, nodes, index or {})
    if type(selected) == "string":
        return selected
    uses_registry = any([type(n.selected) == "string" for n in nodes.values()]) or any([
        t.implementation != None and t.releases == None for t in m.toolchains
    ])
    return struct(uses_registry = uses_registry, nodes = {name: nodes[name] for name in sorted(nodes)}, root = aliases, toolchains = selected)
