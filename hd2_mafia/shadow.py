"""Converts .6ds shadows: Hidden & Dangerous 2's version 12 to Mafia's version 2, whose vertices have 3 floats, not 4."""
import struct

from .binary import Reader, drop_w, pack_string

VERSION = 12
MAFIA_VERSION = 2


def convert_shadow(data):
    r = Reader(data)
    stamp = r.header(b"6DS", VERSION, MAFIA_VERSION)
    vertices, indices, parts = r.take("3H")
    out = b"6DS\0" + struct.pack("<H", MAFIA_VERSION) + stamp + struct.pack("<3H", vertices, indices, parts)
    out += drop_w(r.raw(16 * vertices)) + r.raw(2 * indices)
    for _ in range(parts):
        out += r.raw(8) + pack_string(r.string())          # the vertex and face count, the frame's name
    return out
