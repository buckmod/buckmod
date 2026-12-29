"""Import release records or update the resolver of an existing workspace."""

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from registry.protocol import discover, encode


def command(project, *args, capture=False):
    launcher = (
        "./buck2" if (project / "buck2").is_file() else os.getenv("BUCK2", "buck2")
    )
    return subprocess.run(
        [launcher, "mod", *args],
        cwd=project,
        check=True,
        stdout=subprocess.PIPE if capture else None,
    ).stdout


def resolve(project, *args):
    command(project, "resolve", *args)
    command(project, "check")


def import_records(project, path, index):
    args = ("--records", str(path.relative_to(project)))
    records = {}
    while True:
        path.write_bytes(encode(records))
        keys = json.loads(command(project, "requests", *args, capture=True))
        new = {k: index[k] for k in keys if k not in records and k in index}
        if not new:
            break
        records.update(new)
    resolve(project, *args)


def refresh(project, changes, records=None):
    project = project.resolve()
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
            )
        }
        try:
            # Buck2 reads the cell table before it starts the resolver.
            for path, data in changes.items():
                replace(path, data)
            if records is None:
                resolve(project)
            else:
                import_records(project, candidate, records)
        except BaseException:
            for path, data in previous.items():
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    replace(path, data)
            raise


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
        raise ValueError("supply --registry URL to import exact records")
    digest, records = discover(base, snapshot)
    refresh(project, {}, records)
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--registry", help="import records from a trusted registry URL")
    parser.add_argument(
        "--snapshot", help="select a SHA-256 digest instead of latest.json"
    )
    parser.add_argument(
        "--resolver-commit", help="update only the resolver to a full Git commit"
    )
    args = parser.parse_args()
    if not (args.registry or args.resolver_commit):
        parser.error("select --registry or --resolver-commit")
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
        subprocess.CalledProcessError,
    ) as exc:
        parser.error(str(exc))
    if digest:
        print(digest)
