"""Attach a registry or update a pin in an existing Buckmod workspace."""

import argparse
import configparser
import os
import re
import subprocess
import tempfile
from pathlib import Path

from registry.protocol import discover


def resolve(project):
    subprocess.run(["./buck2", "mod", "resolve"], cwd=project, check=True)
    if (project / "buck/sync-commands").is_file():
        subprocess.run(["./buck/sync-commands"], cwd=project, check=True)
    subprocess.run(["./buck2", "mod", "check"], cwd=project, check=True)


def refresh(project, changes):
    directory = project / ".buckconfig.d"
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        candidate = Path(tmp) / "fragment"

        def replace(path, data):
            candidate.write_bytes(data)
            os.replace(candidate, path)

        previous = {
            path: path.read_bytes() if path.exists() else None
            for path in (
                *changes,
                directory / "modules.lock",
                directory / "buckmod-commands",
            )
        }
        try:
            # Buck2 reads the cell table before it starts the resolver.
            for path, data in changes.items():
                replace(path, data)
            resolve(project)
        except BaseException:
            for path, data in previous.items():
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    replace(path, data)
            raise


def read_config(path):
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    config.read_string(path.read_text())
    return config


def edit_pin(path, section, key, value):
    """Preserve comments and unrelated settings in the project-owned pin."""
    lines = path.read_bytes().decode().splitlines(keepends=True)
    active = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("["):
            active = line.strip() == f"[{section}]"
        if active and (match := re.match(rf"([ \t]*{key}[ \t]*=[ \t]*)[^\r\n]+", line)):
            lines[i] = match[1] + value + line[match.end() :]
            return "".join(lines).encode()
    raise ValueError(f"expected [{section}] {key} in {path}")


def bootstrap(project, base=None, snapshot=None, *, resolver_commit=None):
    cfg = project / ".buckconfig.d"
    resolver = cfg / "buckmod"
    registry = cfg / "registry"
    if not (project / "MODULE.bzl").is_file() or not resolver.is_file():
        raise ValueError("expected an existing workspace with a Buckmod resolver pin")
    if resolver_commit is not None:
        if base is not None or snapshot is not None:
            raise ValueError("update the resolver and registry separately")
        if not re.fullmatch("[0-9a-f]{40}", resolver_commit):
            raise ValueError("expected a full Git commit")
        pin = edit_pin(
            resolver, "external_cell_buckmod", "commit_hash", resolver_commit
        )
        refresh(project, {resolver: pin})
        return None

    if base is None:
        if not registry.is_file():
            raise ValueError("supply --registry URL to attach a registry")
        base = read_config(registry)["buckmod"]["registry"]
    digest, settings = discover(base, snapshot)
    changes = {registry: settings}
    mapping = read_config(resolver)["cell_mappings"]["buckmod"]
    if "registry" not in map(str.strip, mapping.split(",")):
        changes[resolver] = edit_pin(
            resolver, "cell_mappings", "buckmod", mapping + ",registry"
        )
    refresh(project, changes)
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--registry", help="attach or change the registry base URL")
    parser.add_argument(
        "--snapshot", help="select a SHA-256 digest instead of latest.json"
    )
    parser.add_argument(
        "--resolver-commit", help="update only the resolver to a full Git commit"
    )
    parser.add_argument(
        "--update", action="store_true", help="refresh the saved registry"
    )
    args = parser.parse_args()
    if args.update and (args.registry or args.snapshot or args.resolver_commit):
        parser.error("use --update alone to refresh the saved registry")
    if not any((args.update, args.registry, args.snapshot, args.resolver_commit)):
        parser.error("select --registry, --snapshot, --resolver-commit or --update")
    try:
        digest = bootstrap(
            args.project,
            args.registry,
            args.snapshot,
            resolver_commit=args.resolver_commit,
        )
    except (
        OSError,
        ValueError,
        KeyError,
        configparser.Error,
        subprocess.CalledProcessError,
    ) as exc:
        parser.error(str(exc))
    if digest:
        print(digest)
