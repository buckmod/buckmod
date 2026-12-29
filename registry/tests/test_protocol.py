"""Consumer trust boundaries and independent static registries."""

import json

from test_registry import Workspace, sync

from registry.metadata import validate
from registry.protocol import (
    ROOT,
    digest,
    discover,
    encode,
    endpoint,
    pointer,
    snapshot_key,
    unpack_index,
)
from registry.publish import pack, publish


class Protocol(Workspace):
    def test_shared_metadata(self):
        for case in json.loads((ROOT / "tests/metadata.json").read_bytes()):
            with self.subTest(case["name"]):
                if case["valid"]:
                    validate("org/thing@1", case["entry"])
                else:
                    with self.assertRaises(ValueError):
                        validate("org/thing@1", case["entry"])

    def test_record_transport(self):
        for files in (
            {"another.json": (b"{}", False)},
            {"index.json": (b"[]", False)},
            {"index.json": (b'{"a@1":{}, "a@1":{}}', False)},
            {"index.json": (b"{}", False), "other": (b"", False)},
        ):
            with self.subTest(files=files), self.assertRaises(ValueError):
                unpack_index(pack(files))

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
        self.copy_project(self.project, catalog=False)
        cfg = self.project / ".buckconfig.d"
        self.assertFalse((self.project / "versions.json").exists())
        manifest = self.project / "MODULE.bzl"
        manifest.write_text(
            manifest.read_text().replace("deps = {", 'deps = {"company": "1",', 1)
        )
        sync(self.project, base, snapshot=sha)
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

    def test_namespaced_cells(self):
        self.serve()
        self.dist.mkdir()
        data = self.work / "catalog"
        for owner in ["one", "two"]:
            path = data / "modules" / owner / "fmt" / "1" / "metadata.json"
            path.parent.mkdir(parents=True)
            code = f'genrule(name="id", out="owner", cmd="echo {owner} > $OUT", visibility=["PUBLIC"])'
            archive = pack({"BUCK": (code.encode(), False)})
            (self.dist / owner).write_bytes(archive)
            path.write_text(
                json.dumps(
                    {
                        "source": {
                            "url": self.origin + "/" + owner,
                            "sha256": digest(archive),
                        }
                    }
                )
            )
        publish(data, self.sources, self.dist, self.origin)
        self.project = self.work / "consumer"
        self.copy_project(self.project, catalog=False)
        self.addCleanup(self.buck, "kill")
        module = self.project / "MODULE.bzl"
        deps = 'deps = {"a":"one/fmt@1", "b":"two/fmt@1", '
        module.write_text(module.read_text().replace("deps = {", deps, 1))
        config = self.project / ".buckconfig"
        config.write_text(
            config.read_text().replace(
                "target:rules_cppm//...",
                "target:a//...->//buck/config:default target:b//...->//buck/config:default target:rules_cppm//...",
            )
        )
        sync(self.project, self.origin)
        for alias, owner in [("a", "one"), ("b", "two")]:
            out = self.work / owner
            self.buck("build", alias + "//:id", "--out", str(out))
            self.assertEqual(out.read_text().strip(), owner)
        local = self.project / "checkout"
        local.mkdir()
        (local / "MODULE.bzl").write_text(
            'load("@buckmod//:defs.bzl", "module")\nmanifest = module("fmt", version="2")\n'
        )
        (local / ".buckconfig.d").mkdir()
        (local / ".buckconfig.d/modules.lock").write_text(
            '# generated\n# buckmod.package {"schema":"buckmod.package/v1","name":"fmt",'
            '"public":{"version":"2"},"sources":[],"registry":{}}\n'
        )
        (local / "BUCK").write_text(
            'genrule(name="id", out="owner", cmd="echo edited > $OUT", visibility=["PUBLIC"])'
        )
        module.write_text(
            'load("@buckmod//:defs.bzl", "local")\n'
            + module.read_text().replace(
                deps, 'overrides={"one/fmt":local("checkout")}, ' + deps
            )
        )
        self.buck("mod", "resolve")
        self.buck("mod", "check")
        self.buck("build", "a//:id", "--out", str(self.work / "edited"))
        self.assertEqual((self.work / "edited").read_text().strip(), "edited")
