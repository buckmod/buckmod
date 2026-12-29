"""Keep public requirements independent of a producer's workspace selections."""

load(":identity.bzl", "selection")
load(":validate.bzl", "check_deps", "check_source")

_MARK = "# buckmod.package "
_PRIVATE = "# buckmod.records "
_SCHEMA = "buckmod.package/v1"

def _portable(pin):
    return "path" not in pin and not pin.get("git", "").startswith("file:")

def _key(name, pin):
    # Two incoming paths can legitimately require different commits of one name.
    return json.encode([name, {k: pin[k] for k in sorted(pin)}])

def _visit(public, pool):
    """Follow original source edges, collecting exact registry requests separately."""
    queue = [public]
    seen = {}
    versions = {}
    for _ in range(len(pool) + 2):
        if not queue:
            break
        deps = queue.pop().get("deps", {})
        problem = check_deps(deps, sources = True)
        if problem:
            fail(problem)
        for alias, value in deps.items():
            name, pin = selection(alias, value)
            if type(pin) == "string":
                versions[name + "@" + pin] = True
            elif _portable(pin):
                key = _key(name, pin)
                if key not in seen:
                    if key not in pool:
                        fail("Incomplete public closure for " + name)
                    seen[key] = pool[key]
                    queue.append(pool[key]["public"])
    return [seen[k] for k in sorted(seen)], versions

def _subset(versions, index, requested = None):
    """Copy reachable registry metadata. Workspace-local replacements stay private."""
    result = {}
    pending = versions
    for _ in range(len(index) + 1):
        if not pending:
            break
        batch = pending
        pending = {}
        for key in batch:
            if key in result:
                continue
            if requested != None:
                requested[key] = True
            if key not in index:
                if requested == None and "/" in key:
                    fail("Incomplete public closure: missing " + key)
                continue
            entry = index[key]
            result[key] = {k: v for k, v in entry.items() if k != "dev_deps"}
            for alias, value in entry.get("deps", {}).items():
                name, ver = selection(alias, value)
                if "/" in key and "/" not in name:
                    fail(key + ": expected owner/package@version for " + alias)
                pending[name + "@" + ver] = True
    return {k: result[k] for k in sorted(result)}

def _merge(table, key, value, name):
    if key not in table:
        table[key] = value
    elif table[key] != value:
        fail("Contradictory public records for " + name)

def consume(inputs, name, pin, text):
    lines = text.split("\n", 2)
    if len(lines) < 2 or not lines[1].startswith(_MARK):
        fail("Missing public lock record for " + name)
    doc = json.decode(lines[1][len(_MARK):])
    if doc.get("schema") != _SCHEMA or doc["name"] != name.split("/")[-1]:
        fail("Expected lock to declare " + name)
    # Check completeness in isolation before merging either branch of a diamond.
    own = {}
    for row in doc["sources"]:
        source = row["pin"]
        if check_source(source) or not _portable(source):
            fail("Invalid transitive pin for " + row["name"])
        key = _key(row["name"], source)
        if key in own:
            fail("Duplicate source in " + name)
        own[key] = row
    rows, versions = _visit(doc["public"], own)
    if len(rows) != len(own) or _subset(versions, doc["registry"]) != doc["registry"]:
        fail("Unreachable lock record in " + name)
    for row in rows:
        _merge(inputs.sources, _key(row["name"], row["pin"]), row, row["name"])
    _merge(inputs.sources, _key(name, pin), {"name": name, "pin": pin, "public": doc["public"]}, name)
    for key, entry in doc["registry"].items():
        _merge(inputs.releases, key, entry, key)

def inputs():
    return struct(sources = {}, releases = {})

def lookup(records, name, source):
    return records.sources.get(_key(name, source))

def replay(text, inherited, extra):
    """Merge exact records. A version keeps its identity across imports."""
    result = {}
    lines = text.split("\n", 3)
    rows = []
    if len(lines) > 1 and lines[1].startswith(_MARK):
        rows.append(json.decode(lines[1][len(_MARK):])["registry"])
    if len(lines) > 2 and lines[2].startswith(_PRIVATE):
        rows.append(json.decode(lines[2][len(_PRIVATE):]))
    for entries in rows + [inherited, extra]:
        if type(entries) != "dict":
            fail("Expected an object of exact release records")
        for key, entry in entries.items():
            if type(entry) != "dict":
                fail("Invalid release record for " + key)
            value = entry
            if "dev_deps" in entry:
                value = {k: v for k, v in entry.items() if k != "dev_deps"}
            _merge(result, key, value, key)
    return result

def public_requests(m, records, releases, requested):
    # Root overrides can hide records required by a downstream consumer.
    _, versions = _visit(m.public, records.sources)
    _subset(versions, releases, requested)

def metadata(m, records, releases, used):
    rows, versions = _visit(m.public, records.sources)
    public = _subset(versions, releases)
    projection = _MARK + json.encode({
        "schema": _SCHEMA,
        "name": m.name,
        "public": {k: v for k, v in m.public.items() if v},
        "sources": rows,
        "registry": public,
    })
    # Keep root-only inputs out of the public dependency closure.
    private = {k: v for k, v in used.items() if k not in public}
    return projection + "\n" + _PRIVATE + json.encode(private)

def mounts(m):
    """Include original public pins that a private override masks during development."""
    bindings = {}
    for name, pin in sorted(m.sources.items()):
        bindings[_key(name, pin)] = (name, pin)
    for name, pin in sorted(m.deps.items()):
        if type(pin) == "dict" and _portable(pin):
            bindings[_key(name, pin)] = (name, pin)
    return {"_cmd_" + str(i): pair for i, pair in enumerate(bindings.values())}
