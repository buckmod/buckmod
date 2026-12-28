"""Create a C++ workspace or update one independent bootstrap pin."""

import argparse
import configparser
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from registry.protocol import ROOT, discover, load, token


def resolve(project):
    subprocess.run(["./buck2", "mod", "resolve"], cwd=project, check=True)
    if (project / "buck/sync-commands").is_file():
        subprocess.run(["./buck/sync-commands"], cwd=project, check=True)
    subprocess.run(["./buck2", "mod", "check"], cwd=project, check=True)


def refresh(project, name, settings):
    directory = project / ".buckconfig.d"
    with tempfile.TemporaryDirectory(dir=project) as tmp:
        stage = Path(tmp)
        candidate = stage / name
        candidate.write_bytes(settings)
        previous = {
            path: path.read_bytes() if path.exists() else None
            for path in (
                directory / name,
                directory / "modules.lock",
                directory / "buckmod-commands",
            )
        }
        try:
            # Buck2 reads the cell table before it starts the resolver.
            os.replace(candidate, directory / name)
            resolve(project)
        except BaseException:
            for path, data in previous.items():
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    candidate.write_bytes(data)
                    os.replace(candidate, path)
            raise


def git_origin(repo):
    return f"https://github.com/buckmod/{token(repo)}.git"


def revision(commit):
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("expected a full Git commit")
    return commit


def resolver_settings(commit, registry):
    if commit is None:
        commit = subprocess.check_output(
            ["git", "-C", ROOT, "rev-parse", "--verify", "HEAD"], text=True
        ).strip()
    mapping = "root,registry" if registry else "root"
    return (
        "[external_cells]\nbuckmod = git\n\n"
        f"[cell_mappings]\nbuckmod = {mapping}\n\n"
        "[external_cell_buckmod]\n"
        f"git_origin = {git_origin('buckmod')}\ncommit_hash = {revision(commit)}\n"
    ).encode()


def git_manifest():
    commits = load(ROOT / "templates/git.json")

    def pin(package):
        return f'git("{git_origin(package)}", commit = "{revision(commits[package])}")'

    return f"""load("//buck:commands.bzl", "COMMANDS")
load("@buckmod//:defs.bzl", "git", "module", "toolchain")

manifest = module(
    "demo",
    commands = COMMANDS,
    platform = ["prelude", "toolchains"],
    deps = {{"rules_cppm": {pin("rules_cppm")}}},
    dev_deps = {{"cpp_devtools": {pin("cpp_devtools")}}},
    toolchains = [toolchain("rules_cpp_toolchain", {pin("rules_cpp_toolchain")})],
)
"""


def bootstrap(
    project, base=None, snapshot=None, update=False, resolver_commit=None, *, git=False
):
    if update:
        if git:
            raise ValueError("--git selects the dependency source for a new project")
        cfg = project / ".buckconfig.d"
        if not (project / "MODULE.bzl").is_file() or not (cfg / "buckmod").is_file():
            raise ValueError("expected a workspace with a Buckmod resolver pin")
        registry = cfg / "registry"
        if resolver_commit is not None:
            if base is not None or snapshot is not None:
                raise ValueError("update the resolver and registry separately")
            refresh(
                project,
                "buckmod",
                resolver_settings(resolver_commit, registry.is_file()),
            )
            return None
        if not registry.is_file():
            raise ValueError("expected a registry-backed project")
        if base is None:
            current = configparser.ConfigParser(interpolation=None)
            current.read(registry)
            base = current["buckmod"]["registry"]
        digest, settings = discover(base, snapshot)
        refresh(project, "registry", settings)
        return digest

    if project.exists() or project.is_symlink():
        raise FileExistsError(project)
    if base is None and snapshot is not None:
        raise ValueError("--snapshot requires --registry")
    resolver = resolver_settings(resolver_commit, base is not None)
    digest, settings = discover(base, snapshot) if base is not None else (None, None)
    project.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=project.parent) as tmp:
        work = Path(tmp) / "workspace"
        shutil.copytree(
            ROOT / "templates/cpp",
            work,
            ignore=shutil.ignore_patterns(
                "buck-out",
                ".buckconfig.local",
                ".buckconfig.d",
                ".buckmod",
                ".buck2-commands",
            ),
        )
        directory = work / ".buckconfig.d"
        directory.mkdir()
        (directory / "buckmod").write_bytes(resolver)
        if settings is None or git:
            (work / "MODULE.bzl").write_text(git_manifest())
            (work / "versions.json").unlink()
        if settings is not None:
            (directory / "registry").write_bytes(settings)
        try:
            resolve(work)
        finally:
            subprocess.run(
                ["./buck2", "kill"], cwd=work, capture_output=True, check=False
            )
        shutil.copytree(
            work, project, ignore=shutil.ignore_patterns("buck-out", ".buck2-commands")
        )
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument(
        "--git",
        action="store_true",
        help="pin starter packages to Git even when using --registry",
    )
    parser.add_argument("--registry", help="static registry base URL")
    parser.add_argument(
        "--snapshot", help="select a SHA-256 digest instead of latest.json"
    )
    parser.add_argument(
        "--resolver-commit",
        help="full Buckmod Git commit (default for new projects: checkout HEAD)",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="refresh the registry, or only the resolver with --resolver-commit",
    )
    args = parser.parse_args()
    try:
        digest = bootstrap(
            args.project,
            args.registry,
            args.snapshot,
            args.update,
            args.resolver_commit,
            git=args.git,
        )
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    if digest:
        print(digest)
