"""Dialogue adapter for Disgaea 5 Complete for PC.

Format reference: https://github.com/eraser4521/D5ModKit/blob/main/d5lib/talk.py
"""

from collections import Counter
from dataclasses import dataclass
import hashlib
import re
import struct

from inspect_native import DECODE, ENCODE

NATIVE_PATH = "Data/Script/talk.dat"
# Operand widths in bytes, excluding the opcode and variable-length text.
WIDTHS = {
    0x00: 0, 0x01: 0, 0x02: 0, 0x03: 0, 0x04: 5, 0x05: 2, 0x06: 4,
    0x07: 2, 0x08: 3, 0x09: 2, 0x0A: 2, 0x0B: 3, 0x0C: 3, 0x0D: 4,
    0x0E: 5, 0x14: 1, 0x18: 5, 0x1E: 3, 0x22: 5, 0x28: 1, 0x2C: 5,
    0x32: 1, 0x64: 3, 0x65: 3, 0x6E: 3, 0x6F: 3, 0x70: 3, 0x71: 3,
    0x72: 3, 0x73: 3, 0xC9: 1, 0xFA: 1, 0xFD: 0, 0xFE: 0, 0xFF: 0,
}
LANGUAGES = ("ja", "en", "fr", "zh", "ko")
CONTROL = re.compile(r"<[^<>\n]+>|\{[^{}\n]+\}|%(?:\d+\$)?[sdif%]|\\[nr]")


def digest(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Line:
    identifier: str
    context: dict
    translations: dict
    start: int
    end: int


class Talk:
    native_path = NATIVE_PATH

    def __init__(self, original):
        self.original = original
        self.decoded = original.translate(DECODE)
        if len(self.decoded) < 8:
            raise ValueError("cabeçalho de talk.dat incompleto")
        copies, count = struct.unpack_from("<II", self.decoded)
        self.base = 8 + count * 56
        if not count or copies != count or self.base >= len(self.decoded):
            raise ValueError("tabela de cenas de talk.dat inválida")
        self.records = tuple(range(8, self.base, 56))
        self.starts = tuple(
            self.base + struct.unpack_from("<I", self.decoded, record)[0]
            for record in self.records
        )
        ends = self.starts[1:] + (len(self.decoded),)
        if self.starts[0] != self.base or any(a >= b for a, b in zip(self.starts, ends)):
            raise ValueError("offsets de cenas sobrepostos ou fora do arquivo")

        self.lines = {}
        occurrences = Counter()
        for record, start, end in zip(self.records, self.starts, ends):
            header = self.decoded[record + 4:record + 56]
            scene, stage, phase, on, off = struct.unpack_from("<I4H", header)
            if max(on, off) > 10:
                raise ValueError("mais de dez condições em uma cena")
            # The offset is deliberately excluded. Identical selectors are positional.
            occurrences[header] += 1
            selector = digest(header)[:24]
            prefix = f"talk:{scene}:{stage}:{phase}:{selector}:{occurrences[header]}"
            context = {"scene": scene, "stage": stage, "phase": phase}
            for line in self._scene(start, end, prefix, context):
                if line.identifier in self.lines:
                    raise ValueError("identificador de fala duplicado")
                self.lines[line.identifier] = line

    def _scene(self, start, end, prefix, context):
        position = start
        pending = {}
        ordinal = 0
        context = dict(context, speaker_id=None, voice_id=None, nameplate_id=None)
        while position < end:
            opcode = self.decoded[position]
            position += 1
            if 0x78 <= opcode <= 0x7C:
                language = LANGUAGES[opcode - 0x78]
                if language in pending:
                    line = self._line(prefix, ordinal, context, pending)
                    if line:
                        ordinal += 1
                        yield line
                    pending = {}
                stop = self.decoded.find(b"\0", position, end)
                if stop < 0 or stop + 1 >= end or self.decoded[stop + 1] != 0:
                    raise ValueError(f"texto sem terminador em {position:#x}")
                pending[language] = (position, stop)
                position = stop + 2
                continue
            line = self._line(prefix, ordinal, context, pending)
            if line:
                ordinal += 1
                yield line
            pending = {}
            width = WIDTHS.get(opcode)
            if opcode == 0x14 and self.decoded[position:position + 1] == b"x":
                width = 0
            if width is None or position + width > end:
                raise ValueError(f"instrução inválida {opcode:#x} em {position - 1:#x}")
            field = {0x05: "speaker_id", 0x06: "voice_id", 0x08: "nameplate_id"}.get(opcode)
            if field:
                size = 4 if opcode == 0x06 else 2
                context[field] = int.from_bytes(self.decoded[position:position + size], "little")
            if opcode == 0x03:
                context["voice_id"] = None
            position += width
        line = self._line(prefix, ordinal, context, pending)
        if line:
            yield line

    def _line(self, prefix, ordinal, context, pending):
        if "en" not in pending:
            return None
        texts = {
            lang: self.decoded[start:end].decode("utf-8")
            for lang, (start, end) in pending.items()
        }
        start, end = pending["en"]
        return Line(f"{prefix}:{ordinal}", dict(context), texts, start, end)

    def validate_edit(self, identifier, text):
        if identifier not in self.lines:
            raise ValueError(f"fala desconhecida: {identifier}")
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError(f"texto inválido: {identifier}")
        line = self.lines[identifier]
        if CONTROL.findall(text) != CONTROL.findall(line.translations["en"]):
            raise ValueError(f"marcação alterada: {identifier}")
        return line, text.encode("utf-8")

    def rebuild(self, edits):
        replacements = []
        for identifier, text in edits.items():
            line, replacement = self.validate_edit(identifier, text)
            replacements.append((line.start, line.end, replacement))

        header = bytearray(self.decoded[:self.base])
        chunks = [header]
        previous = self.base
        delta = 0
        edits_by_position = iter(sorted(replacements))
        current = next(edits_by_position, None)
        for record, start, end in zip(self.records, self.starts, self.starts[1:] + (len(self.decoded),)):
            struct.pack_into("<I", header, record, start - self.base + delta)
            while current is not None and current[0] < end:
                left, right, replacement = current
                chunks.extend((self.decoded[previous:left], replacement))
                delta += len(replacement) - (right - left)
                previous = right
                current = next(edits_by_position, None)
        chunks.append(self.decoded[previous:])
        return b"".join(chunks).translate(ENCODE)
