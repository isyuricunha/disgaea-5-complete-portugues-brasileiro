"""Simulated GitHub requests for release publication and retries."""

import io
import json
from pathlib import Path
import sys
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from release import ASSET, GitHub, PRESERVED, checkpoint_status, publish
from package import fingerprint
from talk import digest

ROOT = "https://api.github.com/repos/test/game"
FIRST = "a" * 40
SECOND = "b" * 40


def patches(text):
    return {"talk": {"source": "original", "edits": {"talk-1": text}}, "skit": {"source": "original", "edits": {"skit-1": "fixture"}},
            "database": {"source": "original", "edits": {"db-1": "fixture"}}}


class MockGitHub:
    def __init__(self):
        self.calls = []
        self.releases = []
        self.tags = {}
        self.assets = {}
        self.uploads = {}

    def __call__(self, request, timeout):
        self.calls.append((request.method, request.full_url))
        url = urlsplit(request.full_url)
        path = url.path.removeprefix("/repos/test/game")
        method = request.method
        data = None if request.data is None else (
            request.data if url.netloc == "uploads.github.com" else json.loads(request.data)
        )
        result = None
        if path == "" and method == "GET":
            result = {"default_branch": "main"}
        elif path == "/releases" and method == "GET":
            result = self.releases
        elif path == "/releases" and method == "POST":
            number = len(self.releases) + 1
            result = dict(data, id=number, upload_url=f"https://uploads.github.com/repos/test/game/releases/{number}/assets{{?name,label}}")
            self.releases.append(result)
            self.assets[number] = []
        elif path.startswith("/git/ref/tags/"):
            tag = path.rsplit("/", 1)[1]
            if tag in self.tags:
                result = {"object": {"type": "commit", "sha": self.tags[tag]}}
        elif path.startswith("/releases/"):
            number = int(path.split("/")[2])
            if method == "GET" and path.endswith("/assets"):
                result = self.assets[number]
            elif method == "POST" and path.endswith("/assets"):
                result = {"name": ASSET, "digest": "sha256:" + digest(data), "size": len(data), "state": "uploaded"}
                self.assets[number].append(result)
                self.uploads[number] = data
            elif method == "PATCH":
                result = self.releases[number - 1]
                result.update(data)
                self.tags[result["tag_name"]] = result["target_commitish"]
        if result is None:
            raise HTTPError(request.full_url, 404, "fixture", {}, io.BytesIO())
        return io.BytesIO(json.dumps(result).encode())


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.server = MockGitHub()
        self.api = GitHub("test/game", "fixture", opener=self.server)
        self.previous = {}

    def run_publish(self, commit, payload, text, current=lambda: True):
        return publish(self.api, commit, payload, patches(text), self.previous.__getitem__,
                       lambda old, new: (old, new) in {(FIRST, FIRST), (FIRST, SECOND), (SECOND, SECOND)}, current)

    def test_create_retry_and_increment(self):
        self.assertEqual(self.api.request("GET", ""), {"default_branch": "main"})
        self.assertEqual(self.run_publish(FIRST, b"first", "one"), "v1.0.0")
        self.previous["v1.0.0"] = (patches("one"), b"first", None)
        self.assertEqual(self.run_publish(FIRST, b"first", "one"), "v1.0.0")
        self.assertEqual(self.run_publish(SECOND, b"second", "two"), "v1.0.1")
        self.assertEqual(len(self.server.releases), 2)
        self.assertIn("1 revisados", self.server.releases[1]["body"])
        self.assertIn(("GET", ROOT), self.server.calls)
        self.assertIn(("GET", f"{ROOT}/git/ref/tags/v1.0.0"), self.server.calls)
        self.assertEqual(self.server.uploads, {1: b"first", 2: b"second"})

    def test_stale_run_stops_and_resumes_existing_draft(self):
        results = iter((True, False))
        with self.assertRaisesRegex(ValueError, "avançou"):
            self.run_publish(FIRST, b"first", "one", lambda: next(results))
        self.assertTrue(self.server.releases[0]["draft"])
        self.assertEqual(self.run_publish(FIRST, b"first", "one"), "v1.0.0")
        self.assertFalse(self.server.releases[0]["draft"])
        upload_calls = [url for method, url in self.server.calls if method == "POST" and "uploads" in url]
        self.assertEqual(len(upload_calls), 1)

    def test_checkpoint_coverage_gate(self):
        entries = {"a": "fixture", "b": "fixture"}
        expected = {"resources": {"talk": {"source": "original", "entries": 2,
                                            "membership": fingerprint(entries)}}}
        approved, pending = checkpoint_status(expected, lambda _: {"source": "original", "entries": {"a": "fixture"}})
        self.assertEqual(approved, {})
        self.assertEqual(pending, {"talk": 1})
        approved, pending = checkpoint_status(expected, lambda _: {"source": "original", "entries": entries})
        self.assertEqual(len(approved), 1)
        self.assertEqual(pending, {})
        with self.assertRaisesRegex(ValueError, "IDs divergente"):
            checkpoint_status(expected, lambda _: {"source": "original", "entries": {"a": "fixture", "c": "fixture"}})

    def test_character_picker_rows_do_not_count_as_untranslated(self):
        ids = PRESERVED["database"]
        entries = {"translated": "fixture"}
        inventory = {"resources": {"database": {"source": "original", "entries": len(ids) + 1,
                                                  "membership": fingerprint(ids | entries.keys())}}}
        ready, pending = checkpoint_status(inventory, lambda _: {"source": "original", "entries": entries})
        self.assertFalse(pending)
        self.assertIn("database", ready)
        with self.assertRaisesRegex(ValueError, "inventário"):
            checkpoint_status(inventory, lambda _: {"source": "original", "entries": {next(iter(ids)): "changed"}})


if __name__ == "__main__":
    unittest.main()
