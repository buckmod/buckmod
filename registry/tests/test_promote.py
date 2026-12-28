"""Exercise publication and rollback through a real HTTP reader."""

import json
import shutil
from pathlib import Path

import test_registry

from registry.promote import promote


class Store:
    def __init__(self, directory):
        self.path = directory
        self.fail = None

    def read(self, key):
        path = self.path / key
        return path.read_bytes() if path.exists() else None

    def write(self, key, content, immutable):
        if self.fail and key.startswith(self.fail):
            raise OSError("interrupted upload")
        path = self.path / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


class Promotion(test_registry.Workspace):
    def test_promotion(self):
        self.serve()
        store = Store(self.dist)
        self.dist = self.work / "staged"
        initial = self.publish()
        with self.assertRaisesRegex(ValueError, "archive origin"):
            promote(store, self.origin + "/wrong-prefix", self.dist)
        self.assertIsNone(store.read("latest.json"))
        release = promote(store, self.origin, self.dist)
        self.assertEqual(release, initial["sha256"])
        self.assertEqual(json.loads(store.read("latest.json")), initial)
        candidate = self.work / "alternate"
        shutil.copytree(test_registry.DATA / "modules", candidate / "modules")
        next_pins = self.publish(candidate)
        store.fail = "snapshots/"
        with self.assertRaisesRegex(OSError, "interrupted"):
            promote(store, self.origin, self.dist)
        self.assertEqual(json.loads(store.read("latest.json")), initial)
        store.fail = None
        promote(store, self.origin, self.dist)
        self.assertEqual(json.loads(store.read("latest.json")), next_pins)
        with self.assertRaisesRegex(ValueError, "invalid snapshot"):
            promote(store, self.origin, Path("/unused"), "0" * 64)
        self.assertEqual(json.loads(store.read("latest.json")), next_pins)
        promote(store, self.origin, Path("/unused"), release)
        self.assertEqual(json.loads(store.read("latest.json")), initial)
        self.assertIn("clang@23.1.8-1", json.loads(store.read("history.json")))
