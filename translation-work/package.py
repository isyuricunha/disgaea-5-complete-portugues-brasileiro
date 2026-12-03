"""Build, verify, package and reconstruct the incremental PT-BR distribution."""

import argparse
from io import BytesIO
from pathlib import Path
import re
import tempfile
import zipfile

from talk import digest
from toolkit import (ACCEPTED_NAMES, RESOURCE_TYPES, apply_patch, build_dialogue_patch,
                     json_line, new_output, original_at, parse_json, read_workspace)

MANIFEST = "build-manifest.json"
FORMAT = 2
PATCH_FORMAT = 1
INSTALLER = "reconstruir.pyz"
MEMBERS = {name: f"{name}.patch.json" for name in RESOURCE_TYPES}
HASH = re.compile(r"[a-f0-9]{64}")

DISTRIBUTION_FILES = frozenset({MANIFEST, INSTALLER, *MEMBERS.values()})
INSTALLER_MODULES = (
    "package.py", "toolkit.py", "talk.py", "skit.py", "database.py",
    "string_pool.py", "inspect_native.py", "sync_dialogue.py", "transactions.py",
)
INSTALLER_MAIN = """import argparse
from pathlib import Path
import sqlite3
import zipfile

from package import reconstruct


def main():
    parser = argparse.ArgumentParser(description="Reconstruir os arquivos PT-BR em uma pasta separada")
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        reconstruct(args.zip, args.game_root, args.output)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, zipfile.BadZipFile) as error:
        parser.exit(1, str(error) + chr(10))


main()
"""


def make_installer():
    source = Path(__file__).resolve().parent
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(zipfile.ZipInfo("__main__.py"), INSTALLER_MAIN)
        for name in sorted(INSTALLER_MODULES):
            data = (source / name).read_bytes().replace(b"\r\n", b"\n")
            archive.writestr(zipfile.ZipInfo(name), data)
    return output.getvalue()


def fingerprint(entries):
    return digest(json_line(sorted(entries)))


def build(workspaces, output):
    root = workspaces.resolve(strict=True)
    output = new_output(output, root)
    payload = {}
    inventory = {}
    for name, adapter in RESOURCE_TYPES.items():
        workspace = (root / name).resolve(strict=True)
        snapshot = workspace / ACCEPTED_NAMES[adapter.native_path]
        if not workspace.is_relative_to(root) or snapshot.is_symlink():
            raise ValueError(f"workspace ou snapshot fora do local esperado: {name}")
        source = adapter(snapshot.read_bytes())
        approvals = read_workspace(source, workspace)
        patch = build_dialogue_patch(source, approvals)
        raw = json_line(patch)
        member = MEMBERS[name]
        payload[member] = raw
        inventory[name] = {
            "sha256": digest(raw), "path": adapter.native_path,
            "source": patch["source"], "result": patch["result"],
            "entries": len(source.lines), "membership": fingerprint(source.lines),
        }
    payload[INSTALLER] = make_installer()
    payload[MANIFEST] = json_line({"format": FORMAT, "resources": inventory,
                                   "installer_sha256": digest(payload[INSTALLER])})
    verify_payload(payload)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "package"
        stage.mkdir()
        for name, data in payload.items():
            (stage / name).write_bytes(data)
        stage.rename(output)
    return payload


def verify_payload(payload):
    if payload.keys() != DISTRIBUTION_FILES:
        raise ValueError("inventário de distribuição inválido")
    manifest = parse_json(payload[MANIFEST].decode("utf-8"))
    if set(manifest) != {"format", "resources", "installer_sha256"} or manifest["format"] != FORMAT:
        raise ValueError("manifesto de distribuição inválido")
    if digest(payload[INSTALLER]) != manifest["installer_sha256"]:
        raise ValueError("reconstrutor divergente do manifesto")
    if set(manifest["resources"]) != set(MEMBERS):
        raise ValueError("manifesto sem todos os recursos")
    patches = {}
    for name, member in MEMBERS.items():
        resource = manifest["resources"][name]
        if set(resource) != {"sha256", "path", "source", "result", "entries", "membership"}:
            raise ValueError(f"metadados inválidos: {name}")
        if any(not HASH.fullmatch(resource[field]) for field in ("sha256", "source", "result", "membership")):
            raise ValueError(f"hash inválido: {name}")
        if digest(payload[member]) != resource["sha256"]:
            raise ValueError(f"arquivo divergente: {member}")
        patch = parse_json(payload[member].decode("utf-8"))
        if set(patch) != {"format", "path", "source", "result", "edits"} or patch["format"] != PATCH_FORMAT:
            raise ValueError(f"estrutura de patch incompatível: {name}")
        if patch["path"] != RESOURCE_TYPES[name].native_path or patch["path"] != resource["path"]:
            raise ValueError(f"caminho nativo inválido: {name}")
        if (patch["source"], patch["result"]) != (resource["source"], resource["result"]):
            raise ValueError(f"hashes do patch divergentes: {name}")
        edits = patch["edits"]
        if (not isinstance(edits, dict) or not edits or len(edits) != resource["entries"]
                or fingerprint(edits) != resource["membership"]
                or any(not isinstance(text, str) or not text.strip() or "\0" in text for text in edits.values())):
            raise ValueError(f"conteúdo ou inventário de entradas inválido: {name}")
        patches[name] = patch
    return patches


