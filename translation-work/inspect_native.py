"""Read-only inspection and lossless reserialization for Disgaea 5 archives."""

import argparse
from pathlib import Path
import struct

HEADER = struct.Struct("<8sII")
MEMBER = struct.Struct("<32sIII")
MAGIC = b"NISPACK\0"
DECODE = bytes((((value >> 4) | ((value & 15) << 4)) ^ 15) for value in range(256))
ENCODE = bytes(sorted(range(256), key=DECODE.__getitem__))

ARCHIVES = (
    "Data/Start/Start_EN.dat",
    "Data/Database/Database_0.dat",
    "Data/Skit/Skit_0.dat",
)


def read_archive(data):
    decoded = data.translate(DECODE)
    if len(decoded) < HEADER.size:
        raise ValueError("cabeçalho NISPACK incompleto")
    magic, _, count = HEADER.unpack_from(decoded)
    table_end = HEADER.size + count * MEMBER.size
    if magic != MAGIC or table_end > len(decoded):
        raise ValueError("cabeçalho ou tabela NISPACK inválida")

    members = {}
    spans = []
    for position in range(HEADER.size, table_end, MEMBER.size):
        name, offset, size, _ = MEMBER.unpack_from(decoded, position)
        name = name.split(b"\0", 1)[0].decode("ascii")
        if not name or name in members or offset < table_end or offset + size > len(decoded):
            raise ValueError(f"entrada NISPACK inválida: {name!r}")
        members[name] = (offset, size)
        if size:
            spans.append((offset, offset + size))

    previous_end = table_end
    for start, end in sorted(spans):
        if start < previous_end:
            raise ValueError("entradas NISPACK sobrepostas")
        previous_end = end
    return decoded, members


def verify_archive(data):
    decoded, members = read_archive(data)
    # Preserve the original table, padding, metadata and physical member order.
    rebuilt = bytearray(decoded)
    for offset, size in members.values():
        rebuilt[offset:offset + size] = decoded[offset:offset + size]
    if rebuilt.translate(ENCODE) != data:
        raise ValueError("a recodificação alterou bytes nativos")
    return members


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        for relative in ARCHIVES:
            data = (args.game_root / relative).read_bytes()
            members = verify_archive(data)
            print(f"{relative}: {len(members)} membros, recodificação idêntica")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{relative}: {error}\n")


if __name__ == "__main__":
    main()
