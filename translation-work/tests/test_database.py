"""Database slot and speaker evidence tests."""

from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import TABLES, Database, speaker_context
from inspect_native import ENCODE, HEADER, MAGIC, MEMBER
from string_pool import NameLists, SCHEMAS, StringPool
from talk import digest
from toolkit import apply_translations, read_workspace, refresh_dialogue


def fixture(with_pool=False):
    table = bytearray(4 + 908)
    struct.pack_into("<I", table, 0, 1)
    struct.pack_into("<I", table, 4 + 208, 40)
    table[4 + 300:4 + 307] = b"Fixture"
    table[4 + 888] = 2
    payloads = {name: table if name == "char.dat" else bytes(4) for name in TABLES}
    payloads.update(dict.fromkeys(SCHEMAS, bytes(4)))
    payloads["name.dat"] = bytes(120)
    if with_pool:
        header = bytearray(struct.pack("<II", 1, 100) + bytes(40))
        pool = bytearray()
        for index, text in enumerate((b"jp", b"en", b"fr", b"zh", b"ko")):
            pool.append(0)
            struct.pack_into("<II", header, 8 + index * 8, len(text), len(header) + len(pool) - 4)
            pool.extend(text + b"\0")
        payloads["StringListDataBase.dat"] = header + pool
    header = bytearray(HEADER.pack(MAGIC, 0, len(payloads)))
    first = (HEADER.size + len(payloads) * MEMBER.size + 2047) // 2048 * 2048
    offset = first
    chunks = []
    for name, payload in payloads.items():
        pad = -offset % 2048
        offset += pad
        chunks.extend((bytes(pad), payload))
        header.extend(MEMBER.pack(name.encode(), offset, len(payload), 0))
        offset += len(payload)
    return (header.ljust(first, b"\0") + b"".join(chunks)).translate(ENCODE)



class DatabaseTests(unittest.TestCase):
    def test_name_edit_and_character_gender_evidence(self):
        original = fixture()
        database = Database(original)
        key, = database.lines
        self.assertEqual(database.rebuild({}), original)
        line = database.lines[key]
        changed = database.rebuild({key: "synthetic \u00e7"})
        self.assertEqual(original[:line.start], changed[:line.start])
        self.assertEqual(original[line.end:], changed[line.end:])
        self.assertEqual(Database(changed).lines[key].translations["en"], "synthetic \u00e7")
        self.assertEqual(speaker_context(40, database.characters)["speaker_gender"], "female")
        self.assertEqual(speaker_context(1, database.characters)["status"], "dynamic_party_member")
        self.assertEqual(speaker_context(70, database.characters)["status"], "unknown")

    def test_field_size_in_bytes(self):
        database = Database(fixture())
        key, = database.lines
        with self.assertRaisesRegex(ValueError, "51 bytes"):
            database.rebuild({key: "\u00e7" * 26})

    def test_pointer_pool_edit_relocates_members_and_preserves_other_languages(self):
        original = Database(fixture(with_pool=True))
        key = "db:StringListDataBase.dat:100:text"
        text = "synthetic \u00e7" + "a" * 2300
        rebuilt = Database(original.rebuild({key: text}))
        self.assertLess(len(original.original), len(rebuilt.original))
        self.assertEqual(rebuilt.lines[key].translations["en"], text)
        self.assertEqual(rebuilt.lines[key].translations["fr"], "fr")
        self.assertEqual(rebuilt.characters, original.characters)
        member = rebuilt.pools["StringListDataBase.dat"].data
        self.assertEqual(struct.unpack_from("<I", member, 16)[0], len(text))

    def test_pointer_outside_pool_is_rejected(self):
        member = bytearray(Database(fixture(with_pool=True)).pools["StringListDataBase.dat"].data)
        struct.pack_into("<I", member, 20, 0)
        with self.assertRaisesRegex(ValueError, "fora do pool"):
            StringPool("StringListDataBase.dat", member)

    def test_generated_names_relocate_offsets_without_pairing_languages(self):
        counts = [0] * 30
        counts[0:3] = [1, 1, 1]
        data = struct.pack("<30I", *counts) + struct.pack("<III", 0, 3, 6) + b"JP\0EN\0FR\0"
        source = NameLists(data)
        english, = source.lines
        self.assertEqual(source.lines[english].translations, {"en": "EN"})
        rebuilt = source.rebuild({english: "longer name"})
        self.assertEqual(rebuilt[132:], b"JP\0longer name\0FR\0")
        self.assertEqual(struct.unpack_from("<III", rebuilt, 120), (0, 3, 15))

    def test_sync_fixed_and_pooled_entries_independently(self):
        source = Database(fixture(with_pool=True))
        key = "db:StringListDataBase.dat:100:text"
        fixed = "db:char.dat:40:name"
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder) / "db"
            refresh_dialogue(source, workspace, verified_hash=digest(source.original))
            apply_translations(source, workspace, {"source": digest(source.original),
                               "entries": {key: "synthetic pool", fixed: "synthetic name"}})
            candidate = Database(source.rebuild({key: "new source text with more bytes"}))
            report = refresh_dialogue(candidate, workspace, verified_hash=digest(candidate.original))
            self.assertEqual(read_workspace(candidate, workspace), {fixed: "synthetic name"})
            self.assertEqual(report["changes"][0]["before"]["ptbr"], "synthetic pool")
            self.assertTrue((workspace / "accepted-database.dat").exists())


if __name__ == "__main__":
    unittest.main()
