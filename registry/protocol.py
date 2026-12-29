"""Content-addressed snapshots shared by registry clients and publishers."""

import gzip
import hashlib
import io
import json
import re
import tarfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit

from registry.transport import open_registry

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "buckmod.registry/v1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate registry key {key}")
        result[key] = value
    return result


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def token(value):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.+-]*", value):
        raise ValueError(f"invalid name or version {value!r}")
    return value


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


def snapshot_key(sha):
    if not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{64}", sha):
        raise ValueError("expected a SHA-256 snapshot digest")
    return f"snapshots/{sha}.tar.gz"


def pointer(sha):
    snapshot_key(sha)
    return {"schema": SCHEMA, "sha256": sha}


def snapshot_digest(record):
    if (
        not isinstance(record, dict)
        or record.keys() != {"schema", "sha256"}
        or record["schema"] != SCHEMA
    ):
        raise ValueError(f"expected a {SCHEMA} snapshot pointer")
    snapshot_key(record["sha256"])
    return record["sha256"]


_MAX_INDEX = 64 << 20


def unpack_index(data):
    """Read a bounded index in memory. Never extract archive paths."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            raw = stream.read(_MAX_INDEX + 1)
        if len(raw) > _MAX_INDEX:
            raise ValueError("registry index exceeds 64 MiB")
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
            item = archive.next()
            if (
                not item
                or item.name != "index.json"
                or not item.isfile()
                or item.issparse()
                or item.size < 0
                or item.size > _MAX_INDEX
            ):
                raise ValueError("expected one regular index.json")
            index = json.load(archive.extractfile(item), object_pairs_hook=unique)
            if archive.next() or not isinstance(index, dict):
                raise ValueError("expected one index.json containing release records")
            return index
    except (EOFError, tarfile.TarError, gzip.BadGzipFile, zlib.error) as exc:
        raise ValueError("invalid registry archive") from exc


def discover(base, snapshot=None):
    """An explicit snapshot bypasses the mutable discovery document."""
    base = endpoint(base)
    if snapshot is None:
        with open_registry(base + "/latest.json", timeout=60) as response:
            snapshot = snapshot_digest(json.load(response, object_pairs_hook=unique))
    with open_registry(f"{base}/{snapshot_key(snapshot)}", timeout=60) as response:
        data = response.read(_MAX_INDEX + 1)
    if len(data) > _MAX_INDEX or digest(data) != snapshot:
        raise ValueError("snapshot digest mismatch")
    return snapshot, unpack_index(data)
