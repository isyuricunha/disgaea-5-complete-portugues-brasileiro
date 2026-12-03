"""Pointer-backed player text in Disgaea 5 database members."""

from bisect import bisect_left
from collections import Counter
import struct

from talk import CONTROL, LANGUAGES, Line

# Record width, has native key, pointer stride, (field name, first pointer).
SCHEMAS = {
    "Skill.dat": (96, True, 4, (("name", 4), ("description", 28))),
    "StringListDataBase.dat": (44, True, 8, (("text", 8),)),
    "TownEditMessageDataBase.dat": (76, True, 4, (("line1", 16), ("line2", 36), ("line3", 56))),
    "WishDataBase.dat": (128, True, 4, (("name", 4), ("description", 24))),
    "WorldMapHelpDataBase.dat": (64, False, 4, (("name", 4), ("description", 24), ("text2", 44))),
    "DLC_DeliveryDataBase.dat": (120, True, 4, (("name", 16),) +
                                tuple((f"description{i + 1}", 36 + i * 20) for i in range(4))),
    "DLC_Delivery_HelpDataBase.dat": (24, True, 4, (("help", 4),)),
    "DLC_ShopDataBase.dat": (300, True, 8, (("name", 20), ("received", 220), ("not_received", 260)) +
                            tuple((f"description{i + 1}", 60 + i * 40) for i in range(4))),
    "ItemWorld_Room_CharDataDataBase": (80, True, 8, (("name", 8),)),
    "MakaiEdit_ExteriorPartsDataBase": (92, True, 4, (("name", 12), ("description", 32))),
    "MakaiEdit_TownEditCategoryDataB": (60, True, 8, (("name", 16),)),
    "MakaiSkillDataBase.dat": (80, True, 4, (("name", 4), ("description", 24))),
    "Makai_Invader_UniqueDataBase.da": (96, False, 4, (("name", 4), ("description", 24))),
    "Makai_InvaderaDataBase.dat": (148, False, 4, (("name", 4),)),
}
WORD = struct.Struct("<I")


class StringPool:
    pointer_base = 4

    def __init__(self, name, data):
        self.name = name
        self.data = data
        self.pointers = {}
        self.lines = {}
        self.edits = {}
        stride, keyed, step, groups = SCHEMAS[name]
        if len(data) < WORD.size:
            raise ValueError(f"cabeçalho truncado: {name}")
        self.count, = WORD.unpack_from(data)
        self.pool_start = 4 + self.count * stride
        if self.pool_start > len(data):
            raise ValueError(f"tabela de ponteiros truncada: {name}")
        starts = range(4, self.pool_start, stride)
        keys = [WORD.unpack_from(data, start)[0] if keyed else index
                for index, start in enumerate(starts)]
        totals = Counter(keys)
        occurrences = Counter()
        for record, key in zip(starts, keys):
            if name == "DLC_ShopDataBase.dat":
                self._read_pointer(record + 8)  # internal label, relocate without exposing
            if name == "MakaiEdit_ExteriorPartsDataBase":
                for language in range(5):
                    self._read_pointer(record + 52 + language * 4)
            occurrences[key] += 1
            identity = f"{key}" if totals[key] == 1 else f"{key}~{occurrences[key]}"
            for field, group in groups:
                pointers = [record + group + step * index for index in range(len(LANGUAGES))]
                positions = [self._read_pointer(pointer) for pointer in pointers]
                texts = {language: data[start:end].decode("utf-8")
                         for language, (start, end) in zip(LANGUAGES, positions, strict=True)}
                if not texts["en"].strip():
                    continue
                identifier = f"db:{name}:{identity}:{field}"
                start, end = positions[1]
                context = {"table": name, "field": field, "native_id": key,
                           "native_id_ambiguous": totals[key] > 1, "ordinal_identity": not keyed}
                self.lines[identifier] = Line(identifier, context, texts, start, end)
                self.edits[identifier] = pointers[1] - 4 if step == 8 else None
        self.pointer_counts = Counter(self.pointers.values())

    def _read_pointer(self, address):
        pointer, = WORD.unpack_from(self.data, address)
        start = pointer + self.pointer_base
        if (start < self.pool_start or start >= len(self.data)
                or (start > self.pool_start and self.data[start - 1] != 0)):
            raise ValueError(f"ponteiro fora do pool: {self.name} + {address:#x}")
        end = self.data.index(0, start)
        self.pointers[address] = start
        return start, end

    def validate(self, identifier, text):
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError(f"texto inválido: {identifier}")
        line = self.lines[identifier]
        if CONTROL.findall(line.translations["en"]) != CONTROL.findall(text):
            raise ValueError(f"marcação alterada: {identifier}")
        if self.pointer_counts[line.start] != 1:
            raise ValueError(f"ponteiro de texto compartilhado: {identifier}")
        return line, text.encode("utf-8")

    def rebuild(self, edits):
        changes = [
            (self.validate(key, text), key, text) for key, text in edits.items()
        ]
        changes.sort(key=lambda change: change[0][0].start)
        header = bytearray(self.data[:self.pool_start])
        parts = [header]
        starts = []
        deltas = [0]
        previous = self.pool_start
        for (line, encoded), identifier, text in changes:
            parts.extend((self.data[previous:line.start], encoded))
            starts.append(line.start)
            deltas.append(deltas[-1] + len(encoded) - (line.end - line.start))
            previous = line.end
            length_address = self.edits[identifier]
            if length_address is not None:
                WORD.pack_into(header, length_address, len(text))
        for address, position in self.pointers.items():
            shift = deltas[bisect_left(starts, position)]
            WORD.pack_into(header, address, position - self.pointer_base + shift)
        parts.append(self.data[previous:])
        return b"".join(parts)

class NameLists(StringPool):
    def __init__(self, data):
        self.name = "name.dat"
        self.data = data
        self.pointers = {}
        self.lines = {}
        self.edits = {}
        counts = struct.Struct("<30I")
        if len(data) < counts.size:
            raise ValueError("cabeçalho de name.dat truncado")
        sizes = counts.unpack_from(data)
        self.count = sum(sizes)
        self.pool_start = counts.size + self.count * WORD.size
        if self.pool_start > len(data):
            raise ValueError("tabela de nomes truncada")
        self.pointer_base = self.pool_start
        address = counts.size
        for group, size in enumerate(sizes):
            for index in range(size):
                start, end = self._read_pointer(address)
                address += WORD.size
                text = data[start:end].decode("utf-8")
                if group % len(LANGUAGES) != 1 or not text.strip():
                    continue
                identifier = f"db:name.dat:{group}:{index}"
                context = {"table": self.name, "name_list": group, "ordinal_identity": True}
                self.lines[identifier] = Line(identifier, context, {"en": text}, start, end)
                self.edits[identifier] = None
        self.pointer_counts = Counter(self.pointers.values())
