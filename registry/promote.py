"""Verify immutable objects through the public endpoint before promotion."""

import io
import json
import re
import tarfile

from registry.protocol import (
    digest,
    encode,
    endpoint,
    load,
    pointer,
    snapshot_digest,
    snapshot_key,
    unique,
)
from registry.publish import check_releases
from registry.transport import open_registry


def promote(bucket, base, directory, rollback=""):
    """Verify the referenced objects on the consumer route before moving discovery."""
    base = endpoint(base)

    def immutable(key, sha):
        before = bucket.read(key)
        if before is None:
            if rollback:
                raise ValueError(f"missing rollback object {key}")
            data = (directory / key).read_bytes()
            if digest(data) != sha:
                raise ValueError(f"local digest mismatch for {key}")
            bucket.write(key, data, True)
        elif digest(before) != sha:
            raise ValueError(f"immutable object differs at {key}")
        with open_registry(f"{base}/{key}", timeout=90) as response:
            data = response.read()
        if digest(data) != sha:
            raise ValueError(f"public digest mismatch for {key}")
        return data

    if rollback:
        sha = rollback
    else:
        sha = snapshot_digest(load(directory / "latest.json"))

    previous_tip = bucket.read("latest.json")
    previous = bucket.read("history.json")
    if previous_tip and not previous:
        raise ValueError("published history is missing")
    history = json.loads(previous or b"{}", object_pairs_hook=unique)
    key = snapshot_key(sha)
    data = bucket.read(key) if rollback else (directory / key).read_bytes()
    if data is None or digest(data) != sha:
        raise ValueError("invalid snapshot")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        index = json.load(tar.extractfile("index.json"), object_pairs_hook=unique)
    if rollback and not index.keys() <= history.keys():
        raise ValueError("rollback references unpublished versions")
    check_releases(history, index)
    for name, entry in sorted(index.items()):
        if "artifacts" in entry:
            continue
        package = name.split("@")[0]
        if not re.fullmatch(
            r"(?:[a-z0-9][a-z0-9-]*/)?[a-zA-Z0-9_][a-zA-Z0-9_.+-]*", package
        ):
            raise ValueError("unexpected package name")
        checksum = entry["sha256"]
        if not re.fullmatch("[a-f0-9]{64}", checksum):
            raise ValueError("invalid package digest")
        obj = f"modules/{package}/{checksum}.tar.gz"
        if entry["url"] == f"{base}/{obj}":
            immutable(obj, checksum)
        elif entry["url"].startswith(base + "/modules/") or (
            not rollback and (directory / obj).exists()
        ):
            raise ValueError(f"unexpected archive origin or path for {name}")
    immutable(key, sha)
    # The release job serializes writers. Rollbacks never discard reserved versions.
    ledger = encode(history | index)
    bucket.write("history.json", ledger, False)
    if bucket.read("history.json") != ledger:
        raise ValueError("failed to verify published history")
    bucket.write("latest.json", encode(pointer(sha)), False)
    return sha
