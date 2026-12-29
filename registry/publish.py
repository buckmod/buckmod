#!/usr/bin/env python3
"""Build a static registry directory and print its snapshot digest."""

import argparse
import graphlib
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from registry import ROOT, digest, encode, load, token
from registry.archive import checkout, pack
from registry.metadata import read_package, validate, verify_snapshots


def endpoint(base):
    base = base.rstrip("/")
    parsed = urlsplit(base)
    if not (
        re.fullmatch(r"[a-zA-Z0-9._:/+~-]+", base)
        and parsed.hostname
        and (
            parsed.scheme == "https"
            or (
                parsed.scheme == "http"
                and parsed.hostname in ("127.0.0.1", "localhost")
            )
        )
    ):
        raise ValueError("use HTTPS or a loopback registry")
    return base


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


def validate_catalog(index, snapshots):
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

    verify_snapshots(index, snapshots)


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


def publish(root, sources, output, base_url):
    base_url = endpoint(base_url)
    ledger = output / "history.json"
    if not ledger.exists() and (output / "latest.json").exists():
        raise ValueError(
            "missing history.json. Restore the version history before publishing"
        )
    history = load(ledger) if ledger.exists() else {}
    if not (root / "modules").is_dir() and not (root / "artifacts").is_dir():
        raise ValueError(
            "expected a registry data directory containing modules/ or artifacts/"
        )

    def archive(prefix, files):
        data = pack(files)
        sha = digest(data)
        key = f"{prefix}/{sha}.tar.gz"
        path = output / key
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError(f"corrupt immutable archive {path}")
        else:
            publish_file(path, data)
        return {"url": f"{base_url}/{key}", "sha256": sha}

    index = {}
    snapshots = {}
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
        key = f"{name}@{version}"
        if not project:
            validate(key, entry)
        if "url" in source:
            if source.keys() - {"url", "sha256", "strip_prefix"}:
                raise ValueError(f"unexpected archive source fields in {path}")
            validate_pin(source)
            pin = source
        else:
            files = checkout(sources, source)
            if project:
                entry, snapshots[key] = read_package(key, files)
            pin = archive(f"modules/{name}", files)
        index[key] = entry | pin
    for path in sorted((root / "artifacts").glob("*.json")):
        for key, entry in load(path).items():
            if key in index or not entry.get("artifacts"):
                raise ValueError(f"duplicate or invalid artifact release {key}")
            for pin in entry["artifacts"].values():
                validate_pin(pin)
            index[key] = entry
    validate_catalog(index, snapshots)
    check_releases(history, index)
    snapshot = archive("snapshots", {"index.json": (encode(index), False)})
    release = {"schema": "buckmod.registry/v1", "sha256": snapshot["sha256"]}
    publish_file(ledger, encode(history | index))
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
