"""Little-endian integer helpers. Every number in a Civ VI save is little-endian."""

from __future__ import annotations

import struct

_U8 = struct.Struct("<B")
_U16 = struct.Struct("<H")
_U32 = struct.Struct("<I")
_I32 = struct.Struct("<i")


def u8(buf: bytes, pos: int) -> int:
    return _U8.unpack_from(buf, pos)[0]


def u16(buf: bytes, pos: int) -> int:
    return _U16.unpack_from(buf, pos)[0]


def u32(buf: bytes, pos: int) -> int:
    return _U32.unpack_from(buf, pos)[0]


def i32(buf: bytes, pos: int) -> int:
    return _I32.unpack_from(buf, pos)[0]


def pack_u32(value: int) -> bytes:
    return _U32.pack(value & 0xFFFFFFFF)


def pack_i32(value: int) -> bytes:
    return _I32.pack(value)


def fixed(value: int) -> float:
    """Civ VI stores many statistics as fixed-point numbers scaled by 256."""
    return value / 256
