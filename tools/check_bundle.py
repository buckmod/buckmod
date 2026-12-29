"""Verify the Starlark code executed by native mod commands."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def files(root, entries):
    result = {}
    for name in entries:
        path = root / name
        for source in path.rglob("*") if path.is_dir() else [path]:
            if source.suffix in (".bzl", ".bxl"):
                result[source.relative_to(root)] = source.read_bytes()
    return result


def check(binary):
    expected = files(ROOT, json.loads((ROOT / "bundle.json").read_text()))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copyfile(ROOT / ".buckconfig", root / ".buckconfig")
        try:
            subprocess.run(
                [binary, "expand-external-cell", "buckmod"], cwd=root, check=True
            )
            actual = files(root / ".buckmod/buckmod", ["."])
        finally:
            subprocess.run([binary, "kill"], cwd=root, capture_output=True, check=False)
    changed = sorted(
        p for p in expected.keys() | actual.keys() if expected.get(p) != actual.get(p)
    )
    if changed:
        print("Bundled code differs in", *changed, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(check(Path(sys.argv[1]).resolve(strict=True)))
