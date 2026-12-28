"""Content-addressed snapshots shared by registry clients and publishers."""

import hashlib
import json
import re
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


def config(base, sha):
    base = endpoint(base)
    return (
        f"[buckmod]\nregistry = {base}\n\n"
        "[cells]\nregistry = .buckmod/registry\n\n"
        "[external_cells]\nregistry = archive\n\n"
        "[external_cell_registry]\n"
        f"url = {base}/{snapshot_key(sha)}\nsha256 = {sha}\n"
    )


def discover(base, snapshot=None):
    """An explicit snapshot bypasses the mutable discovery document."""
    base = endpoint(base)
    if snapshot is None:
        with open_registry(base + "/latest.json", timeout=60) as response:
            snapshot = snapshot_digest(json.load(response, object_pairs_hook=unique))
    with open_registry(f"{base}/{snapshot_key(snapshot)}", timeout=60) as response:
        if hashlib.file_digest(response, "sha256").hexdigest() != snapshot:
            raise ValueError("snapshot digest mismatch")
    return snapshot, config(base, snapshot).encode()
