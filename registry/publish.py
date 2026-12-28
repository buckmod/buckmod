#!/usr/bin/env python3
"""Build a static registry directory and print its snapshot digest."""

import argparse
import graphlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from registry.protocol import (
    ROOT,
    encode,
    endpoint,
    load,
    pointer,
    snapshot_digest,
    snapshot_key,
    token,
    unique,
)


def checkout(sources, source):
    """Read only committed files. A dirty checkout must not change a release."""
    required = {"repo", "commit"}
    if source.keys() != required and (source.keys() != required | {"path"}):
        raise ValueError(f"unexpected Git source fields {sorted(source)}")
    repo = sources / token(source["repo"])
    commit = source["commit"]
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError(f"expected a full commit for {repo.name}")
    if source.get("path", ".") == ".":
        tree = commit
    else:
        path = source["path"]
        if not isinstance(path, str):
            raise ValueError("expected a Git source path")
        for part in path.split("/"):
            token(part)
        tree = f"{commit}:{path}"
    raw = subprocess.check_output(
        [
            "git",
            "-C",
            repo,
            "-c",
            "tar.umask=0022",
            "archive",
            "--format=tar",
            tree,
            "--",
        ]
    )
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for entry in archive:
            if entry.isdir():
                continue
            if not entry.isfile():
                raise ValueError(f"unsupported entry in {repo.name}: {entry.name}")
            files[entry.name] = (
                archive.extractfile(entry).read(),
                entry.mode & 0o111 != 0,
            )
    if not files:
        raise ValueError(f"empty release {repo.name} {tree}")
    return files


