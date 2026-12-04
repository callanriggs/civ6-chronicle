import os

import pytest

from civ6chronicle.save import container as c
from civ6chronicle.save.container import SaveContainer, SaveFormatError, compress_body, decompress_body

from .builders import h_int, h_string, h_utf16, save_file


def test_roundtrip_small_body():
    body = b"hello civ" * 100
    raw = b"MOD_TITLE" + compress_body(body)
    assert decompress_body(raw) == body


def test_roundtrip_multi_chunk_body():
    body = os.urandom(200_000)  # incompressible -> several 64 KiB chunks
    assert decompress_body(compress_body(body)) == body


def test_rejects_non_save():
    with pytest.raises(SaveFormatError):
        SaveContainer.from_bytes(b"NOPE" + b"\0" * 100)


def test_header_entries():
    header = (
        h_string(c.KEY_GAME_SPEED, "GAMESPEED_EPIC")
        + h_string(
            c.KEY_MAP_SCRIPT,
            '{"LOC_MAP":[{"locale":"de_DE","text":"Kontinente"},{"locale":"en_US","text":"Continents|Continent"}]}',
        )
        + h_utf16(c.KEY_SAVE_NAME, "AutoSave_0042")
        + h_int(c.KEY_PLAYER_SLOT, 7)
    )
    save = SaveContainer.from_bytes(save_file(header, b"body"))
    assert save.body == b"body"
    assert save.header_string(c.KEY_GAME_SPEED) == "GAMESPEED_EPIC"
    assert save.header_localized(c.KEY_MAP_SCRIPT) == "Continents"
    assert save.header_utf16(c.KEY_SAVE_NAME) == "AutoSave_0042"
    assert [v for _, v in save.header_ints(c.KEY_PLAYER_SLOT)] == [7]
    assert save.header_string(c.KEY_DIFFICULTY) is None
