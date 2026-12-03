"""Player-facing fields of verified fixed-record tables in Database_0.dat."""

from collections import Counter
import struct

from inspect_native import ENCODE, HEADER, MEMBER, read_archive
from string_pool import NameLists, SCHEMAS, StringPool
from talk import CONTROL, LANGUAGES, Line

NATIVE_PATH = "Data/Database/Database_0.dat"
# Record size, native key offset and format, localized groups
# (field purpose, offset of Japanese slot, byte width per language).
TABLES = {
    "char.dat": (908, 208, "<I", (("name", 248, 52), ("title", 508, 68))),
    "charhelp.dat": (1428, 0, "<I", tuple((f"line{i + 1}", 8 + i * 460, 92) for i in range(3))),
    "item.dat": (1120, 72, "<I", (("name", 89, 64), ("description", 409, 136))),
    "magic.dat": (1140, 0, "<I", (("description", 12, 148), ("name", 752, 48))),
    "CheatShopInformation.dat": (
        4304, 0, "<I", (("name", 4, 44), ("description1", 224, 68), ("description2", 564, 68))
        + tuple((f"explanation{i + 1}", 904 + i * 340, 68) for i in range(10)),
    ),
    "music.dat": (1048, 1036, "<h", (("title", 16, 44), ("description", 236, 160))),
    "charPersonal.dat": (348, 0, None, (("name", 7, 68),)),
    "Feature.dat": (448, 0, None, (("text", 5, 88),)),
    "SugorokuMapSetting.dat": (244, 0, None, (("name", 4, 20),)),
    "Curry.dat": (1692, 0, "<I", (("name", 4, 40), ("description", 432, 132),
                                    ("effects", 1092, 60), ("detail", 1392, 60))),
    "Ending.dat": (1108, 0, "<I", (("name", 4, 84), ("description", 424, 136))),
    "EventCg.dat": (1112, 0, "<I", (("name", 4, 84), ("description", 424, 136))),
    "EventViewer.dat": (484, 0, "<I", (("name", 6, 88),)),
    "GE.dat": (808, 0, "<I", (("name", 4, 44), ("description", 224, 116))),
    "Group.dat": (1092, 0, "<I", (("name", 4, 52),) +
                  tuple((f"description{i + 1}", 264 + i * 260, 52) for i in range(3))),
    "GroupHelp.dat": (664, 0, "<I", (("help", 4, 132),)),
    "HABIT.dat": (1072, 4, "<I", (("name", 10, 64), ("description", 330, 144))),
    "Makai.dat": (1380, 0, "<I", (("name", 4, 34),) +
                  tuple((f"description{i + 1}", 174 + i * 380, 76) for i in range(3))),
    "MakaiName.dat": (1864, 0, "<I",
                      tuple((f"word{i + 1}", 4 + i * 120, 24) for i in range(3)) +
                      tuple((f"description{i + 1}", 364 + i * 500, 100) for i in range(3))),
    "OverlordSkill.dat": (2128, 0, "<I", (("name", 4, 52),) +
                          tuple((f"description{i + 1}", 264 + i * 620, 124) for i in range(3))),
    "Quest.dat": (5636, 0, "<I", (("name", 4, 52), ("client", 4018, 148)) +
                  tuple((f"description{i + 1}", 318 + i * 740, 148) for i in range(5)) +
                  tuple((f"condition{i + 1}", 4800 + i * 260, 52) for i in range(3))),
    "QuestEnemy.dat": (1208, 0, "<I", (("name", 12, 52), ("title", 272, 68))),
    "SPC_Delivery.dat": (6116, 0, "<I", (("name", 16, 196), ("description", 996, 1024))),
    "SPC_Shop.dat": (17688, 0, "<I", (("name", 8, 196), ("description", 988, 1024),
                                        ("received", 10008, 768), ("not_received", 13848, 768)) +
                     tuple((f"detail{i + 1}", 6108 + i * 1300, 260) for i in range(3))),
    "SkitViewer.dat": (484, 0, "<I", (("name", 6, 88),)),
    "THIEF.dat": (232, 4, "<I", (("name", 10, 44),)),
    "Torture.dat": (888, 0, "<I", (("name", 4, 52), ("description", 264, 124))),
    "TownFuncCharCenter.dat": (384, 0, "<I", (("name", 32, 64),)),
    "Trophy.dat": (8768, 0, "<I", (("name", 4, 196), ("condition", 3564, 260)) +
                   tuple((f"flavor{i + 1}", 4864 + i * 1300, 260) for i in range(3))),
    "dungeon.dat": (336, 0, "<I", (("name", 73, 52),)),
    "news.dat": (2036, 0, "<I", (("text", 14, 404),)),
    "saveicon.dat": (200, 8, "<I", (("name", 14, 36),)),
    "senator.dat": (304, 0, "<H", (("name", 10, 52),)),
    "zukan.dat": (21288, 0, "<I", (("name", 4, 36),) +
                   tuple((f"page{i // 10 + 1}_line{i % 10 + 1}", 288 + i * 420, 84) for i in range(50))),
}
GENDER = {1: "male", 2: "female", 11: "male", 12: "female", 21: "male", 22: "female"}


