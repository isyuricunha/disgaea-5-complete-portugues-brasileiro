"""Exercise the complete patch bundle with three native-format fixtures."""

from pathlib import Path
import sys
import subprocess
import tempfile
import zipfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from native_package import MENU_PATH, installable_zip
from package import (INSTALLER, MANIFEST, MEMBERS, build, fingerprint, read_zip, reconstruct,
                     verify_payload, verify_release_inventory, zip_distribution)
from test_database import fixture as database_fixture
from test_dialogue import fixture as talk_fixture
from test_skit import fixture as skit_fixture
from talk import digest
from toolkit import RESOURCE_TYPES, apply_translations, json_line, parse_json, refresh_dialogue


class PackageTests(unittest.TestCase):
    def test_build_requires_all_approvals_and_reconstructs_native_tree(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            game = root / "game"
            work = root / "work"
            work.mkdir()
            original = {}
            edits = {}
            for (name, adapter), fixture in zip(
                RESOURCE_TYPES.items(), (talk_fixture, skit_fixture, database_fixture), strict=True
            ):
                native = original[name] = adapter(fixture())
                installed = game / adapter.native_path
                installed.parent.mkdir(parents=True, exist_ok=True)
                installed.write_bytes(native.original)
                refresh_dialogue(native, work / name, verified_hash=digest(native.original))
                edits[name] = {key: "synthetic " + line.translations["en"]
                               for key, line in native.lines.items()}

            distribution = root / "PTBR"
            with self.assertRaisesRegex(ValueError, "todos os registros"):
                build(work, distribution)
            self.assertFalse(distribution.exists())
            for name, native in original.items():
                apply_translations(native, work / name, {"source": digest(native.original), "entries": edits[name]})
            payload = build(work, distribution)

            manifest = parse_json(payload[MANIFEST].decode("utf-8"))
            fields = ("path", "source", "entries", "membership")
            inventory = {"format": 1, "build": "123", "resources": {
                name: {field: resource[field] for field in fields}
                for name, resource in manifest["resources"].items()
            }}
            verify_release_inventory(payload, inventory)
            edited = dict(payload)
            member = MEMBERS["talk"]
            patch = parse_json(payload[member].decode("utf-8"))
            patch["edits"].pop(next(iter(patch["edits"])))
            edited[member] = json_line(patch)
            manifest["resources"]["talk"].update(
                sha256=digest(edited[member]), entries=len(patch["edits"]),
                membership=fingerprint(patch["edits"]),
            )
            edited[MANIFEST] = json_line(manifest)
            verify_payload(edited)
            with self.assertRaisesRegex(ValueError, "inventário da build 123: talk"):
                verify_release_inventory(edited, inventory)
            zip_path = root / "PTBR.zip"
            zip_distribution(distribution, zip_path)
            duplicate = root / "repeated.zip"
            zip_distribution(distribution, duplicate)
            self.assertEqual(zip_path.read_bytes(), duplicate.read_bytes())
            self.assertEqual(read_zip(zip_path), payload)
            member = MEMBERS["database"]
            with self.assertRaisesRegex(ValueError, "divergente"):
                verify_payload(dict(payload, **{member: payload[member] + b" "}))
            output = root / "localized"
            executable = root / INSTALLER
            executable.write_bytes(payload[INSTALLER])
            subprocess.run([sys.executable, "-I", str(executable), "--zip", str(zip_path),
                            "--game-root", str(game), "--output", str(output)], cwd=root, check=True)
            with self.assertRaisesRegex(ValueError, "reconstrutor divergente"):
                verify_payload(dict(payload, **{INSTALLER: payload[INSTALLER] + b"x"}))
            for name, native in original.items():
                self.assertEqual((output / native.native_path).read_bytes(), native.rebuild(edits[name]))
                self.assertEqual((game / native.native_path).read_bytes(), native.original)

            menu = root / "menu.dat"
            menu.write_bytes(b"verified synthetic menu")
            full = root / "native-PTBR.zip"
            installable_zip(distribution, game, menu, full, inventory, menu_hash=digest(menu.read_bytes()))
            with zipfile.ZipFile(full) as archive:
                self.assertEqual(set(archive.namelist()), {MENU_PATH, *(item.native_path for item in original.values())})
                self.assertEqual(archive.read(MENU_PATH), menu.read_bytes())
                for name, native in original.items():
                    self.assertEqual(archive.read(native.native_path), native.rebuild(edits[name]))
            rejected_zip = root / "bad-menu.zip"
            with self.assertRaisesRegex(ValueError, "ANM_HI_EN"):
                installable_zip(distribution, game, menu, rejected_zip, inventory, menu_hash="0" * 64)
            self.assertFalse(rejected_zip.exists())

            (game / original["talk"].native_path).write_bytes(b"unsupported")
            invalid_output = root / "incompatible"
            with self.assertRaisesRegex(ValueError, "versão de origem incompatível"):
                reconstruct(zip_path, game, invalid_output)
            self.assertFalse(invalid_output.exists())


if __name__ == "__main__":
    unittest.main()
