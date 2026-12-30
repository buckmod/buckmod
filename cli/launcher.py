"""Generate a DotSlash launcher from the complete set of CLI release archives."""

import hashlib
import json
import sys
import tarfile
from pathlib import Path

TARGETS = {
    "linux-x86_64": "x86_64-unknown-linux-musl",
    "linux-aarch64": "aarch64-unknown-linux-musl",
    "macos-aarch64": "aarch64-apple-darwin",
}


def launcher(repository: str, tag: str) -> str:
    base = f"https://github.com/{repository}/releases/download/{tag}"
    platforms = {}
    for platform, target in TARGETS.items():
        path = Path(f"buckmod-{target}.tar.gz")
        with tarfile.open(path, "r:gz") as archive:
            binary = archive.getmember("buckmod")
            if not binary.isfile() or not binary.mode & 0o111 or binary.size == 0:
                raise ValueError(f"Expected an executable buckmod in {path}")
        platforms[platform] = {
            "size": path.stat().st_size,
            "hash": "sha256",
            "digest": hashlib.sha256(path.read_bytes()).hexdigest(),
            "format": "tar.gz",
            "path": "buckmod",
            "providers": [{"url": f"{base}/{path.name}"}],
        }
    data = {"name": "buckmod", "platforms": platforms}
    return "#!/usr/bin/env dotslash\n\n" + json.dumps(data, indent=2) + "\n"


if __name__ == "__main__":
    output = Path("buckmod")
    output.write_text(launcher(*sys.argv[1:]))
    output.chmod(0o755)
