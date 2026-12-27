"""Resolve one version per cell. Return a diagnostic string on invalid input."""

load(":toolchains.bzl", "registrations")
load(":validate.bzl", "bind_imports", "check_deps", "check_entry", "check_root")

def _requests(owner, deps):
    return [(owner, name, deps[name]) for name in sorted(deps)]

def _version(source):
    if "git" in source:
        return "git." + source["commit"]
    if "url" in source:
        return "archive." + source["sha256"]
    return "local"

def _expand(m, index, pending, nodes, read_sources, allowed = None):
    # Every nonempty round discovers a record or exhausts the frontier.
    for _ in range(len(index) + len(m.sources) + 1):
        if not pending:
            return None
        frontier = pending
        pending = []
        names = sorted({n: True for _, n, _ in frontier if n in m.sources and n not in nodes})
        records = read_sources(names) if names else {}
        if hasattr(records, "pending"):
            return records
        for owner, name, requested in frontier:
            if name == m.name:
                return "{} depends on the root module {}".format(owner, name)
            source = m.sources.get(name)
            version = _version(source) if source else m.overrides.get(name, requested)
            label = name + "@" + version
            if name in nodes:
                if nodes[name].entry.get("toolchain") or nodes[name].entry.get("dev_only"):
                    return "{} cannot import root-only package {}".format(owner, label)
                first = nodes[name]
                if first.version != version:
                    return "Version conflict: {} requires {}@{}, but {} requires {}. Set overrides in MODULE.bzl.".format(
                        first.requests[0][0], name, first.version, owner, label,
                    )
                first.requests.append((owner, requested))
                continue
            path = m.local_paths.get(name)
            if source:
                record = records.get(name)
                if not record or record["name"] != name:
                    return "Expected MODULE.bzl to declare {}. Got {}".format(name, record["name"] if record else None)
                path = source.get("path")
                public = record["public"]
                if type(public) != "dict" or any([k not in ["deps", "rename", "use_repo", "platform", "tags", "toolchain", "dev_only"] for k in public]):
                    return "Invalid public metadata for " + name
                entry = public | ({} if path else source)
            elif label in index:
                entry = index[label]
            else:
                return "{} requires {}, missing from the registry".format(owner, label)
            if type(entry) == "dict" and "artifacts" in entry:
                return label + " is an artifact release, not a module"
            error = check_entry(entry, path != None)
            if error:
                return label + ": " + error
            if entry.get("toolchain") and allowed != "toolchain":
                return label + " must be registered by the root in toolchains"
            if allowed == "toolchain" and not entry.get("toolchain"):
                return label + " does not provide a toolchain role"
            if entry.get("dev_only") and allowed != "dev":
                return label + " is restricted to root dev_deps"
            deps = entry.get("deps", {})
            nodes[name] = struct(
                version = version,
                requests = [(owner, requested)],
                entry = entry,
                deps = dict(deps),
                aliases = {},
                path = path,
            )
            pending.extend(_requests(label, deps))
        allowed = None
    return None

def _cycle(nodes):
    # Remove leaves. Every remaining node has a successor in the remaining graph.
    parents = {name: [] for name in nodes}
    remaining = {}
    for name, node in nodes.items():
        remaining[name] = len(node.deps)
        for child in node.deps:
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
        name = sorted([d for d in nodes[name].deps if d in remaining])[0]

    return None

def _extend(m, index, nodes, read_sources):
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
        error = check_deps(deps)
        if error:
            return "Extension {}: {}".format(key, error)
        outputs[key] = deps
        requests.extend(_requests("extension " + key, deps))
    error = _expand(m, index, requests, nodes, read_sources)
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
    for tc in m.toolchains:
        if tc.name in root:
            return "Toolchain alias conflict: " + tc.name
        root[tc.name] = tc.name
    return root

def resolve(m, index, read_sources = None):
    """Return the graph, a pending manifest batch, or a diagnostic string."""
    error = check_root(m)
    if error:
        return error
    if type(index) != "dict":
        return "Expected a registry indexed by name@version"
    if m.sources and read_sources == None:
        return "Source overrides need staged resolution. Run ./buckmod resolve or ./buckmod check."
    nodes = {}
    for owner, deps, kind in [
        (m.name + " (toolchain)", {t.name: t.version for t in m.toolchains}, "toolchain"),
        (m.name + " (dev)", m.dev_deps, "dev"),
        (m.name, m.deps, None),
    ]:
        error = _expand(m, index, _requests(owner, deps), nodes, read_sources, kind)
        if error:
            return error
    error = _cycle(nodes)
    if error:
        return error
    outputs = _extend(m, index, nodes, read_sources)
    if type(outputs) != "dict":
        return outputs
    aliases = _bind(m, nodes, outputs)
    if type(aliases) == "string":
        return aliases
    error = _cycle(nodes)
    if error:
        return error
    for name in list(m.overrides) + list(m.local_paths) + list(m.sources):
        if name not in nodes:
            return "Unused root override: " + str(name)
    selected = registrations(m.toolchains, nodes, index)
    if type(selected) == "string":
        return selected
    return struct(nodes = {name: nodes[name] for name in sorted(nodes)}, root = aliases, toolchains = selected)
