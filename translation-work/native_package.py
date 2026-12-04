"""Package complete localized game resources for manual installation."""

import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile
import zipfile

from package import read_directory, verify_release_inventory
from talk import digest
from toolkit import RESOURCE_TYPES, apply_patch, new_output, original_at, read_json

MENU_PATH = "Data/Anime/ANM_HI_EN.dat"
MENU_SHA256 = "297643fde3e1d1ea88f33830cdc060c567005a2331b3a12858b09497f164f45e"
CHUNK_SIZE = 4 * 1024 * 1024


def stream_hash(stream):
    checksum = hashlib.sha256()
    while block := stream.read(CHUNK_SIZE):
        checksum.update(block)
    return checksum.hexdigest()


def installable_zip(distribution, game_root, menu_file, output, inventory, *, menu_hash=MENU_SHA256):
    patches = verify_release_inventory(read_directory(distribution), inventory)
    write_native_zip(patches, game_root, menu_file, output, menu_hash=menu_hash)


def write_native_zip(patches, game_root, menu_file, output, *, menu_hash=MENU_SHA256, preserved=None):
    root = game_root.resolve(strict=True)
    output = new_output(output, root)
    native_files = {}
    for name, patch in patches.items():
        adapter = RESOURCE_TYPES[name]
        _, source = original_at(root, adapter.native_path)
        if digest(source) != patch["source"]:
            raise ValueError(f"arquivo original incompatível: {adapter.native_path}")
        parsed = adapter(source)
        untouched = (preserved or {}).get(name, frozenset())
        if (patch["edits"].keys() & untouched
                or parsed.lines.keys() != patch["edits"].keys() | untouched):
            raise ValueError(f"patch incompleto para {adapter.native_path}")
        native_files[adapter.native_path] = apply_patch(parsed, patch)

    expected = {path: digest(data) for path, data in native_files.items()}
    expected[MENU_PATH] = menu_hash
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staged = Path(folder) / "PTBR.zip"
        with zipfile.ZipFile(staged, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path, data in sorted(native_files.items()):
                entry = zipfile.ZipInfo(path)
                archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
            menu = zipfile.ZipInfo(MENU_PATH)
            menu.compress_type = zipfile.ZIP_DEFLATED
            with menu_file.open("rb") as source, archive.open(menu, "w", force_zip64=True) as entry:
                shutil.copyfileobj(source, entry, CHUNK_SIZE)

        verify_native_zip(staged, expected)
        staged.rename(output)


def verify_native_zip(path, expected):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(expected) or set(names) != set(expected):
            raise ValueError("inventário inesperado no ZIP de instalação")
        for name, wanted in expected.items():
            with archive.open(name) as data:
                if stream_hash(data) != wanted:
                    raise ValueError(f"arquivo divergente no ZIP: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distribution", type=Path, required=True)
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--menu", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        inventory = read_json(Path(__file__).with_name("release-sources.json"))
        installable_zip(args.distribution, args.game_root, args.menu, args.output, inventory)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
