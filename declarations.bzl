"""Predeclared constructors in the isolated MODULE.bzl environment."""

def module(name, **kwargs):
    return dict(name = name, **kwargs)

def _source(pin, package):
    return pin if package == None else {"package": package} | pin

def git(remote, *, commit, package = None):
    """Select a Git tree at an immutable commit."""
    return _source({"git": remote, "commit": commit}, package)

def archive(url, *, sha256, strip_prefix = None, package = None):
    """Select a pinned HTTP archive."""
    source = {"url": url, "sha256": sha256}
    if strip_prefix != None:
        source["strip_prefix"] = strip_prefix
    return _source(source, package)

def local(path, *, package = None):
    """Read both sources and module metadata from a working tree."""
    return _source({"path": path}, package)

def checkout(path):
    """Override a catalog package's files while keeping its published dependency edges."""
    return {"checkout": path}
