"""Publish the checked-out GitHub release through the Buckmod registry API."""

import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from registry import digest, encode, load, token
from registry.archive import checkout, pack
from registry.metadata import read_package, validate_key

USER_AGENT = "Buckmod/1 (registry client)"
ORIGIN = "https://registry.buckmod.dev"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


http = build_opener(NoRedirect)
http.addheaders = [("User-Agent", USER_AGENT)]


def actions_token():
    request = Request(
        os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=buckmod-registry",
        headers={
            "Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
        },
    )
    with http.open(request, timeout=30) as response:
        return json.load(response)["value"]


def prepare(repo, package, version, commit):
    """Project the release manifest from the same committed tree as the archive."""
    files = checkout(repo.parent, {"repo": repo.name, "commit": commit})
    return prepare_files(files, package, version)


def prepare_files(files, package, version):
    owner, _, name = package.partition("/")
    key = f"{token(owner)}/{token(name)}@{token(version)}"
    entry, _ = read_package(key, files)
    data = pack(files)
    return data, entry | {"sha256": digest(data)}


def release_files(manifest, repository, version, origin):
    """Check the entire ordered set before publishing any public object."""
    doc = load(manifest)
    if not isinstance(doc, dict) or doc.keys() != {"origin", "version", "packages"}:
        raise ValueError(
            "expected origin, version and packages in the release manifest"
        )
    if doc["origin"] != origin or doc["version"] != version:
        raise ValueError("release manifest must match the registry and tag")
    members = doc["packages"]
    if not isinstance(members, list) or not 1 <= len(members) <= 256:
        raise ValueError("expected 1 to 256 packages")
    root = manifest.resolve().parent
    archives = {}
    total = 0
    for item in members:
        if not isinstance(item, dict) or item.keys() != {"package", "sha256"}:
            raise ValueError("expected package and sha256")
        name, sha = item["package"], item["sha256"]
        if (
            not isinstance(name, str)
            or not isinstance(sha, str)
            or not re.fullmatch(r"[a-f0-9]{64}", sha)
        ):
            raise ValueError("invalid package name or digest")
        validate_key(f"{name}@{version}")
        check_repository(repository, name)
        if name in archives:
            raise ValueError(f"duplicate package {name}")
        path = root / "modules" / name / (sha + ".tar.gz")
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"expected a regular archive for {name}")
        total += path.stat().st_size
        if total > 64 << 20:
            raise ValueError("release archives exceed 64 MiB")
        data = path.read_bytes()
        if digest(data) != sha:
            raise ValueError(f"archive digest mismatch for {name}")
        archives[name] = data
    return members, archives


def check_repository(repository, name):
    if name != repository and not re.fullmatch(
        re.escape(repository) + r"\.[a-z0-9_][a-z0-9_-]*", name
    ):
        raise ValueError(f"{name} is outside repository {repository}")


class Client:
    def __init__(self, origin, credential):
        self.origin = origin
        self.credential = credential
        self._expires = 0

    def request(self, path, body=None, method="POST"):
        public = method == "GET"
        url = self.origin + ("/" if public else "/v1/") + path
        for attempt in range(4):
            headers = {}
            if not public:
                if time.monotonic() >= self._expires:
                    self._token = self.credential()
                    self._expires = time.monotonic() + 120
                headers["Authorization"] = "Bearer " + self._token
                headers["Content-Type"] = (
                    "application/gzip" if method == "PUT" else "application/json"
                )
            try:
                with http.open(
                    Request(url, data=body, method=method, headers=headers), timeout=330
                ) as response:
                    if public:
                        return hashlib.file_digest(response, "sha256").hexdigest()
                    return json.load(response) if method == "POST" else None
            except HTTPError as error:
                with error:
                    if error.code == 412 and method == "PUT":
                        return None
                    if error.code in (412, 429) and attempt < 3:
                        retry = error.headers.get("Retry-After", "")
                        delay = min(60, int(retry)) if retry.isdecimal() else 0
                        time.sleep(max(2**attempt, delay))
                        continue
                    detail = error.read(1024).decode(errors="replace")
                    raise ValueError(
                        f"{method} {path} failed ({error.code}): {detail}"
                    ) from error

    def upload(self, package, data):
        sha = digest(data)
        key = f"modules/{package}/{sha}.tar.gz"
        self.request("objects/" + key, data, "PUT")
        if self.request(key, method="GET") != sha:
            raise ValueError(f"public archive digest mismatch for {package}")

    def publish(self, package, version, data, entry):
        self.upload(package, data)
        return self.request(f"publish/{package}/{version}", encode(entry))

    def publish_set(self, repository, version, manifest):
        members, archives = release_files(manifest, repository, version, self.origin)
        payload = json.dumps({"packages": members}, separators=(",", ":")).encode()
        # Leave headroom under the registry's 20 writes per 10 seconds.
        for name, data in archives.items():
            start = time.monotonic()
            self.upload(name, data)
            time.sleep(max(0, 0.55 - (time.monotonic() - start)))
        return self.request("publish-set", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["publish", "withdraw", "restore"])
    parser.add_argument("--version")
    parser.add_argument(
        "--manifest", help="Ordered release set generated beside modules/"
    )
    parser.add_argument(
        "--package", help="Qualified package name for withdrawal or restoration"
    )
    parser.add_argument("--reason", default="")
    args = parser.parse_args()
    package = os.environ["GITHUB_REPOSITORY"].lower()
    client = Client(ORIGIN, actions_token)
    if args.operation == "publish":
        ref = os.environ["GITHUB_REF"]
        if not ref.startswith("refs/tags/v") or args.version or args.package:
            parser.error("publish from a v<version> tag")
        version = token(ref.removeprefix("refs/tags/v"))
        if args.manifest:
            result = client.publish_set(package, version, Path(args.manifest))
        else:
            data, entry = prepare(
                Path.cwd(), package, version, os.environ["GITHUB_SHA"]
            )
            result = client.publish(package, version, data, entry)
    else:
        if args.manifest:
            parser.error("a release manifest is only valid for publication")
        if args.package:
            check_repository(package, args.package)
            package = args.package
        if not args.version or not args.reason.strip():
            parser.error("provide --version and --reason")
        result = client.request(
            f"{args.operation}/{package}/{token(args.version)}",
            encode({"reason": args.reason}),
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
