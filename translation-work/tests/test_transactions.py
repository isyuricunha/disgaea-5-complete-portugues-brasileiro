"""Changed-file storage and recovery checks."""

import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import transactions as txn


class TransactionTests(unittest.TestCase):
    def test_interrupted_commit_rolls_back_without_overwriting_foreign_edits(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            values = {"batch-0001.jsonl": b"old-1", "batch-0002.jsonl": b"old-2"}
            updates = {name: b"new" for name in values}
            for name, data in values.items():
                (workspace / name).write_bytes(data)
            expected = {name: txn.checksum(data) for name, data in values.items()}
            real_replace = txn.replace

            def interrupt(path, data):
                if path.name == "batch-0002.jsonl":
                    raise OSError("simulated interruption")
                real_replace(path, data)

            with patch.object(txn, "replace", side_effect=interrupt):
                with self.assertRaisesRegex(OSError, "interruption"):
                    txn.commit(workspace, expected, updates)
            second = workspace / "batch-0002.jsonl"
            second.write_bytes(b"external edit")
            with self.assertRaisesRegex(ValueError, "bytes divergentes"):
                txn.recover(workspace)
            second.write_bytes(values[second.name])
            self.assertTrue(txn.recover(workspace))
            self.assertEqual({name: (workspace / name).read_bytes() for name in values}, values)
            self.assertFalse(txn.recover(workspace))

    def test_500_small_updates_in_100_batches(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            paths = [workspace / f"batch-{index:04}.jsonl" for index in range(1, 101)]
            original = (b'{"id":"synthetic","source":"fixture","ptbr":null}\n' * 500)
            for path in paths:
                path.write_bytes(original)
            expected = {path.name: txn.checksum(original) for path in paths}
            untouched = paths[-1]
            untouched_mtime = untouched.stat().st_mtime_ns
            for index in range(500):
                target = paths[index % 99]
                update = original + str(index).encode()
                self.assertTrue(txn.commit(workspace, {target.name: expected[target.name]},
                                           {target.name: update}, max_bytes=128_000))
                expected[target.name] = txn.checksum(update)
            self.assertEqual(untouched.read_bytes(), original)
            self.assertEqual(untouched.stat().st_mtime_ns, untouched_mtime)
            with txn.open_journal(workspace) as (_, db):
                count, retained = db.execute("SELECT count(*), sum(length(previous)) FROM changes").fetchone()
                self.assertLessEqual(count, 10)
                self.assertLessEqual(retained, 128_000)
            self.assertLess((workspace / ".translation-journal.sqlite").stat().st_size, 512_000)


if __name__ == "__main__":
    unittest.main()
