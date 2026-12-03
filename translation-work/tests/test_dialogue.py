"""Exercise the dialogue adapter without requiring the game installation."""

import json
import struct
import tempfile
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inspect_native import ENCODE
from talk import Talk, digest
from sync_dialogue import reconcile
from toolkit import (apply_patch, apply_translations, build_dialogue_patch, export_rows, new_output,
                     plan_dialogue_update, read_workspace, refresh_dialogue, serialize)


def fixture():
    first = b"\x05\x34\x12\x06\x02\0\0\0xoriginal\0\0yfixture <cX>A</c>\0\0zreference\0\0\xff"
    second = b"ysentinel\0\0\xff"
    table = struct.pack("<II", 2, 2)
    for offset, scene in ((0, 101), (len(first), 202)):
        table += struct.pack("<II24H", offset, scene, *([0] * 24))
    return (table + first + second).translate(ENCODE)


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.source = Talk(fixture())
        self.identifier = next(iter(self.source.lines))

    def test_round_trip_and_context(self):
        self.assertEqual(self.source.original, self.source.rebuild({}))
        entry = self.source.lines[self.identifier]
        self.assertEqual(entry.context["speaker_id"], 0x1234)
        self.assertEqual(entry.context["voice_id"], 2)
        self.assertEqual(entry.translations["fr"], "reference")

    def test_patch_longer_text_and_digest(self):
        edits = {self.identifier: "synthetic ã ç <cX>long payload</c>"}
        result = self.source.rebuild(edits)
        patch = dict(format=1, path="Data/Script/talk.dat", source=digest(self.source.original),
                     result=digest(result), edits=edits)
        self.assertEqual(apply_patch(self.source, patch), result)
        reconstructed = Talk(result)
        self.assertEqual(tuple(self.source.lines), tuple(reconstructed.lines))
        self.assertEqual(reconstructed.lines[self.identifier].translations["en"], edits[self.identifier])
        other = next(key for key in self.source.lines if key != self.identifier)
        self.assertEqual(reconstructed.lines[other].translations, self.source.lines[other].translations)
        for field in ("source", "result"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                apply_patch(self.source, dict(patch, **{field: "invalid"}))

    def test_rejects_malformed_dialogue(self):
        with self.assertRaises(ValueError):
            Talk(fixture()[:-4])
        with self.assertRaises(ValueError):
            self.source.rebuild({self.identifier: "broken markup"})

    def test_output_guard_and_pending_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory).resolve()
            with self.assertRaises(ValueError):
                new_output(temp / "protected", temp)
            batches = temp / "batches"
            export_rows(self.source, batches)
            rows = (batches / "batch-0001.jsonl").read_bytes()
            self.assertEqual(rows.count(b'"ptbr":null'), 2)
            self.assertNotIn(b"\r", rows)

    def test_workspace_completion_and_source_integrity(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspace"
            export_rows(self.source, workspace)
            batch = workspace / "batch-0001.jsonl"
            originals = batch.read_text(encoding="utf-8")
            self.assertEqual(read_workspace(self.source, workspace), {})
            with self.assertRaisesRegex(ValueError, "todos os registros"):
                build_dialogue_patch(self.source, {})
            rows = [json.loads(line) for line in originals.splitlines()]
            edits = {}
            for row in rows:
                row["status"] = "approved"
                row["ptbr"] = "synthetic prefix " + row["source"]
                edits[row["id"]] = row["ptbr"]
            batch.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            patch = build_dialogue_patch(self.source, read_workspace(self.source, workspace))
            self.assertEqual(patch["edits"], edits)
            self.assertEqual(apply_patch(self.source, patch), self.source.rebuild(edits))
            rows[0]["context"]["speaker_id"] = 9
            batch.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contexto alterado"):
                read_workspace(self.source, workspace)

    def test_native_source_change_keeps_unrelated_approval(self):
        first, second = self.source.lines
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "workspace"
            export_rows(self.source, workspace)
            batch = workspace / "batch-0001.jsonl"
            rows = [json.loads(line) for line in batch.read_text(encoding="utf-8").splitlines()]
            rows[0].update(status="approved", ptbr="fixture <cX>B</c>")
            rows[1].update(status="approved", ptbr="synthetic second")
            batch.write_text("".join(serialize(row) + "\n" for row in rows), encoding="utf-8")
            original = batch.read_bytes()
            self.assertEqual(plan_dialogue_update(self.source, self.source, workspace)["status"], "unchanged")
            candidate = Talk(self.source.rebuild({first: "longer fixture <cX>C</c>"}))
            plan = plan_dialogue_update(self.source, candidate, workspace)
            self.assertEqual(plan["approved"], 1)
            self.assertEqual(len(plan["changes"]), 1)
            change, = plan["changes"]
            self.assertEqual(change["kind"], "modified")
            self.assertEqual(change["before"]["ptbr"], "fixture <cX>B</c>")
            self.assertEqual(change["after"]["status"], "pending")
            self.assertEqual(batch.read_bytes(), original)

    def test_reorder_unique_lines_but_hold_ambiguous_duplicates(self):
        def row(number, text):
            return dict(id=f"talk:1:0:0:selector:1:{number}", context={}, references={},
                        source=text, ptbr=f"synthetic {number}", status="approved")

        old = [row(0, "first"), row(1, "repeat"), row(2, "repeat"), row(3, "last")]
        candidate = [row(0, "last"), row(1, "repeat"), row(2, "first"), row(3, "repeat")]
        merged, changes = reconcile(old, candidate, serialize)
        self.assertEqual([item["ptbr"] for item in merged], ["synthetic 3", None, "synthetic 0", None])
        self.assertEqual(sum(change["kind"] == "moved" for change in changes), 2)

    def test_partial_apply_and_retry(self):
        first, second = self.source.lines
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "dialogue"
            export_rows(self.source, workspace)
            manifest = workspace / "manifest.json"
            timestamp = manifest.stat().st_mtime_ns
            text = "fixture <cX>approved</c>"
            payload = {"source": digest(self.source.original), "entries": {first: text, second: None}}
            report = apply_translations(self.source, workspace, payload)
            self.assertEqual(report["applied"], [first])
            self.assertIn(second, report["rejected"])
            self.assertEqual(read_workspace(self.source, workspace), {first: text})
            batch = workspace / "batch-0001.jsonl"
            batch_timestamp = batch.stat().st_mtime_ns
            self.assertEqual(apply_translations(self.source, workspace, payload)["unchanged"], [first])
            self.assertEqual(batch.stat().st_mtime_ns, batch_timestamp)
            self.assertEqual(manifest.stat().st_mtime_ns, timestamp)

    def test_source_refresh_is_read_only_until_commit_and_preserves_progress(self):
        first, second = self.source.lines
        initial_hash = digest(self.source.original)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "dialogue"
            self.assertEqual(refresh_dialogue(self.source, workspace, verified_hash=initial_hash,
                                              dry_run=True)["status"], "initial")
            self.assertFalse(workspace.exists())
            refresh_dialogue(self.source, workspace, verified_hash=initial_hash)
            original = workspace / "accepted-talk.dat"
            apply_translations(self.source, workspace, {
                "source": initial_hash, "entries": {first: "fixture <cX>new</c>", second: "approved"},
            })
            candidate = Talk(self.source.rebuild({first: "updated <cX>source</c>"}))
            candidate_hash = digest(candidate.original)
            fingerprint = {path.name: path.stat().st_mtime_ns for path in workspace.iterdir()}
            with self.assertRaisesRegex(ValueError, "origem desconhecida"):
                refresh_dialogue(candidate, workspace)
            planned = refresh_dialogue(candidate, workspace, verified_hash=candidate_hash, dry_run=True)
            self.assertEqual(planned["approved"], 1)
            self.assertEqual(fingerprint, {path.name: path.stat().st_mtime_ns for path in workspace.iterdir()})
            self.assertEqual(refresh_dialogue(candidate, workspace, verified_hash=candidate_hash), planned)
            self.assertEqual(original.read_bytes(), candidate.original)
            self.assertEqual(read_workspace(candidate, workspace), {second: "approved"})
            self.assertEqual(refresh_dialogue(candidate, workspace)["status"], "unchanged")


if __name__ == "__main__":
    unittest.main()
