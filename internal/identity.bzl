"""Registry identities are graph keys. Only local aliases appear in BUCK files."""

_OWNER = regex(r"^[a-z0-9]([a-z0-9-]{0,37}[a-z0-9])?$")
_REPO = regex(r"^[a-z0-9_][a-z0-9_.-]{0,99}$")

def qualified(name):
    if type(name) != "string":
        return False
    owner, _, repo = name.partition("/")
    return _OWNER.match(owner) and "--" not in owner and _REPO.match(repo)

def selection(alias, value):
    if type(value) == "string" and "@" in value:
        name, _, version = value.partition("@")
        return (name, version)
    if type(value) == "dict" and "package" in value:
        return (value["package"], {k: v for k, v in value.items() if k != "package"})
    return (alias, value)

def edges(deps):
    return {selection(k, v)[0]: True for k, v in deps.items()}

def cell(name):
    # GitHub owner names cannot contain underscores. Reserve this cell prefix
    # so a source dependency cannot shadow a registry package.
    return "_bmr_" + name.replace("/", "__") if "/" in name else name
