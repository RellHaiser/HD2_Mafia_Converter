"""Finds the textures that converted models use and checks that Mafia can load them.

Both games take BMP and TGA files, so the files themselves need no conversion.
"""
import os
import struct


def index_folders(folders):
    """File name in lower case -> path, for all files below the folders; an earlier folder wins."""
    found = {}
    for folder in folders:
        for root, dirs, files in os.walk(folder):
            dirs.sort()
            for name in files:
                found.setdefault(name.lower(), os.path.join(root, name))
    return found


def problem(path, is_alpha=False):
    """Why Mafia cannot load the image as it should, or None."""
    with open(path, "rb") as f:
        head = f.read(54)
    extension = os.path.splitext(path)[1].lower()
    if head[:4] == b"DDS ":
        return "a DDS file (Mafia takes BMP and TGA)"
    if extension == ".bmp":
        if len(head) < 54 or head[:2] != b"BM":
            return "not a BMP file"
        offset, header_size, _, height, _, bits, compression = struct.unpack_from("<IIiiHHI", head, 10)
        colors, = struct.unpack_from("<I", head, 46)
        if compression:
            return "a compressed BMP"
        if height < 0:
            return "a BMP with its rows from the top"
        # Mafia reads the palette after 54 bytes and the pixels after the palette, whatever the header says
        if bits == 8:
            colors = colors or 256
        if header_size != 40 or offset != 54 + 4 * colors:
            return "a BMP with an unusual header"
    elif extension == ".tga":
        if len(head) < 18:
            return "not a TGA file"
        kind, bits = head[2], head[16]
        if (kind, bits) not in ((1, 8), (2, 16), (2, 24), (2, 32)):
            return "a TGA of type %d with %d bits (compressed or grey ones do not work)" % (kind, bits)
    else:
        return "not a BMP or TGA file"
    if bits not in (8, 16, 24, 32):
        return "an image with %d bits" % bits
    if is_alpha and bits not in (8, 24):
        return "an opacity map with %d bits (Mafia takes 8 or 24)" % bits
    return None
