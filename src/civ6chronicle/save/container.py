"""The outer ``.Civ6Save`` container: header entries and the main compressed block.

Layout (verified on game version 1.0.12.54):

* ``CIV6`` magic, then a header made of typed key/value entries::

      [u32 key hash][u32 type][payload]

  Type 2 is an integer (12-byte payload, value in the last 4 bytes). Types 4/5 are
  strings (``u16 length``, 6 flag bytes, then the bytes including a NUL). Type 6
  is a UTF-16 string. The header holds game settings and one block of entries
  per player slot.
* Some small zlib streams, then the last ``MOD_TITLE`` string.
* The main block: zlib data split into chunks, each prefixed by its ``u32`` length.
  Chunks are 64 KiB except the last; the stream ends with a ``00 00 FF FF`` sync
  flush. Decompressed, it holds nearly all game state (~10-30 MB).

Credit: the decompression approach comes from Civ6EGRM (SamuelH91, MIT) and
civ6save-editing (lucienmaloney).
"""

from __future__ import annotations

import json
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

from .binary import i32, pack_u32, u16, u32

MAGIC = b"CIV6"
CHUNK = 64 * 1024

# Header keys (32-bit hashes of the game's internal setting names).
KEY_GAME_SPEED = 0x05D9B099
KEY_MAP_SIZE = 0x0B835C40
KEY_DIFFICULTY = 0x7FB416A8
KEY_GAME_VERSION = 0x3A0545DA
KEY_SAVE_NAME = 0x1E4C13B0
KEY_MAP_SCRIPT = 0x584C6027
KEY_LOCAL_LEADER = 0x6BB7B2A1
KEY_PLAYER_SLOT = 0x1A96522F
KEY_CIV_ADJECTIVE = 0x6288EB31
KEY_CIV_TYPE = 0x9D5E5C2F
KEY_LEADER_TYPE = 0xE8CD5E5F

TYPE_INT = 2
TYPE_STRING = 5
TYPE_UTF16 = 6


class SaveFormatError(ValueError):
    """The file is not a Civ VI save, or its layout is not what we expect."""


@dataclass(frozen=True)
class SaveContainer:
    path: Path | None
    header: bytes
    body: bytes

    @classmethod
    def load(cls, path: str | Path) -> SaveContainer:
        path = Path(path)
        return cls.from_bytes(path.read_bytes(), path)

    @classmethod
    def from_bytes(cls, raw: bytes, path: Path | None = None) -> SaveContainer:
        if raw[:4] != MAGIC:
            raise SaveFormatError("not a Civ VI save (missing CIV6 magic)")
        header_end = raw.rfind(b"MOD_TITLE")
        if header_end < 0:
            raise SaveFormatError("no MOD_TITLE marker found")
        return cls(path=path, header=raw[:header_end], body=decompress_body(raw, header_end))

    # -- header access ---------------------------------------------------

    def header_strings(self, key: int) -> list[tuple[int, str]]:
        """Every type-5 string entry with this key, as (offset, text)."""
        return find_strings(self.header, key)

    def header_string(self, key: int) -> str | None:
        found = self.header_strings(key)
        return found[0][1] if found else None

    def header_utf16(self, key: int) -> str | None:
        m = re.search(re.escape(pack_u32(key) + pack_u32(TYPE_UTF16)), self.header)
        if not m:
            return None
        pos = m.end()
        length = u16(self.header, pos)
        return self.header[pos + 8 : pos + 8 + length * 2].decode("utf-16-le", "replace").rstrip("\0 ")

    def header_ints(self, key: int) -> list[tuple[int, int]]:
        """Every type-2 integer entry with this key, as (offset, value)."""
        needle = re.escape(pack_u32(key) + pack_u32(TYPE_INT))
        return [(m.start(), i32(self.header, m.end() + 8)) for m in re.finditer(needle, self.header)]

    def header_localized(self, key: int, locale: str = "en_US") -> str | None:
        """Some header strings are JSON of every translation; pick one locale."""
        raw = self.header_string(key)
        if not raw or not raw.startswith("{"):
            return raw
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return raw
        for variants in data.values():
            for variant in variants:
                if variant.get("locale") == locale:
                    return str(variant.get("text", "")).split("|")[0]
        return None


def find_strings(buf: bytes, key: int) -> list[tuple[int, str]]:
    needle = re.escape(pack_u32(key) + pack_u32(TYPE_STRING))
    out = []
    for m in re.finditer(needle, buf):
        pos = m.end()
        length = u16(buf, pos)
        text = buf[pos + 8 : pos + 8 + length].rstrip(b"\0").decode("utf-8", "replace")
        out.append((m.start(), text))
    return out


def decompress_body(raw: bytes, search_from: int = 0) -> bytes:
    """Decompress the main block that follows the last ``MOD_TITLE``."""
    start = raw.find(b"\x78\x9c", search_from)
    if start < 4:
        raise SaveFormatError("main zlib block not found")

    data = bytearray()
    pos = start - 4
    while pos + 4 <= len(raw):
        length = u32(raw, pos)
        if length == 0 and data:
            break
        if length == 0 or length > CHUNK or pos + 4 + length > len(raw):
            raise SaveFormatError(f"bad chunk length {length} at offset {pos}")
        data += raw[pos + 4 : pos + 4 + length]
        pos += 4 + length
        if length < CHUNK:
            break

    try:
        # Sync-flushed stream with no final block: decompressobj tolerates that.
        return zlib.decompressobj().decompress(bytes(data))
    except zlib.error as exc:
        raise SaveFormatError(f"main block failed to decompress: {exc}") from exc


def compress_body(body: bytes) -> bytes:
    """Inverse of :func:`decompress_body`, used to build test fixtures."""
    comp = zlib.compressobj()
    data = comp.compress(body) + comp.flush(zlib.Z_SYNC_FLUSH)
    out = bytearray()
    for i in range(0, len(data), CHUNK):
        piece = data[i : i + CHUNK]
        out += pack_u32(len(piece)) + piece
    if len(data) % CHUNK == 0:  # the reader stops at the first short chunk
        out += pack_u32(0)
    return bytes(out)
