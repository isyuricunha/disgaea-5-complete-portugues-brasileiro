"""Local dialogue extraction and application of a source-verified PT-BR patch."""

import argparse
import json
from pathlib import Path
import tempfile
import sqlite3

from database import Database, speaker_context
from talk import NATIVE_PATH, Talk, digest
from sync_dialogue import reconcile
from skit import Skit
from transactions import TARGET, assert_readable, commit, recover


def serialize(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def original_at(game_root, native_path=NATIVE_PATH):
    root = game_root.resolve(strict=True)
    native = (root / native_path).resolve(strict=True)
    if not native.is_relative_to(root):
        raise ValueError("o recurso original aponta para fora da instalação")
    return root, native.read_bytes()


def new_output(path, root):
    output = path.resolve()
    if output.is_relative_to(root):
        raise ValueError("a saída deve ficar fora da instalação do jogo")
    if output.exists():
        raise ValueError(f"a saída já existe: {output}")
    return output


def apply_patch(talk, patch):
    if set(patch) != {"format", "path", "source", "result", "edits"}:
        raise ValueError("campos inválidos no patch")
    if patch["format"] != 1 or patch["path"] != talk.native_path:
        raise ValueError("formato de patch ou recurso incompatível")
    if digest(talk.original) != patch["source"]:
        raise ValueError("talk.dat original incompatível com este patch")
    edits = patch["edits"]
    if not isinstance(edits, dict) or not edits:
        raise ValueError("lista de alterações vazia ou inválida")
    result = talk.rebuild(edits)
    if digest(result) != patch["result"]:
        raise ValueError("hash da reconstrução diverge do patch")
    return result


def source_row(line):
    return {
        "id": line.identifier,
        "source": line.translations["en"],
        "context": line.context,
        "references": {key: value for key, value in line.translations.items() if key != "en"},
    }


def source_manifest(talk):
    return {"source": digest(talk.original), "path": talk.native_path, "entries": len(talk.lines)}


def export_rows(talk, destination):
    data = [dict(source_row(line), ptbr=None, status="pending") for line in talk.lines.values()]
    destination.mkdir()
    for start in range(0, len(data), 500):
        path = destination / f"batch-{start // 500 + 1:04}.jsonl"
        rows = "".join(serialize(row) + "\n" for row in data[start:start + 500])
        path.write_text(rows, encoding="utf-8", newline="\n")
    (destination / "manifest.json").write_text(
        serialize(source_manifest(talk)) + "\n",
        encoding="utf-8", newline="\n",
    )


def parse_json(raw):
    def unique(pairs):
        parsed = {}
        for key, value in pairs:
            if key in parsed:
                raise ValueError(f"campo JSON duplicado: {key}")
            parsed[key] = value
        return parsed

    return json.loads(raw, object_pairs_hook=unique)


def read_json(path):
    return parse_json(path.read_text(encoding="utf-8"))


def read_workspace(talk, directory, expected=None, membership=None):
    assert_readable(directory)
    raw_manifest = (directory / "manifest.json").read_bytes()
    if expected is not None:
        expected["manifest.json"] = digest(raw_manifest)
    if parse_json(raw_manifest.decode("utf-8")) != source_manifest(talk):
        raise ValueError("manifesto local incompatível com o recurso original")
    batches = sorted(directory.glob("batch-*.jsonl"))
    edits = {}
    seen = set()
    for path in batches:
        if not TARGET.fullmatch(path.name) or path.is_symlink():
            raise ValueError(f"lote inválido: {path.name}")
        data = path.read_bytes()
        if expected is not None:
            expected[path.name] = digest(data)
        rows = data.decode("utf-8").split("\n")
        if rows and rows[-1] == "":
            rows.pop()
        if not 1 <= len(rows) <= 500:
            raise ValueError(f"quantidade de linhas inválida em {path.name}")
        for index, raw in enumerate(rows, 1):
            try:
                row = parse_json(raw)
                if not isinstance(row, dict):
                    raise ValueError("registro JSON inválido")
                status, text = row.pop("status"), row.pop("ptbr")
                identifier = row["id"]
                line = talk.lines.get(identifier)
                if identifier in seen or line is None or row != source_row(line):
                    raise ValueError("fonte, identidade ou contexto alterado")
                seen.add(identifier)
                if membership is not None:
                    membership[identifier] = path.name
                if status == "pending" and text is None:
                    continue
                if status != "approved":
                    raise ValueError("use pending sem texto ou approved com texto")
                edits[identifier] = text
            except (KeyError, ValueError, TypeError) as error:
                raise ValueError(f"{path.name}:{index}: {error}") from error
    if seen != talk.lines.keys():
        raise ValueError("há falas ausentes nos lotes locais")
    assert_readable(directory)
    return edits


def build_dialogue_patch(talk, edits):
    if not talk.lines or edits.keys() != talk.lines.keys():
        raise ValueError("o patch de diálogo exige todos os registros aprovados")
    reconstructed = talk.rebuild(edits)
    return {
        "format": 1, "path": talk.native_path, "source": digest(talk.original),
        "result": digest(reconstructed), "edits": edits,
    }


def dialogue_update(previous, candidate, workspace, expected=None, membership=None):
    edits = read_workspace(previous, workspace, expected, membership)
    previous.rebuild(edits)
    if previous.original == candidate.original:
        return {"status": "unchanged", "changes": []}, []
    rows = [
        dict(source_row(line), ptbr=edits.get(line.identifier),
             status="approved" if line.identifier in edits else "pending")
        for line in previous.lines.values()
    ]
    merged, changes = reconcile(rows, [source_row(line) for line in candidate.lines.values()], serialize)
    candidate.rebuild({row["id"]: row["ptbr"] for row in merged if row["status"] == "approved"})
    return {
        "status": "changed",
        "before": source_manifest(previous),
        "after": source_manifest(candidate),
        "entries": len(merged),
        "approved": sum(row["status"] == "approved" for row in merged),
        "changes": changes,
    }, merged


def plan_dialogue_update(previous, candidate, workspace):
    report, _ = dialogue_update(previous, candidate, workspace)
    return report


RESOURCE_TYPES = {"talk": Talk, "skit": Skit, "database": Database}
KNOWN_SOURCES = {
    Talk.native_path: "548ad8b0492fe08c00727c49282ce164938bf2d8f5987bdeefe7c624db16babc",
    Skit.native_path: "93b7d3d9b8dd84cdbd222fc5976a14d38512654eed44e90d25e2dae7aff43118",
    Database.native_path: "e646eaae6e2b3911e3ec41920c2504b3fc2ca2cdf845202d7a033a40a942c095",
}
ACCEPTED_NAMES = {
    adapter.native_path: f"accepted-{name}.dat" for name, adapter in RESOURCE_TYPES.items()
}


def refresh_dialogue(candidate, workspace, *, verified_hash=None, dry_run=False):
    source_hash = digest(candidate.original)
    accepted_name = ACCEPTED_NAMES[candidate.native_path]
    known_source = KNOWN_SOURCES[candidate.native_path]
    if not candidate.lines or candidate.rebuild({}) != candidate.original:
        raise ValueError("o candidato não tem diálogos válidos ou falhou na recodificação")
    if not workspace.exists():
        if source_hash not in {known_source, verified_hash}:
            raise ValueError("origem desconhecida: verifique o original e informe --source-sha256")
        report = {"status": "initial", "after": source_manifest(candidate)}
        if not dry_run:
            with tempfile.TemporaryDirectory(dir=workspace.parent) as temporary:
                stage = Path(temporary) / "dialogue"
                export_rows(candidate, stage)
                (stage / accepted_name).write_bytes(candidate.original)
                stage.rename(workspace)
        return report

    accepted_path = workspace / accepted_name
    if not accepted_path.is_file() or accepted_path.is_symlink():
        raise ValueError("snapshot aceito ausente: use um novo workspace ou restaure o snapshot")
    previous = type(candidate)(accepted_path.read_bytes())
    previous_hash = digest(previous.original)
    if source_hash not in {known_source, previous_hash, verified_hash}:
        raise ValueError("origem desconhecida: verifique o original e informe --source-sha256")
    expected = {accepted_name: previous_hash}
    membership = {}
    report, merged = dialogue_update(previous, candidate, workspace, expected, membership)
    if report["status"] == "unchanged":
        return report

    moved = {
        change["after"]["id"]: change["before"]["id"]
        for change in report["changes"] if change["kind"] == "moved"
    }
    new_ids = {
        change["after"]["id"] for change in report["changes"]
        if change["kind"] == "added_or_ambiguous"
    }
    names = sorted(set(membership.values()))
    batches = {name: [] for name in names}
    new_rows = []
    for row in merged:
        identifier = row["id"]
        name = membership.get(moved.get(identifier, identifier))
        if name is None or identifier in new_ids:
            new_rows.append(row)
        else:
            batches[name].append(row)
    last = max((int(name[6:-6]) for name in names), default=0)
    for chunk_start in range(0, len(new_rows), 500):
        last += 1
        batches[f"batch-{last:04}.jsonl"] = new_rows[chunk_start:chunk_start + 500]
    report_path = workspace / "source-diff.json"
    expected[report_path.name] = digest(report_path.read_bytes()) if report_path.exists() else None
    updates = {
        accepted_name: candidate.original,
        "manifest.json": json_line(source_manifest(candidate)),
        report_path.name: json_line(report),
    }
    for name, rows in batches.items():
        expected.setdefault(name, None)
        updates[name] = b"".join(json_line(row) for row in rows) if rows else None
    if not dry_run:
        commit(workspace, expected, updates)
    return report


def json_line(value):
    return (serialize(value) + "\n").encode("utf-8")


def apply_translations(talk, workspace, payload, allow_replace=False):
    if not isinstance(payload, dict) or set(payload) != {"source", "entries"}:
        raise ValueError("payload deve ter source e entries")
    if payload["source"] != digest(talk.original):
        raise ValueError("payload pertence a outra versão do recurso")
    entries = payload["entries"]
    if not isinstance(entries, dict) or not entries:
        raise ValueError("entries deve ser um mapa não vazio de ID para texto")
    expected = {}
    membership = {}
    existing = read_workspace(talk, workspace, expected, membership)
    by_batch = {}
    rejected = {}
    unchanged = []
    for identifier, text in entries.items():
        if identifier in existing and existing[identifier] == text:
            unchanged.append(identifier)
            continue
        try:
            if identifier in existing and not allow_replace:
                raise ValueError("fala já aprovada, use --allow-replace para revisá-la")
            talk.validate_edit(identifier, text)
        except ValueError as error:
            rejected[identifier] = str(error)
            continue
        name = membership[identifier]
        by_batch.setdefault(name, {})[identifier] = text
    updates = {}
    for name, edits in by_batch.items():
        data = (workspace / name).read_bytes()
        if digest(data) != expected[name]:
            raise ValueError(f"arquivo alterado durante o planejamento: {name}")
        batch = []
        for raw in data.splitlines(keepends=True):
            row = parse_json(raw.decode("utf-8"))
            if row["id"] in edits:
                row.update(ptbr=edits[row["id"]], status="approved")
                raw = (serialize(row) + "\n").encode("utf-8")
            batch.append(raw)
        updates[name] = b"".join(batch)
    if updates:
        commit(workspace, expected, updates)
    return {"applied": [identifier for edits in by_batch.values() for identifier in edits],
            "unchanged": unchanged, "rejected": rejected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "export-dialogue", "check", "status", "build-dialogue", "apply-patch"):
        sub = commands.add_parser(command)
        sub.add_argument("--game-root", required=command in {"inspect", "export-dialogue", "apply-patch"}, type=Path)
        sub.add_argument("--resource", choices=("talk", "skit", "database"), default="talk")
        if command in {"export-dialogue", "build-dialogue", "apply-patch"}:
            sub.add_argument("--output", required=True, type=Path)
        if command in {"check", "status", "build-dialogue"}:
            sub.add_argument("--workspace", required=True, type=Path)
        if command == "apply-patch":
            sub.add_argument("--patch", required=True, type=Path)
    compare = commands.add_parser("diff-dialogue")
    compare.add_argument("--game-root", required=True, type=Path)
    compare.add_argument("--resource", choices=RESOURCE_TYPES, default="talk")
    compare.add_argument("--accepted-source", required=True, type=Path)
    compare.add_argument("--workspace", required=True, type=Path)
    apply = commands.add_parser("apply")
    apply.add_argument("--game-root", type=Path)
    apply.add_argument("--resource", choices=("talk", "skit", "database"), default="talk")
    apply.add_argument("--workspace", required=True, type=Path)
    apply.add_argument("--payload", required=True, type=Path)
    apply.add_argument("--allow-replace", action="store_true")
    recovery = commands.add_parser("recover")
    recovery.add_argument("--workspace", required=True, type=Path)
    refresh = commands.add_parser("update-sources")
    refresh.add_argument("--game-root", type=Path)
    refresh.add_argument("--resource", choices=RESOURCE_TYPES, default="talk")
    refresh.add_argument("--workspace", required=True, type=Path)
    refresh.add_argument("--source-sha256")
    refresh.add_argument("--dry-run", action="store_true")
    sync = commands.add_parser("sync")
    sync.add_argument("--source-root", type=Path, default=Path("EN"))
    sync.add_argument("--resource", choices=RESOURCE_TYPES, default="talk")
    sync.add_argument("--workspace", required=True, type=Path)
    sync.add_argument("--source-sha256")
    sync.add_argument("--dry-run", action="store_true")
    context = commands.add_parser("dialogue-context")
    context.add_argument("--game-root", required=True, type=Path)
    context.add_argument("--id", required=True)
    args = parser.parse_args()
    try:
        if args.command == "recover":
            print(serialize({"recovered": recover(args.workspace)}))
            return
        if args.command in {"update-sources", "sync"}:
            source_root = args.source_root if args.command == "sync" else args.game_root
            if source_root is None:
                raise ValueError("instalação não localizada: informe --game-root com a pasta do jogo")
            adapter = RESOURCE_TYPES[args.resource]
            root, source = original_at(source_root, adapter.native_path)
            workspace = args.workspace.resolve()
            if workspace.is_relative_to(root):
                raise ValueError("mantenha o workspace fora da árvore de origem")
            print(serialize(refresh_dialogue(adapter(source), workspace,
                                             verified_hash=args.source_sha256, dry_run=args.dry_run)))
            return
        adapter = RESOURCE_TYPES[getattr(args, "resource", "talk")]
        if args.game_root is None:
            root = None
            snapshot = args.workspace / ACCEPTED_NAMES[adapter.native_path]
            if not snapshot.is_file() or snapshot.is_symlink():
                raise ValueError("snapshot aceito ausente; informe --game-root ou restaure o workspace local")
            source = snapshot.read_bytes()
        else:
            root, source = original_at(args.game_root, adapter.native_path)
        talk = adapter(source)
        if args.command == "dialogue-context":
            line = talk.lines.get(args.id)
            if line is None:
                raise ValueError("ID de fala desconhecido")
            _, database_original = original_at(root, Database.native_path)
            database = Database(database_original)
            print(serialize({"context": line.context,
                             "speaker": speaker_context(line.context["speaker_id"], database.characters),
                             "addressee": None, "referent": None}))
        elif args.command == "apply":
            if root is not None and args.workspace.resolve().is_relative_to(root):
                raise ValueError("o workspace deve ficar fora da instalação")
            report = apply_translations(talk, args.workspace, read_json(args.payload), args.allow_replace)
            print(serialize(report))
            if report["rejected"]:
                raise SystemExit(1)
        elif args.command == "diff-dialogue":
            previous = adapter(args.accepted_source.read_bytes())
            print(serialize(plan_dialogue_update(previous, talk, args.workspace)))
        elif args.command == "inspect":
            if talk.rebuild({}) != source:
                raise ValueError("falha na recodificação do original")
            print(f"{len(talk.records)} registros ou membros, {len(talk.lines)} linhas em inglês")
        elif args.command == "export-dialogue":
            destination = new_output(args.output, root)
            with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
                staged = Path(staging) / "dialogue"
                export_rows(talk, staged)
                staged.rename(destination)
        elif args.command in {"check", "status", "build-dialogue"}:
            edits = read_workspace(talk, args.workspace)
            if args.command == "build-dialogue":
                destination = new_output(args.output, root or args.workspace.resolve())
                patch = build_dialogue_patch(talk, edits)
                with destination.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(serialize(patch) + "\n")
            else:
                talk.rebuild(edits)
                print(f"{len(edits)} aprovados, {len(talk.lines) - len(edits)} pendentes")
        else:
            destination = new_output(args.output, root)
            result = apply_patch(talk, read_json(args.patch))
            with destination.open("xb") as stream:
                stream.write(result)
    except (OSError, ValueError, TypeError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
