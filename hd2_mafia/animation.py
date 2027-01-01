"""Converts .5ds animations: Hidden & Dangerous 2's version 122 to Mafia's version 20.

Both have the same tracks. Mafia's rotations start with w, and only Hidden & Dangerous 2 aligns them to 16 bytes, so every
offset changes. The layout of version 122 is described in OpenHD2's ls3df/docs/5ds_format.md.
"""
import struct

from .binary import ConversionError, Reader

VERSION = 122
MAFIA_VERSION = 20
POSITION, ROTATION, SCALE, NOTE, TEXT_NOTE = 2, 4, 8, 16, 32
TRACKS = ((ROTATION, 16), (POSITION, 12), (SCALE, 12), (NOTE, 2), (TEXT_NOTE, 4))


def aligned(pos, size):
    return (pos + size - 1) // size * size


def c_string(data, pos):
    end = data.find(b"\0", pos)
    if pos > len(data) or end < 0:
        raise ConversionError("a text past the end of the file")
    return data[pos:end]


def read_track(data, pos):
    r = Reader(data)
    r.pos = pos
    flags = r.take("I")
    if flags & ~(POSITION | ROTATION | SCALE | NOTE | TEXT_NOTE):
        raise ConversionError("unknown track flags 0x%x" % flags)
    sections = []
    for kind, size in TRACKS:
        if not flags & kind:
            continue
        count = r.take("H")
        times = r.raw(2 * count)
        if kind != NOTE:
            r.pos = aligned(r.pos, 16 if kind == ROTATION else 4)
        values = r.raw(size * count)
        if kind == TEXT_NOTE:
            # The texts' offsets count from the end of the offsets
            values = [c_string(data, r.pos + offset) for offset in struct.unpack("<%dI" % count, values)]
        sections.append((kind, times, values))
    return flags, sections


def write_track(out, flags, sections):
    out += struct.pack("<I", flags)
    for kind, times, values in sections:
        out += struct.pack("<H", len(times) // 2) + times
        if kind != NOTE:
            out += bytes(-len(out) % 4)
        if kind == ROTATION:
            values = b"".join([values[i + 12:i + 16] + values[i:i + 12] for i in range(0, len(values), 16)])
        elif kind == TEXT_NOTE:
            texts = b"".join(text + b"\0" for text in values)
            offsets, pos = [], 0
            for text in values:
                offsets.append(pos)
                pos += len(text) + 1
            values = struct.pack("<%dI" % len(offsets), *offsets) + texts
        out += values


def convert_animation(data):
    r = Reader(data)
    stamp = r.header(b"5DS", VERSION, MAFIA_VERSION)
    r.take("I")                     # (one shipped file, m_L3_bed02Crash.5ds, gives more than it has)
    body = data[r.pos:]
    r = Reader(body)
    count, length = r.take("2H")
    table = [r.take("2I") for _ in range(count)]
    out = bytearray(4 + 8 * count)
    struct.pack_into("<2H", out, 0, count, length)
    places = []
    for _, track in table:
        out += bytes(-len(out) % 4)
        places.append(len(out))
        write_track(out, *read_track(body, track))
    for i, (name, _) in enumerate(table):
        struct.pack_into("<2I", out, 4 + 8 * i, len(out), places[i])
        out += c_string(body, name) + b"\0"
    return b"5DS\0" + struct.pack("<H", MAFIA_VERSION) + stamp + struct.pack("<I", len(out)) + bytes(out)