def pack(files):
    """Normalize timestamps, permissions and ordering for reproducible pins."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, (data, executable) in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if executable else 0o644
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), compresslevel=9, mtime=0)


def publish_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        tmp = Path(stage) / path.name
        tmp.write_bytes(data)
        tmp.chmod(0o644)
        os.replace(tmp, path)


def validate_pin(pin):
    url = pin["url"]
    if (
        not re.fullmatch(r"https?://[A-Za-z0-9._:/+~%@-]+", url)
        or not urlsplit(url).hostname
        or urlsplit(url).username is not None
        or not re.fullmatch("[0-9a-f]{64}", pin["sha256"])
    ):
        raise ValueError(f"invalid URL or SHA-256 for {url}")
    if "strip_prefix" in pin:
        for part in pin["strip_prefix"].split("/"):
            token(part)


def project_manifests(index, native):
    """Validate the catalog in an isolated workspace before publication."""
    buck = ROOT / "buck2"
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        cells = ["[cells]", "root = .", "buckmod = resolver"]
        mappings = ["[cell_mappings]", "buckmod ="]
        loads = []
        records = []
        for i, (key, files) in enumerate(sorted(native.items())):
            cell = f"pkg{i}"
            cells.append(f"{cell} = {cell}")
            mappings.append(f"{cell} = buckmod")
            for path, (data, _) in files.items():
                if Path(path).is_absolute() or ".." in Path(path).parts:
                    raise ValueError("invalid module source path")
                out = work / cell / path
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
            loads.append(f'load("@{cell}//:MODULE.bzl", m{i} = "manifest")')
            records.append(f'    "{key}": m{i},')
        (work / "sources.bzl").write_text(
            "\n".join(loads + ["sources = {", *records, "}", ""])
        )
        (work / ".buckconfig").write_text(
            "\n".join(
                cells
                + mappings
                + [
                    "[buck2]",
                    "strict_cell_mappings = true",
                    "[cell_mappings]",
                    "root = "
                    + ",".join(["buckmod"] + [f"pkg{i}" for i in range(len(native))]),
                    "",
                ]
            )
        )
        (work / "index.json").write_bytes(encode(index))
        (work / "validate.bxl").write_bytes(
            (ROOT / "registry/validate.bxl").read_bytes()
        )
        # The validator uses this checkout's public Starlark API.
        for name in load(ROOT / "bootstrap.json"):
            src = ROOT / token(name)
            dest = work / "resolver" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dest)
            else:
                shutil.copyfile(src, dest)
        try:
            result = subprocess.run(
                [buck, "bxl", "//validate.bxl:check"],
                check=False,
                cwd=work,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode:
                raise ValueError("invalid registry metadata: " + result.stderr)
            public = json.loads(result.stdout, object_pairs_hook=unique)
            if public.keys() != native.keys():
                raise ValueError("incomplete module projections")
            for key, metadata in public.items():
                index[key].update(metadata)
        finally:
            subprocess.run(
                [buck, "kill"], check=False, cwd=work, capture_output=True, timeout=30
            )

    for key, entry in index.items():
        if "/" in key and "deps" in entry:
            owner = key.split("/")[0]
            entry["deps"] = {
                alias: version if "@" in version else f"{owner}/{alias}@{version}"
                for alias, version in entry["deps"].items()
            }


def validate_catalog(index, native):
    project_manifests(index, native)
    # Different versions of a package can belong to unrelated application graphs.
    edges = graphlib.TopologicalSorter()
    for owner, entry in index.items():
        for name, version in entry.get("deps", {}).items():
            key = version if "@" in version else f"{name}@{version}"
            if key not in index:
                raise ValueError(f"{owner} requires missing {key}")
            dep = index[key]
            if dep.get("toolchain") or dep.get("dev_only") or "artifacts" in dep:
                raise ValueError(f"{owner} cannot import {key} as a dependency")
            edges.add(owner, key)
    try:
        edges.prepare()
    except graphlib.CycleError as exc:
        raise ValueError(
            "Dependency cycle: " + " -> ".join(reversed(exc.args[1]))
        ) from exc


def check_releases(history, candidate):
    """Preserve the first published contract even after a version is withdrawn."""
    for key, entry in sorted(candidate.items()):
        if key not in history:
            continue
        previous = history[key]
        for field in sorted(previous.keys() | entry.keys()):
            if (
                field not in previous
                or field not in entry
                or encode(previous[field]) != encode(entry[field])
            ):
                raise ValueError(
                    f"{key}: published field {field} changed. Choose a new version"
                )


def history_for(output):
    ledger = output / "history.json"
    if ledger.is_file():
        return load(ledger)
    if not (output / "latest.json").exists():
        return {}
    # Seed a local publisher that already has a distribution tree.
    digest = snapshot_digest(load(output / "latest.json"))
    data = (output / snapshot_key(digest)).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("corrupt previous snapshot")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        return json.load(archive.extractfile("index.json"), object_pairs_hook=unique)


def publish(root, sources, output, base_url):
    base_url = endpoint(base_url)
    if not (root / "modules").is_dir() and not (root / "artifacts").is_dir():
        raise ValueError(
            "expected a registry data directory containing modules/ or artifacts/"
        )

    def archive(prefix, files):
        data = pack(files)
        sha = hashlib.sha256(data).hexdigest()
        key = f"{prefix}/{sha}.tar.gz"
        path = output / key
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError(f"corrupt immutable archive {path}")
        else:
            publish_file(path, data)
        return {"url": f"{base_url}/{key}", "sha256": sha}

    index = {}
    native = {}
    modules = root / "modules"
    for path in sorted(
        [*modules.glob("*/*/metadata.json"), *modules.glob("*/*/*/metadata.json")]
    ):
        name = token(path.parent.parent.name)
        if path.parents[2] != modules:
            name = token(path.parents[2].name) + "/" + name
        version = token(path.parent.name)
        entry = load(path)
        source = entry.pop("source")
        project = entry.pop("manifest", False)
        if type(project) is not bool or (project and (entry or "url" in source)):
            raise ValueError(
                f"{path}: manifest packages require a Git source and no duplicate fields"
            )
        if not entry.keys() <= {
            "deps",
            "dev_deps",
            "dev_only",
            "platform",
            "toolchain",
            "rename",
            "tags",
            "use_repo",
        }:
            raise ValueError(f"unexpected module fields in {path}")
        if "url" in source:
            if source.keys() - {"url", "sha256", "strip_prefix"}:
                raise ValueError(f"unexpected archive source fields in {path}")
            validate_pin(source)
            pin = source
        else:
            files = checkout(sources, source)
            if project:
                if "MODULE.bzl" not in files:
                    raise ValueError(f"{path}: missing MODULE.bzl")
                native[f"{name}@{version}"] = files
            pin = archive(f"modules/{name}", files)
        index[f"{name}@{version}"] = entry | pin
    for path in sorted((root / "artifacts").glob("*.json")):
        for key, entry in load(path).items():
            if key in index or not entry.get("artifacts"):
                raise ValueError(f"duplicate or invalid artifact release {key}")
            for pin in entry["artifacts"].values():
                validate_pin(pin)
            index[key] = entry
    validate_catalog(index, native)
    history = history_for(output)
    check_releases(history, index)
    snapshot = archive("snapshots", {"index.json": (encode(index), False)})
    release = pointer(snapshot["sha256"])
    publish_file(output / "history.json", encode(history | index))
    publish_file(output / "latest.json", encode(release))
    return release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="registry metadata directory")
    parser.add_argument(
        "--sources",
        type=Path,
        default=ROOT.parent,
        help="parent of the local source repositories",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8137",
        help="public URL of the output directory",
    )
    args = parser.parse_args()
    try:
        release = publish(args.data, args.sources, args.output, args.base_url)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as exc:
        parser.error(str(exc))
    print(release["sha256"])


if __name__ == "__main__":
    main()