class Database:
    native_path = NATIVE_PATH

    def __init__(self, original):
        self.original = original
        self.decoded, members = read_archive(original)
        self.records = {}
        self.lines = {}
        self.characters = {}
        self.members = members
        self.pools = {}
        self.pool_keys = {}
        for name, schema in TABLES.items():
            if name not in members:
                raise ValueError(f"tabela esperada ausente: {name}")
            self._load_table(name, *members[name], schema)

        for name in (*SCHEMAS, "name.dat"):
            if name not in members:
                raise ValueError(f"tabela esperada ausente: {name}")
            offset, length = members[name]
            payload = self.decoded[offset:offset + length]
            pool = NameLists(payload) if name == "name.dat" else StringPool(name, payload)
            self.pools[name] = pool
            self.records[name] = pool.count
            self.lines.update(pool.lines)
            self.pool_keys.update(dict.fromkeys(pool.lines, name))

    def _load_table(self, name, offset, length, schema):
        size, key_offset, key_format, fields = schema
        if length < 4:
            raise ValueError(f"cabeçalho truncado: {name}")
        count, = struct.unpack_from("<I", self.decoded, offset)
        if length != 4 + count * size:
            raise ValueError(f"tamanho incompatível da tabela {name}")
        self.records[name] = count
        starts = range(offset + 4, offset + length, size)
        keys = [struct.unpack_from(key_format, self.decoded, start + key_offset)[0]
                if key_format else index for index, start in enumerate(starts)]
        totals = Counter(keys)
        occurrences = Counter()
        for start, key in zip(starts, keys):
            occurrences[key] += 1
            identity = f"{key}" if totals[key] == 1 else f"{key}~{occurrences[key]}"
            context = {"table": name, "native_id": key, "native_id_ambiguous": totals[key] > 1,
                       "ordinal_identity": key_format is None}
            if name == "char.dat":
                kind = self.decoded[start + 888]
                context.update(character_kind=kind, subject_gender=GENDER.get(kind),
                               gender_evidence="char.dat record byte 888")
            for field, layout, width in fields:
                texts = {}
                for position, language in enumerate(LANGUAGES):
                    edge = start + layout + position * width
                    raw = self.decoded[edge:edge + width]
                    text, separator, _ = raw.partition(b"\0")
                    if not separator:
                        raise ValueError(f"campo sem terminador: {name}:{identity}:{field}:{language}")
                    texts[language] = text.decode("utf-8")
                if not texts["en"].strip():
                    continue
                first = start + layout + width
                identifier = f"db:{name}:{identity}:{field}"
                metadata = dict(context, field=field, max_utf8_bytes=width - 1)
                self.lines[identifier] = Line(identifier, metadata, texts, first, first + width)
                if name == "char.dat" and field == "name" and totals[key] == 1:
                    self.characters[key] = dict(context, name=texts["en"])

    def validate_edit(self, identifier, text):
        if identifier in self.pool_keys:
            return self.pools[self.pool_keys[identifier]].validate(identifier, text)
        if identifier not in self.lines:
            raise ValueError(f"campo de banco desconhecido: {identifier}")
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError(f"texto inválido: {identifier}")
        line = self.lines[identifier]
        if CONTROL.findall(text) != CONTROL.findall(line.translations["en"]):
            raise ValueError(f"marcação alterada: {identifier}")
        encoded = text.encode("utf-8")
        width = line.end - line.start
        if len(encoded) >= width:
            raise ValueError(f"limite de {width - 1} bytes UTF-8 excedido: {identifier}")
        return line, encoded.ljust(width, b"\0")

    def rebuild(self, edits):
        result = bytearray(self.decoded)
        pooled = {}
        for identifier, text in edits.items():
            if identifier in self.pool_keys:
                pooled.setdefault(self.pool_keys[identifier], {})[identifier] = text
            else:
                line, replacement = self.validate_edit(identifier, text)
                result[line.start:line.end] = replacement
        if pooled:
            replacements = {name: self.pools[name].rebuild(changes) for name, changes in pooled.items()}
            result = self._repack(result, replacements)
        return result.translate(ENCODE)

    def _repack(self, original, replacements):
        alignment = 2048
        physical = sorted(self.members.items(), key=lambda item: item[1][0])
        first = physical[0][1][0]
        if first % alignment:
            raise ValueError("primeiro membro de banco sem alinhamento")
        output = bytearray(original[:first])
        positions = {}
        previous = first
        for name, (start, length) in physical:
            expected = (previous + alignment - 1) // alignment * alignment
            if start != expected or any(original[previous:start]):
                raise ValueError(f"preenchimento de arquivo incompatível antes de {name}")
            output.extend(bytes(-len(output) % alignment))
            payload = replacements.get(name, original[start:start + length])
            positions[name] = len(output), len(payload)
            output.extend(payload)
            previous = start + length
        if previous != len(original):
            raise ValueError("dados não identificados após o último membro")
        for index, name in enumerate(self.members):
            struct.pack_into("<II", output, HEADER.size + index * MEMBER.size + 32, *positions[name])
        return output


def speaker_context(speaker_id, characters):
    if speaker_id is None or speaker_id == 65535:
        return {"status": "unspecified"}
    if 1 <= speaker_id <= 9:
        return {"status": "dynamic_party_member", "party_slot": speaker_id}
    if speaker_id not in characters:
        return {"status": "unknown", "native_id": speaker_id}
    entry = characters[speaker_id]
    return {
        "status": "matched_character_id", "native_id": speaker_id,
        "name": entry["name"], "speaker_gender": entry["subject_gender"],
        "evidence": entry["gender_evidence"],
    }
