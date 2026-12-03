"""Recoverable replacements of local translation workspace files."""

from contextlib import closing, contextmanager
from pathlib import Path
import os
import re
import shutil
import sqlite3
import tempfile

from talk import digest

MAX_SNAPSHOTS = 10
MAX_BYTES = 512 * 1024 * 1024
TARGET = re.compile(r"(?:batch-[0-9]{4,}\.jsonl|manifest\.json|source-diff\.json|accepted-(?:talk|skit|database)\.dat)")


def target_path(root, name):
    if not TARGET.fullmatch(name):
        raise ValueError(f"arquivo fora do inventário transacional: {name}")
    path = root / name
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"destino transacional inválido: {path}")
    return path


def read_existing(path):
    return path.read_bytes() if path.exists() else None


def checksum(data):
    return digest(data) if data is not None else None


def replace(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        sync_directory(path.parent)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".translation-stage-", delete=False) as staged:
        temporary = Path(staged.name)
        try:
            with staged:
                staged.write(data)
                staged.flush()
                os.fsync(staged.fileno())
            os.replace(temporary, path)
            sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def sync_directory(path):
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


@contextmanager
def operation_lock(path):
    if path.is_symlink():
        raise ValueError(f"lock simbólico inválido: {path}")
    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("outra operação está usando este workspace") from error
        yield


@contextmanager
def open_journal(root):
    root = root.resolve(strict=True)
    journal = root / ".translation-journal.sqlite"
    if journal.is_symlink():
        raise ValueError("journal simbólico inválido")
    with operation_lock(root / ".translation.lock"):
        connection = sqlite3.connect(journal)
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA synchronous=FULL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS generations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    state TEXT NOT NULL CHECK(state IN ('pending','complete'))
                );
                CREATE TABLE IF NOT EXISTS changes (
                    generation INTEGER NOT NULL REFERENCES generations(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    previous BLOB,
                    previous_hash TEXT,
                    next_hash TEXT,
                    PRIMARY KEY(generation, name)
                );
            """)
            yield root, connection
        finally:
            connection.close()


def recover_locked(root, connection):
    pending = list(connection.execute("SELECT id FROM generations WHERE state='pending'"))
    if len(pending) > 1:
        raise ValueError("múltiplos journals pendentes")
    if not pending:
        return False
    generation = pending[0][0]
    rows = list(connection.execute(
        "SELECT name, previous, previous_hash, next_hash FROM changes WHERE generation=?",
        (generation,),
    ))
    if not rows:
        raise ValueError("journal pendente sem arquivos")
    for name, previous, expected, staged in rows:
        actual = checksum(read_existing(target_path(root, name)))
        if checksum(previous) != expected or actual not in (expected, staged):
            raise ValueError(f"recuperação recusada: bytes divergentes em {name}")
    for name, previous, expected, _ in rows:
        path = target_path(root, name)
        if checksum(read_existing(path)) != expected:
            replace(path, previous)
    with connection:
        connection.execute("DELETE FROM generations WHERE id=?", (generation,))
    return True


def assert_readable(root):
    journal = root / ".translation-journal.sqlite"
    if not journal.exists():
        return
    if journal.is_symlink():
        raise ValueError("journal simbólico inválido")
    with closing(sqlite3.connect(journal.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("SELECT 1 FROM generations WHERE state='pending'").fetchone():
            raise ValueError("transação interrompida ou em andamento: verifique o workspace")


def recover(root):
    if not (root / ".translation-journal.sqlite").is_file():
        return False
    with open_journal(root) as (root, connection):
        return recover_locked(root, connection)


def prune(connection, max_snapshots, max_bytes):
    snapshots = list(connection.execute("""
        SELECT generations.id, COALESCE(SUM(length(previous)), 0)
        FROM generations JOIN changes ON generations.id = changes.generation
        WHERE state='complete'
        GROUP BY generations.id ORDER BY generations.id DESC
    """))
    total = 0
    for index, (generation, size) in enumerate(snapshots):
        total += size
        if index >= max_snapshots or total > max_bytes:
            connection.execute("DELETE FROM generations WHERE id=?", (generation,))


def commit(root, expected, updates, *, max_snapshots=MAX_SNAPSHOTS, max_bytes=MAX_BYTES):
    """Expected values are SHA-256 digests (or None for an absent path)."""
    with open_journal(root) as (root, connection):
        if connection.execute("SELECT 1 FROM generations WHERE state='pending'").fetchone():
            raise ValueError("transação interrompida: execute recover antes de continuar")
        if not updates.keys() <= expected.keys():
            raise ValueError("alteração sem versão de origem")
        changed = {}
        for name, expected_hash in expected.items():
            previous = read_existing(target_path(root, name))
            if checksum(previous) != expected_hash:
                raise ValueError(f"arquivo alterado durante o planejamento: {name}")
            if name in updates and previous != updates[name]:
                changed[name] = previous
        if not changed:
            return False

        backup_bytes = sum(len(data) for data in changed.values() if data is not None)
        output_bytes = sum(len(updates[name]) for name in changed if updates[name] is not None)
        if max_snapshots < 1 or backup_bytes > max_bytes:
            raise ValueError(f"retenção insuficiente: backup precisa de {backup_bytes} bytes")
        required = 2 * backup_bytes + output_bytes + 4 * 1024 * 1024
        if shutil.disk_usage(root).free < required:
            raise ValueError(f"espaço insuficiente para transação: reserve {required} bytes")
        with connection:
            generation = connection.execute("INSERT INTO generations(state) VALUES ('pending')").lastrowid
            connection.executemany("INSERT INTO changes VALUES (?, ?, ?, ?, ?)", (
                (generation, name, previous, expected[name], checksum(updates[name]))
                for name, previous in changed.items()
            ))
        for name in changed:
            path = target_path(root, name)
            if checksum(read_existing(path)) != expected[name]:
                raise ValueError(f"arquivo alterado antes da gravação: {name}")
            replace(path, updates[name])
        for name in changed:
            if checksum(read_existing(target_path(root, name))) != checksum(updates[name]):
                raise ValueError(f"gravação não validada: {name}")
        with connection:
            connection.execute("UPDATE generations SET state='complete' WHERE id=?", (generation,))
            prune(connection, max_snapshots, max_bytes)
        return True
