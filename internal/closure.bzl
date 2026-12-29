"""Keep public requirements independent of a producer's workspace selections."""

load(":identity.bzl", "selection")
load(":validate.bzl", "check_deps", "check_source")

_MARK = "# buckmod.package "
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

def _subset(versions, index):
    """Copy reachable registry metadata. Workspace-local replacements stay private."""
    result = {}
    pending = versions
    for _ in range(len(index) + 1):
        if not pending:
            break
        batch = pending
        pending = {}
        for key in batch:
            if key in result or key not in index:
                continue
            entry = index[key]
            result[key] = {k: v for k, v in entry.items() if k != "dev_deps"}
            owner = key.partition("@")[0]
            for alias, value in entry.get("deps", {}).items():
                name, ver = selection(alias, value)
                if "/" in owner and "/" not in name:
                    name = owner.partition("/")[0] + "/" + name
                pending[name + "@" + ver] = True
    return {k: result[k] for k in sorted(result)}

def _merge(table, key, value, name):
    if key in table and table[key] != value:
        fail("Contradictory public records for " + name)
    table[key] = value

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
    _merge(inputs.sources, _key(name, pin), {"name": doc["name"], "pin": pin, "public": doc["public"]}, name)
    for key, entry in doc["registry"].items():
        _merge(inputs.snapshot, key, entry, key)

def inputs():
    return struct(sources = {}, snapshot = {})

def lookup(records, name, source):
    return records.sources.get(_key(name, source))

def package(m, records, catalog):
    rows, versions = _visit(m.public, records.sources)
    return _MARK + json.encode({
        "schema": _SCHEMA,
        "name": m.name,
        "public": {k: v for k, v in m.public.items() if v},
        "sources": rows,
        "registry": _subset(versions, catalog) if versions else {},
    })

def mounts(m):
    """Include original public pins that a private override masks during development."""
    bindings = {}
    for name, pin in sorted(m.sources.items()):
        bindings[_key(name, pin)] = (name, pin)
    for name, pin in sorted(m.deps.items()):
        if type(pin) == "dict" and _portable(pin):
            bindings[_key(name, pin)] = (name, pin)
    return {"_cmd_" + str(i): pair for i, pair in enumerate(bindings.values())}
