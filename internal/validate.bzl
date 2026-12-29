"""Validate registry and root data before rendering any Buck configuration."""

load(":identity.bzl", "qualified", "selection")

_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_RESERVED = ["root", "buckmod", "registry", "prelude", "toolchains", "none", "config", "ovr_config", "fbcode", "fbcode_macros", "fbsource", "buck"]

def _allowed(s, alphabet):
    for c in s.elems():
        if c not in alphabet:
            return False
    return True

def _token(s, extra = ""):
    return type(s) == "string" and s and s[0] in _ALNUM + "_" and _allowed(s, _ALNUM + "._-" + extra)

def check_deps(deps, sources = False, identities = False):
    if type(deps) != "dict":
        return "Expected a dependency dictionary"
    for name, version in deps.items():
        if not (identities and qualified(name)) and (not _token(name) or name in _RESERVED or name.startswith("_cmd_") or name.startswith("_bmr_")):
            return "Invalid or reserved cell name: " + repr(name)
        if sources and type(version) == "dict":
            error = check_source(version)
            if error:
                return name + ": " + error
            continue
        if not identities and type(version) == "string" and "@" in version:
            package, version = selection(name, version)
            if not qualified(package):
                return "Expected owner/package@version for " + name
        if not _token(version, "+"):
            return "Expected an exact version for {}. Got {}".format(name, repr(version))
    return None

def check_root(m):
    if not _token(m.name):
        return "Invalid root module name: " + repr(m.name)
    for deps in [m.deps, m.dev_deps]:
        error = check_deps(deps, sources = True)
        if error:
            return error
    error = check_deps(m.overrides, sources = True, identities = True)
    if error:
        return error
    for name in m.dev_deps:
        if name in m.deps:
            return name + " appears in both deps and dev_deps"
    registrations = {}
    for tc in m.toolchains:
        error = check_deps({tc.name: tc.version}, sources = True, identities = True)
        if error:
            return error
        if not _token(tc.revision, "+"):
            return "Expected an explicit toolchain extension revision"
        if tc.name in registrations:
            return "Duplicate toolchain registration: " + tc.name
        if tc.name in m.deps or tc.name in m.dev_deps or (tc.name in m.overrides and tc.name not in m.sources):
            return "Select the toolchain only in toolchains: " + tc.name
        registrations[tc.name] = True
    if type(m.tags) != "dict" or type(m.local_paths) != "dict":
        return "tags and local_paths must be dictionaries"
    for key in m.extensions:
        if not _token(key):
            return "Invalid extension name: " + repr(key)
    error = check_deps({k: "1" for k in m.local_paths}, identities = True)
    if error:
        return error
    local = dict(m.local_paths)
    for name, source in m.sources.items():
        if name in local:
            return "Conflicting source and local_paths for " + name
        if "path" in source:
            local[name] = source["path"]
    return check_paths(local)

def check_source(source):
    if "path" in source:
        if len(source) != 1:
            return "Choose one source"
        return check_paths({"local": source["path"]})
    for key in source:
        if key not in ["git", "commit", "url", "sha256", "strip_prefix"]:
            return "Unexpected source field: " + str(key)
    return _remote(source, False)

def check_paths(local):
    paths = {}
    for name, path in local.items():
        if type(path) != "string":
            return "Expected a string path for " + str(name)
        for component in path.split("/"):
            if not _token(component):
                return "Expected a normalized project-relative path for " + str(name)
        for previous, owner in paths.items():
            if path == previous or path.startswith(previous + "/") or previous.startswith(path + "/"):
                return "{} and {} share a cell path: {}".format(owner, name, path)
        paths[path] = name
    return None

def _git_error(origin, commit):
    # Buck interprets substitutions and line continuations in configuration values.
    prefix = origin.partition("://")[0] if type(origin) == "string" else ""
    if prefix not in ["https", "ssh", "file"] or not origin.startswith(prefix + "://") or len(origin) <= len(prefix) + 3:
        return "Expected an https://, ssh:// or file:/// Git origin"
    if prefix == "file" and (not origin.startswith("file:///") or origin == "file:///"):
        return "Expected an absolute file:/// Git origin"
    if not _allowed(origin, _ALNUM + "-._~:/@%+"):
        return "Unsafe character in Git origin"
    if type(commit) != "string" or len(commit) not in [40, 64] or not _allowed(commit, "0123456789abcdef"):
        return "Expected a full lowercase Git commit ID"
    return None

