"""Fixed-width multilingual fields in the PC Skit_0.dat archive."""

import re
import struct

from inspect_native import ENCODE, read_archive
from talk import CONTROL, LANGUAGES, Line, digest

NATIVE_PATH = "Data/Skit/Skit_0.dat"
HEADER_BYTES = 90
RECORD_BYTES = 2912
TEXT_OFFSET = 1472
SLOT_BYTES = 96
SLOTS = 3


class Skit:
    native_path = NATIVE_PATH

    def __init__(self, original):
        self.original = original
        self.decoded, members = read_archive(original)
        self.records = members
        self.lines = {}
        if not members:
            raise ValueError("arquivo de conversas especiais vazio")
        for name, (offset, length) in members.items():
            if not re.fullmatch(r"skit[0-9]+\.dat", name):
                raise ValueError(f"membro de conversa especial desconhecido: {name}")
            self._load_member(name, offset, length)

    def _load_member(self, name, offset, length):
        if length < HEADER_BYTES:
            raise ValueError(f"cabeçalho de conversa especial truncado: {name}")
        count, = struct.unpack_from("<I", self.decoded, offset)
        if length != HEADER_BYTES + count * RECORD_BYTES:
            raise ValueError(f"tamanho incompatível de conversa especial: {name}")
        scene_code = self.decoded[offset + 4:offset + 12].split(b"\0", 1)[0].decode("ascii")
        for index in range(count):
            record = offset + HEADER_BYTES + index * RECORD_BYTES
            for slot in range(SLOTS):
                start = record + TEXT_OFFSET + slot * len(LANGUAGES) * SLOT_BYTES
                texts = {}
                for position, language in enumerate(LANGUAGES):
                    field_start = start + position * SLOT_BYTES
                    raw = self.decoded[field_start:field_start + SLOT_BYTES]
                    text, terminator, padding = raw.partition(b"\0")
                    if not terminator or any(padding):
                        raise ValueError(f"campo {language} sem preenchimento válido: {name}:{index}:{slot}")
                    texts[language] = text.decode("utf-8")
                if texts["en"].strip():
                    identifier = f"skit:{name}:{index}:{slot}"
                    english = start + SLOT_BYTES
                    context = {
                        "skit": name, "scene_code": scene_code, "command": index,
                        "line": slot, "native_context": digest(self.decoded[record:record + TEXT_OFFSET]),
                        "speaker_id": None,
                    }
                    self.lines[identifier] = Line(identifier, context, texts, english, english + SLOT_BYTES)

    def validate_edit(self, identifier, text):
        if identifier not in self.lines:
            raise ValueError(f"fala de conversa especial desconhecida: {identifier}")
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError(f"texto inválido: {identifier}")
        line = self.lines[identifier]
        if CONTROL.findall(text) != CONTROL.findall(line.translations["en"]):
            raise ValueError(f"marcação alterada: {identifier}")
        encoded = text.encode("utf-8")
        if len(encoded) >= SLOT_BYTES:
            raise ValueError(f"limite de {SLOT_BYTES - 1} bytes UTF-8 excedido: {identifier}")
        return line, encoded.ljust(SLOT_BYTES, b"\0")

    def rebuild(self, edits):
        result = bytearray(self.decoded)
        for identifier, text in edits.items():
            line, replacement = self.validate_edit(identifier, text)
            result[line.start:line.end] = replacement
        return result.translate(ENCODE)
