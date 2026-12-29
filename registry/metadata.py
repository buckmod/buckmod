"""Project immutable release records from the lock stored in a tagged tree."""

import json
import re

from registry.protocol import unique

MARK = b"# buckmod.package "
LOCK = ".buckconfig.d/modules.lock"
RESERVED = {
    "buckmod",
    "registry",
    "root",
    "none",
    "prelude",
    "toolchains",
    "config",
    "ovr_config",
    "fbcode",
    "fbsource",
    "fbcode_macros",
    "buck",
}


def alias(value):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", value)
        or value.startswith(("_cmd_", "_bmr_"))
        or value in RESERVED
    ):
        raise ValueError(f"Invalid or reserved alias {value}")


def validate(key, entry):
    name, _, version = key.partition("@")
    if "/" in name:
        if (
            not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?/[a-z0-9_][a-z0-9_.-]{0,99}", name
            )
            or "--" in name.split("/")[0]
        ):
            raise ValueError(f"Invalid identity {name}")
    else:
        alias(name)
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", version):
        raise ValueError(f"Invalid version {version}")
    if type(entry.get("dev_only", False)) is not bool:
        raise ValueError("Expected a boolean dev_only")
    if "toolchain" in entry:
        alias(entry["toolchain"])
        if entry.get("dev_only"):
            raise ValueError("Expected a distinct toolchain role")
    for field in ("deps", "dev_deps", "tags", "use_repo", "rename"):
        if field in entry and not isinstance(entry[field], dict):
            raise ValueError(f"Invalid {field}")
    for field in ("deps", "dev_deps"):
        for dep, spec in entry.get(field, {}).items():
            alias(dep)
            if not isinstance(spec, str) or not re.fullmatch(
                r"(?:[a-z0-9_-]+/[a-z0-9_.-]+@)?[A-Za-z0-9_][A-Za-z0-9_.+-]*", spec
            ):
                raise ValueError(f"{key}: expected exact registry versions")
    names = set(entry.get("deps", {}))
    for hook, imports in entry.get("use_repo", {}).items():
        alias(hook)
        if not isinstance(imports, list) or any(
            not isinstance(x, str) for x in imports
        ):
            raise ValueError("Invalid extension imports")
        for dep in imports:
            alias(dep)
            if dep in names:
                raise ValueError("Duplicate dependency " + dep)
            names.add(dep)
    renames = entry.get("rename", {})
    if renames.keys() - names:
        raise ValueError("Cannot rename undeclared dependency")
    visible = {name.split("/")[1]} if "/" in name else set()
    for dep in names:
        local = renames.get(dep, dep)
        alias(local)
        if local in visible:
            raise ValueError(f"Duplicate alias {local}")
        visible.add(local)
    platform = entry.get("platform", [])
    if (
        not isinstance(platform, list)
        or any(p not in ("prelude", "toolchains") for p in platform)
        or len(set(platform)) != len(platform)
    ):
        raise ValueError("Invalid bootstrap cell")


def package(key, files):
    if LOCK not in files:
        raise ValueError(f"{key}: missing {LOCK}")
    lines = files[LOCK][0].split(b"\n", 2)
    if len(lines) < 2 or not lines[1].startswith(MARK):
        raise ValueError(f"{key}: missing public lock record")
    doc = json.loads(lines[1][len(MARK) :], object_pairs_hook=unique)
    name, _, ver = key.partition("@")
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != "buckmod.package/v1"
        or doc.get("name") != name.split("/")[-1]
        or not isinstance(doc.get("public"), dict)
        or doc["public"].get("version") != ver
    ):
        raise ValueError(f"{key}: source manifest identity mismatch")
    if doc.get("sources") != [] or not isinstance(doc.get("registry"), dict):
        raise ValueError(f"{key}: publish only registry dependencies")
    entry = dict(doc["public"])
    del entry["version"]
    if entry.keys() - {
        "deps",
        "rename",
        "platform",
        "dev_only",
        "toolchain",
        "tags",
        "use_repo",
    }:
        raise ValueError(f"{key}: unexpected public field")
    validate(key, entry)
    return entry, doc["registry"]


def project_manifests(index, native):
    snapshots = {}
    for key, files in native.items():
        metadata, snapshots[key] = package(key, files)
        if metadata.keys() & index[key].keys():
            raise ValueError("public metadata conflicts with source pin")
        index[key].update(metadata)
    for key, entry in index.items():
        if "artifacts" in entry:
            continue
        validate(key, entry)
        if "/" in key and "deps" in entry:
            owner = key.split("/")[0]
            entry["deps"] = {
                k: v if "@" in v else f"{owner}/{k}@{v}"
                for k, v in entry["deps"].items()
            }
    return snapshots


def verify_snapshots(index, snapshots):
    """A mirror can relocate an archive while keeping the same content and edges."""
    for key, snapshot in snapshots.items():
        todo = [key]
        visited = set()
        while todo:
            item = todo.pop()
            for name, spec in index[item].get("deps", {}).items():
                dep = spec if "@" in spec else f"{name}@{spec}"
                if dep not in visited:
                    visited.add(dep)
                    todo.append(dep)
        owner = key.split("/")[0] + "/" if "/" in key else ""
        for dep, entry in snapshot.items():
            ref = dep if "/" in dep else owner + dep
            if ref not in visited or not isinstance(entry, dict):
                raise ValueError(f"{key}: unexpected dependency {dep}")

            def content(record):
                return {k: v for k, v in record.items() if k not in {"url", "dev_deps"}}

            if content(entry) != content(index[ref]):
                raise ValueError(f"{key}: untrusted dependency {ref}")
            visited.remove(ref)
        if visited:
            raise ValueError(f"{key}: missing dependency records {sorted(visited)}")
