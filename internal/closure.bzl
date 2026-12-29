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

def _closure(public, pool, release, limit):
    """Follow original edges even when workspace overrides change the build graph."""
    sources = {}
    catalog = {}
    queue = [public]
    for _ in range(len(pool) + limit + 1):
        if not queue:
            break
        node = queue.pop()
        deps = node.get("deps", {})
        problem = check_deps(deps, sources = True)
        if problem:
            fail(problem)
        for alias, value in deps.items():
            name, pin = selection(alias, value)
            if type(pin) == "string":
                key = name + "@" + pin
                if key in catalog:
                    continue
                row = release(key)
                if row == None:
                    if "/" in name:
                        fail("Incomplete public closure: missing " + key)
                    continue
                if "dev_deps" in row or "rename" in row:
                    fail("Unexpected public field in " + key)
                for child, spec in row.get("deps", {}).items():
                    if type(spec) != "string" or ("/" in name and "/" not in selection(child, spec)[0]):
                        fail(key + ": expected owner/package@version for " + child)
                catalog[key] = row
                queue.append(row)
            elif _portable(pin):
                key = _key(name, pin)
                if key not in sources:
                    if key not in pool:
                        fail("Incomplete public closure for " + name)
                    sources[key] = pool[key]
                    queue.append(pool[key]["public"])
    if queue:
        fail("Incomplete public closure")
    return [sources[k] for k in sorted(sources)], {k: catalog[k] for k in sorted(catalog)}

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
    def release(key):
        return doc["registry"].get(key)

    rows, catalog = _closure(doc["public"], own, release, len(doc["registry"]))
    if len(rows) != len(own) or catalog != doc["registry"]:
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
    if type(extra) != "dict":
        fail("Expected an object of exact release records")
    for entries in rows + [inherited]:
        if type(entries) != "dict":
            fail("Expected an object of exact release records")
        for key, entry in entries.items():
            _merge(result, key, entry, key)

    def release(key):
        # The import index may contain unrelated or withdrawn records. Only
        # compare identities consulted by a reachable edge or SDK callback.
        if key in extra:
            _merge(result, key, extra[key], key)
        if key in result and type(result[key]) != "dict":
            fail("Invalid release record for " + key)
        return result.get(key)

    return struct(release = release, limit = len(result) + len(extra))

def metadata(m, records, releases, used):
    rows, public = _closure(m.public, records.sources, releases.release, releases.limit)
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

def direct_sources(m):
    """Include original public pins that a private override masks during development."""
    bindings = {}
    for name, pin in sorted(m.sources.items()):
        bindings[_key(name, pin)] = (name, pin)
    for alias, value in sorted(m.deps.items()):
        name, pin = selection(alias, value)
        if type(pin) == "dict" and _portable(pin):
            bindings[_key(name, pin)] = (name, pin)
    return bindings.values()
