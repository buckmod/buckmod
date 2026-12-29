"""Import release records into an existing workspace."""

import argparse
import json
import os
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


def bootstrap(project, base=None, snapshot=None):
    project = project.resolve()
    if not (project / "MODULE.bzl").is_file():
        raise ValueError("expected an existing workspace with MODULE.bzl")
    if base is None:
        raise ValueError("supply --registry URL to import exact records")
    digest, records = discover(base, snapshot)
    lock = project / ".buckconfig.d/modules.lock"
    if lock.is_symlink() or lock.parent.is_symlink():
        raise ValueError("expected a regular workspace lock")
    original = lock.read_bytes() if lock.exists() else None
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        candidate = Path(tmp) / "records.json"
        try:
            import_records(project, candidate, records)
        except BaseException:
            if original is None:
                lock.unlink(missing_ok=True)
            else:
                candidate.write_bytes(original)
                os.replace(candidate, lock)
            raise
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument(
        "--registry", required=True, help="import records from a trusted registry URL"
    )
    parser.add_argument(
        "--snapshot", help="select a SHA-256 digest instead of latest.json"
    )
    args = parser.parse_args()
    try:
        digest = bootstrap(args.project, args.registry, args.snapshot)
    except (
        OSError,
        ValueError,
        KeyError,
        subprocess.CalledProcessError,
    ) as exc:
        parser.error(str(exc))
    if digest:
        print(digest)
