"""Converts effects.bin, the particle effects that a mission always has: chunks, each with a matrix and an effect's number."""
import struct

from .binary import AlreadyMafia, ConversionError
from .mapping import LEAVE_OUT
from .scene import CHUNK_HEADER, chunks, text

CHUNK_MAFIA = 100
CHUNK_RELATIVE = 101                # Hidden & Dangerous 2's older version: matrices relative to the frames
CHUNK_WORLD = 201
CHUNK_EFFECT = 1000
CHUNK_FRAME_NAME = 1001
MATRIX = 64

NUMBERS = "effect numbers kept as they are, though Mafia's effects have other numbers (--effects changes them)"
DETACHED = "effects that no longer move with their frame"
LEFT_OUT = "effects left out as the --effects file says"


def pack_chunk(kind, content):
    return struct.pack("<HI", kind, CHUNK_HEADER + len(content)) + content


def convert_effects(data, numbers=None):
    """Returns (the converted file, warnings). `numbers`: Mafia's effect for some of Hidden & Dangerous 2's."""
    numbers = numbers or {}
    parts = list(chunks(data, 0, len(data)))
    if len(parts) != 1:
        raise ConversionError("not an effects.bin")
    version, start, end = parts[0]
    if version == CHUNK_MAFIA:
        raise AlreadyMafia("already in Mafia's format")
    if version not in (CHUNK_RELATIVE, CHUNK_WORLD):
        raise ConversionError("not an effects.bin of Hidden & Dangerous 2 (version %d)" % version)
    out, warnings = [], []
    for kind, a, b in chunks(data, start, end):
        if kind != CHUNK_EFFECT or b - a < MATRIX + 4:
            raise ConversionError("a wrong chunk (at 0x%x)" % a)
        effect = struct.unpack_from("<I", data, a + MATRIX)[0]
        if effect not in numbers:
            warnings.append((NUMBERS, effect))
        elif numbers[effect] is LEAVE_OUT:
            warnings.append((LEFT_OUT, effect))
            continue
        content = data[a:a + MATRIX] + struct.pack("<I", numbers.get(effect, effect))
        for inner, c, d in chunks(data, a + MATRIX + 4, b):
            if inner != CHUNK_FRAME_NAME:
                raise ConversionError("a wrong chunk (at 0x%x)" % c)
            name = text(data, c, d)
            if version == CHUNK_RELATIVE:
                content += pack_chunk(CHUNK_FRAME_NAME, name + b"\0")
            else:
                # The matrix is the world's here. Mafia has the effect's own flag for that or the frame's: only without
                # a frame is the place right for every effect.
                warnings.append((DETACHED, name))
            break
        out.append(pack_chunk(CHUNK_EFFECT, content))
    return pack_chunk(CHUNK_MAFIA, b"".join(out)), warnings
