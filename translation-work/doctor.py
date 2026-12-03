"""Read-only portability preflight for the dialogue toolkit."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
FILES = frozenset({
    "inspect_native.py", "talk.py", "toolkit.py", "doctor.py",
    "tests/test_dialogue.py", "sync_dialogue.py", "transactions.py",
    "tests/test_transactions.py", "skit.py", "tests/test_skit.py",
    "database.py", "tests/test_database.py", "string_pool.py",
    "package.py", "tests/test_package.py", "release.py", "tests/test_release.py",
    "release-sources.json", "native_package.py", "menu_texture.py", "menu-labels.json", "menu-release.json",
})


def canonical_digest(path):
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def verify_receipt(root=ROOT):
    receipt = json.loads((root / "toolchain.json").read_text(encoding="utf-8"))
    if set(receipt) != FILES:
        raise ValueError("inventário do toolkit inválido")
    for name, digest in receipt.items():
        if canonical_digest(root / name) != digest:
            raise ValueError(f"checksum divergente: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-check", action="store_true", help="teste local do desenvolvedor")
    args = parser.parse_args()
    try:
        if sys.version_info < (3, 10):
            raise ValueError("runtime incompatível: use Python 3.10 ou mais recente")
        system, machine = platform.system(), platform.machine().lower()
        if args.windows_check:
            if system != "Windows":
                raise ValueError("a opção --windows-check é exclusiva do Windows")
        elif system != "Linux" or machine not in {"aarch64", "arm64"}:
            raise ValueError(f"arquitetura não suportada neste modo: {system}/{machine}")
        verify_receipt()
        import unittest
        suite = unittest.TestSuite(
            unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern=pattern)
            for pattern in ("test_dialogue.py", "test_skit.py", "test_database.py")
        )
        if suite.countTestCases() == 0:
            raise ValueError("fixtures nativas não encontradas")
        if not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful():
            raise ValueError("falha ao analisar ou reconstruir a fixture de diálogo")
    except ImportError as error:
        parser.exit(1, f"dependência indisponível: {error}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Preflight de diálogo aprovado em {system}/{machine}.")


if __name__ == "__main__":
    main()
