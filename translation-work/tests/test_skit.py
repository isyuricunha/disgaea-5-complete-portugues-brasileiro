"""Fixed-width skit encoding and boundaries."""

from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inspect_native import ENCODE, HEADER, MAGIC, MEMBER
from skit import HEADER_BYTES, RECORD_BYTES, SLOT_BYTES, TEXT_OFFSET, Skit
from talk import digest
from toolkit import apply_patch, apply_translations, build_dialogue_patch, read_workspace, refresh_dialogue


def fixture():
    start = 2048
    member = bytearray(HEADER_BYTES + RECORD_BYTES)
    struct.pack_into("<I", member, 0, 1)
    member[4:7] = b"101"
    field = HEADER_BYTES + TEXT_OFFSET
    member[field:field + 2] = b"JP"
    member[field + SLOT_BYTES:field + SLOT_BYTES + 2] = b"EN"
    member[field + 2 * SLOT_BYTES:field + 2 * SLOT_BYTES + 2] = b"FR"
    archive = HEADER.pack(MAGIC, 0, 1)
    archive += MEMBER.pack(b"skit0101.dat", start, len(member), 42)
    return (archive.ljust(start, b"\0") + member).translate(ENCODE)


class SkitTests(unittest.TestCase):
    def test_round_trip_patch_and_other_languages(self):
        original = fixture()
        skit = Skit(original)
        self.assertEqual(skit.rebuild({}), original)
        identifier, = skit.lines
        patch = build_dialogue_patch(skit, {identifier: "fixture \u00e7"})
        changed = apply_patch(skit, patch)
        rebuilt = Skit(changed)
        line = skit.lines[identifier]
        self.assertEqual(original[:line.start], changed[:line.start])
        self.assertEqual(original[line.end:], changed[line.end:])
        self.assertEqual(rebuilt.lines[identifier].translations["en"], "fixture \u00e7")
        self.assertEqual(rebuilt.lines[identifier].translations["fr"], "FR")

    def test_rejects_overflow_by_utf8_bytes_and_invalid_archive(self):
        skit = Skit(fixture())
        identifier, = skit.lines
        self.assertEqual(len(skit.rebuild({identifier: "a" * 95})), len(skit.original))
        with self.assertRaisesRegex(ValueError, "95 bytes"):
            skit.rebuild({identifier: "\u00e7" * 48})
        with self.assertRaises(ValueError):
            Skit(fixture()[:-1])

    def test_sync_invalidates_only_the_changed_skit_line(self):
        original = Skit(fixture())
        key, = original.lines
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder) / "skit"
            refresh_dialogue(original, workspace, verified_hash=digest(original.original))
            apply_translations(original, workspace, {"source": digest(original.original),
                                                      "entries": {key: "synthetic translation"}})
            candidate = Skit(original.rebuild({key: "revised source"}))
            report = refresh_dialogue(candidate, workspace, verified_hash=digest(candidate.original))
            self.assertEqual(read_workspace(candidate, workspace), {})
            self.assertEqual(report["changes"][0]["before"]["ptbr"], "synthetic translation")
            self.assertTrue((workspace / "accepted-skit.dat").exists())


if __name__ == "__main__":
    unittest.main()
