"""Exercise the Git mirrors used by registry compatibility tests."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from registry import encode
from registry.fetch_pins import fetch


class FetchPins(unittest.TestCase):
    def test_manifest_version_is_independent_of_git_tags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "lib.git"
            subprocess.run(["git", "init", "-q", repo], check=True)
            git = [
                "git",
                "-C",
                repo,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.org",
            ]
            subprocess.run(
                [*git, "commit", "-qm", "Pinned", "--allow-empty"], check=True
            )
            revision = subprocess.check_output(
                [*git, "rev-parse", "HEAD"], text=True
            ).strip()
            subprocess.run(
                [*git, "commit", "-qm", "Newer", "--allow-empty"], check=True
            )
            metadata = root / "modules/owner/lib/0.2.0/metadata.json"
            metadata.parent.mkdir(parents=True)
            metadata.write_bytes(
                encode(
                    {
                        "manifest": True,
                        "source": {"repo": "lib", "commit": revision},
                    }
                )
            )
            fetch(root, root / "pins", root.as_uri())
            refs = subprocess.check_output(
                ["git", "-C", root / "pins/lib", "rev-list", "--all"], text=True
            )
            self.assertEqual(refs.splitlines(), [revision])
