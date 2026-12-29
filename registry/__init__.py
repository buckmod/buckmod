"""Shared data formats for package archives and registry records."""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
