"""Publish the checked-out GitHub release through the Buckmod registry API."""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from registry.metadata import project_manifests
from registry.protocol import digest, encode, token
from registry.publish import checkout, pack
from registry.transport import USER_AGENT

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
    if "MODULE.bzl" not in files:
        raise ValueError("missing MODULE.bzl")
    data = pack(files)
    sha = digest(data)
    index = {key: {"url": f"{ORIGIN}/modules/{package}/{sha}.tar.gz", "sha256": sha}}
    project_manifests(index, {key: files})
    entry = index[key]
    entry.pop("url")
    return data, entry


class Client:
    def __init__(self, origin, credential):
        self.origin = origin
        self.credential = credential

    def request(self, path, body, method="POST"):
        headers = {
            "Authorization": "Bearer " + self.credential(),
            "Content-Type": "application/gzip"
            if method == "PUT"
            else "application/json",
        }
        request = Request(
            self.origin + "/v1/" + path, data=body, method=method, headers=headers
        )
        for attempt in range(4):
            try:
                with http.open(request, timeout=330) as response:
                    return json.load(response) if method == "POST" else None
            except HTTPError as error:
                if error.code == 412 and method == "PUT":
                    return
                if error.code in (412, 429) and attempt < 3:
                    time.sleep(2**attempt)
                    continue
                detail = error.read(1024).decode(errors="replace")
                raise ValueError(
                    f"{method} {path} failed ({error.code}): {detail}"
                ) from error

    def publish(self, package, version, data, entry):
        sha = digest(data)
        key = f"modules/{package}/{sha}.tar.gz"
        self.request("objects/" + key, data, "PUT")
        with http.open(self.origin + "/" + key, timeout=90) as response:
            if hashlib.file_digest(response, "sha256").hexdigest() != sha:
                raise ValueError("public archive digest mismatch")
        return self.request(f"publish/{package}/{version}", encode(entry))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["publish", "withdraw", "restore"])
    parser.add_argument("--version")
    parser.add_argument("--reason", default="")
    args = parser.parse_args()
    package = os.environ["GITHUB_REPOSITORY"].lower()
    client = Client(ORIGIN, actions_token)
    if args.operation == "publish":
        ref = os.environ["GITHUB_REF"]
        if not ref.startswith("refs/tags/v") or args.version:
            parser.error("publish from a v<version> tag")
        version = token(ref.removeprefix("refs/tags/v"))
        data, entry = prepare(Path.cwd(), package, version, os.environ["GITHUB_SHA"])
        result = client.publish(package, version, data, entry)
    else:
        if not args.version or not args.reason.strip():
            parser.error("provide --version and --reason")
        result = client.request(
            f"{args.operation}/{package}/{token(args.version)}",
            encode({"reason": args.reason}),
        )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