def verify_release_inventory(payload, inventory):
    patches = verify_payload(payload)
    if set(inventory) != {"format", "build", "resources"} or inventory["format"] != 1:
        raise ValueError("inventário oficial de fontes inválido")
    if not isinstance(inventory["build"], str) or not inventory["build"].isdigit():
        raise ValueError("identificador de build inválido")
    observed = {
        name: {"path": patch["path"], "source": patch["source"],
               "entries": len(patch["edits"]), "membership": fingerprint(patch["edits"])}
        for name, patch in patches.items()
    }
    if inventory["resources"] != observed:
        mismatched = sorted(name for name in observed if inventory["resources"].get(name) != observed[name])
        raise ValueError(f"patch diverge do inventário da build {inventory['build']}: {', '.join(mismatched)}")
    return patches


def read_directory(directory):
    entries = tuple(directory.iterdir())
    if any(entry.is_symlink() or not entry.is_file() for entry in entries):
        raise ValueError("a distribuição deve conter somente arquivos regulares")
    payload = {entry.name: entry.read_bytes() for entry in entries}
    verify_payload(payload)
    return payload


def zip_distribution(directory, output):
    payload = read_directory(directory)
    if payload[INSTALLER] != make_installer():
        raise ValueError("reconstrutor desatualizado em relação ao código do build")
    output = new_output(output, directory.resolve())
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temporary = Path(folder) / "PTBR.zip"
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in sorted(payload.items()):
                info = zipfile.ZipInfo(name)
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data, compresslevel=9)
        if read_zip(temporary) != payload:
            raise ValueError("o ZIP não reproduziu a distribuição")
        temporary.rename(output)


def read_zip(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != DISTRIBUTION_FILES:
            raise ValueError("inventário inesperado no ZIP")
        payload = {name: archive.read(name) for name in names}
    verify_payload(payload)
    return payload


def reconstruct(zip_path, game_root, output):
    root = game_root.resolve(strict=True)
    output = new_output(output, root)
    patches = verify_payload(read_zip(zip_path))
    files = {}
    for name, patch in patches.items():
        adapter = RESOURCE_TYPES[name]
        _, source = original_at(root, adapter.native_path)
        if digest(source) != patch["source"]:
            raise ValueError(f"versão de origem incompatível: {adapter.native_path}")
        native = adapter(source)
        if native.lines.keys() != patch["edits"].keys():
            raise ValueError(f"patch incompleto para a fonte local: {adapter.native_path}")
        files[adapter.native_path] = apply_patch(native, patch)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "native-output"
        stage.mkdir()
        for relative, data in files.items():
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        stage.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build_args = commands.add_parser("build")
    build_args.add_argument("--workspaces", type=Path, required=True)
    build_args.add_argument("--output", type=Path, required=True)
    for mode in ("verify", "zip"):
        command = commands.add_parser(mode)
        command.add_argument("--distribution", type=Path, required=True)
        if mode == "verify":
            command.add_argument("--release-inventory", type=Path)
        if mode == "zip":
            command.add_argument("--output", type=Path, required=True)
    apply = commands.add_parser("reconstruct")
    apply.add_argument("--zip", type=Path, required=True)
    apply.add_argument("--game-root", type=Path, required=True)
    apply.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            build(args.workspaces, args.output)
        elif args.command == "verify":
            payload = read_directory(args.distribution)
            if args.release_inventory is not None:
                verify_release_inventory(payload, parse_json(args.release_inventory.read_text(encoding="utf-8")))
        elif args.command == "zip":
            zip_distribution(args.distribution, args.output)
        else:
            reconstruct(args.zip, args.game_root, args.output)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
