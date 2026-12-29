"""Build reproducible module archives from pinned Git trees."""

import io
import re
import subprocess
import tarfile

from registry import token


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
    # Use the same encoder on publisher and mirror hosts. Python builds may
    # link different zlib implementations and emit different gzip headers.
    return subprocess.check_output(["gzip", "-n", "-9", "-c"], input=buf.getvalue())