def archive_error(entry):
    url = entry.get("url")
    if type(url) != "string":
        return "Expected an HTTP or HTTPS archive URL"
    scheme, _, address = url.partition("://")
    if scheme not in ["http", "https"] or not address.partition("/")[0]:
        return "Expected an HTTP or HTTPS archive URL"
    if not _allowed(url, _ALNUM + "-._~:/@%+"):
        return "Unsafe character in archive URL"
    digest = entry.get("sha256")
    if type(digest) != "string" or len(digest) != 64 or not _allowed(digest, "0123456789abcdef"):
        return "Expected a full lowercase SHA-256 digest"
    if "strip_prefix" in entry:
        prefix = entry["strip_prefix"]
        if type(prefix) != "string" or not all([_token(part, "+") for part in prefix.split("/")]):
            return "Expected a normalized archive strip_prefix"
    return None

def check_entry(entry, local, source_deps = False):
    if type(entry) != "dict":
        return "Expected a registry object"
    for field in entry:
        if field in ["toolchains", "extensions", "overrides", "local_paths", "bootstrap"]:
            return "Root-only field in registry record: " + field
        if field not in ["toolchain", "dev_only", "git", "commit", "url", "sha256", "strip_prefix", "deps", "dev_deps", "tags", "rename", "use_repo", "platform"]:
            return "Unknown registry field: " + field
    if "toolchain" in entry and (not _token(entry["toolchain"]) or entry.get("dev_only")):
        return "Expected a toolchain role distinct from dev_only"
    if type(entry.get("dev_only", False)) != "bool":
        return "Expected a boolean dev_only flag"
    if type(entry.get("tags", {})) != "dict":
        return "Expected a tags dictionary"
    for field in ["deps", "dev_deps"]:
        error = check_deps(entry.get(field, {}), sources = source_deps)
        if error:
            return error
    return _remote(entry, local)

def _remote(entry, local):
    git = "git" in entry or "commit" in entry
    archive = "url" in entry or "sha256" in entry or "strip_prefix" in entry
    if git and archive:
        return "Choose either an archive or a Git source"
    if archive:
        return archive_error(entry)
    if git:
        return _git_error(entry.get("git"), entry.get("commit"))
    if not local:
        return "Expected an archive or Git source"
    return None

def bind_imports(owner, deps, use_repo, rename, platform, outputs):
    """Add imported edges to deps for cycle checking and return local aliases."""
    if type(use_repo) != "dict" or type(rename) != "dict" or type(platform) != "list":
        return "Expected use_repo and rename dictionaries and a platform list"
    for key, names in use_repo.items():
        if key not in outputs:
            return "Unknown extension in use_repo: " + repr(key)
        if type(names) != "list":
            return "use_repo expects a list of output names for " + key
        for name in names:
            if type(name) != "string" or name not in outputs[key]:
                return "Extension {} has no output {}".format(key, repr(name))
            if name in deps:
                return "Duplicate dependency: " + name
            deps[name] = outputs[key][name]
    for name in rename:
        if name not in deps:
            return "Cannot rename undeclared dependency: " + name
    aliases = {}
    if "/" in owner:
        # A published cell can refer to itself using its source repository name.
        own = owner.split("/")[-1]
        if own not in _RESERVED and not own.startswith("_bmr_") and not own.startswith("_cmd_"):
            aliases[own] = owner
    for name in sorted(deps):
        local = rename.get(name, name)
        if not _token(local) or local in _RESERVED or local == owner or local.startswith("_bmr_") or local.startswith("_cmd_"):
            return "Invalid dependency alias: " + repr(local)
        if local in aliases:
            return "Duplicate dependency alias: " + local
        aliases[local] = selection(name, deps[name])[0]
    allowed = ["prelude", "toolchains"]
    if owner == "root":
        allowed.extend(["registry", "buckmod"])
    for name in platform:
        if name not in allowed:
            return "Invalid bootstrap cell: " + repr(name)
        if name in aliases:
            return "Duplicate dependency alias: " + name
        aliases[name] = name
    return aliases
