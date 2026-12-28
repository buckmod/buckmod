"""Consumer trust boundaries and independent static registries."""

import json
from unittest.mock import patch

from test_registry import Workspace

from registry.protocol import digest, discover, encode, endpoint, pointer, snapshot_key
from registry.publish import pack, publish
from tools.bootstrap import bootstrap


class Protocol(Workspace):
    def test_discovery(self):
        _, requests = self.serve()
        self.dist.mkdir()
        tip = self.dist / "latest.json"
        for invalid in (
            {"schema": "unknown", "sha256": "0" * 64},
            pointer("0" * 64) | {"buckmod": {"url": "https://example.org"}},
            {"sha256": "0" * 64},
            {"schema": "buckmod.registry/v1", "sha256": "../invalid"},
        ):
            tip.write_bytes(encode(invalid))
            with self.assertRaises(ValueError):
                discover(self.origin)
        tip.write_text('{"sha256":"a","sha256":"b"}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            discover(self.origin)
        self.assertEqual(set(requests), {"/latest.json"})
        for bad in [
            "http://remote.example",
            "file:///tmp/test",
            "https://example.org/a#b",
            "https://host\n[commands]",
            "https://user:password@host",
        ]:
            with self.assertRaises(ValueError):
                endpoint(bad)

    def test_private_registry(self):
        _, requests = self.serve()
        self.dist.mkdir()
        archive = pack(
            {
                "BUCK": (
                    b'genrule(name="internal", out="hello", cmd="echo company > $OUT", visibility=["PUBLIC"])',
                    False,
                )
            }
        )
        (self.dist / "company.tar.gz").write_bytes(archive)
        data = self.work / "data"
        record = data / "modules/company/1/metadata.json"
        record.parent.mkdir(parents=True)
        record.write_text(
            json.dumps(
                {
                    "source": {
                        "url": self.origin + "/company.tar.gz",
                        "sha256": digest(archive),
                    }
                }
            )
        )
        base = self.origin + "/acme"
        release = publish(data, self.work / "no-sources", self.dist / "acme", base)
        sha = release["sha256"]
        self.assertEqual(discover(base + "/")[0], sha)
        self.assertEqual(requests, ["/acme/latest.json", "/acme/" + snapshot_key(sha)])
        self.project = self.work / "consumer"
        self.addCleanup(self.buck, "kill")
        bootstrap(self.project, base, snapshot=sha, git=True)
        cfg = self.project / ".buckconfig.d"
        self.assertFalse((self.project / "versions.json").exists())
        manifest = self.project / "MODULE.bzl"
        manifest.write_text(
            manifest.read_text().replace(
                'deps = {"rules_cppm"', 'deps = {"company": "1", "rules_cppm"'
            )
        )
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        lock = (cfg / "modules.lock").read_text()
        self.assertIn(self.origin + "/company.tar.gz", lock)
        self.assertIn("rules_cppm = git.", lock)
        self.assertNotIn("/company.tar.gz", requests)
        output = self.work / "hello"
        self.buck("build", "company//:internal", "--out", str(output))
        self.assertIn("/company.tar.gz", requests)
        self.assertEqual(output.read_text().strip(), "company")
        self.buck("run", "//app:app")

    def test_git_template_is_self_contained(self):
        with patch("tools.bootstrap.resolve") as resolve:
            project = self.work / "git"
            bootstrap(project, resolver_commit="a" * 40)
        resolve.assert_called_once()
        self.assertFalse((project / ".buckconfig.d/registry").exists())
        self.assertIn("a" * 40, (project / ".buckconfig.d/buckmod").read_text())
