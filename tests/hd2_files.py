"""Builds small Hidden & Dangerous 2 files for the tests: nothing here comes from the game."""
import struct

IDENTITY = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
STAMP = bytes(range(8))


def text(s):
    return bytes([len(s)]) + s


def box(lo=(0, 0, 0), hi=(1, 2, 3)):
    return struct.pack("<8f", *lo, 9, *hi, 9)


def material(flags=0x40000, texture=b"wood.bmp", env=None, alpha=None, anim=None, specular=0.0):
    out = struct.pack("<I16f2f", flags, .1, .2, .3, 9, .4, .5, .6, 9, specular, 0, 0, 9, .7, .8, .9, 9, 20, .5)
    if env is not None:
        out += struct.pack("<f", .25) + text(env)
    out += text(texture)
    if alpha is not None:
        out += text(alpha)
    return out + (struct.pack("<2B4i", *anim) if anim else b"")


def frame(kind, data=b"", visual=None, flags=0x0800, parent=0, name=b"frame", properties=b"", scale=(1, 1, 1)):
    out = bytes([kind])
    if visual is not None:
        out += struct.pack("<BH", visual, flags)
    out += struct.pack("<H", parent)
    if kind == 14:
        return out
    return out + struct.pack("<3f4f3ffB", 1, 2, 3, .1, .2, .3, .9, *scale, 1, 0x3D) + text(name) + text(properties) + data


def vertex(i):
    return struct.pack("<8f", i, i * i % 7, -i, 0, 1, 0, i / 10, i / 20)


def level(count=4, faces=((0, 1, 2), (1, 2, 3)), mat=1, distance=0.0, extra=0, uvs=None):
    out = struct.pack("<fI", distance, extra)
    if uvs is None:
        out += struct.pack("<H", count) + b"".join(vertex(i) for i in range(count))
    else:
        out += struct.pack("<H", 0xFFFF) + b"".join(struct.pack("<2f", *uv) for uv in uvs)
    out += bytes({0: 0, 1: 4, 2: 8, 3: 12, 4: 16, 8: 24}[extra] * count)
    return out + struct.pack("<BH", 1, len(faces)) + b"".join(struct.pack("<3H", *f) for f in faces) + struct.pack("<H", mat)


def mesh(*levels, shares=0):
    return struct.pack("<H", shares) if shares else struct.pack("<HB", 0, len(levels)) + b"".join(levels)


def skin(parents, matrices, *weights):
    """weights: for each level the (joint, parent's weight x 256) of its first vertices"""
    out = bytes([len(parents)]) + box() + bytes(parents)
    for m in matrices:
        out += struct.pack("<16f", *m) + box((-1, -1, -1), (1, 1, 3))
    for w in weights:
        out += struct.pack("<I", len(w)) + b"".join(bytes(x) for x in w)
    return out


def joint(index, parent, name=b"joint"):
    return frame(10, struct.pack("<i", index), parent=parent, name=name)


def model(materials=(), frames=(), animation=0, version=41):
    return (b"4DS\0" + struct.pack("<H", version) + STAMP + struct.pack("<H", len(materials)) + b"".join(materials)
            + struct.pack("<H", len(frames)) + b"".join(frames) + bytes([animation]))


def animation(tracks, length=50, version=122):
    """tracks: {name: {kind: [(time, value)]}} with rotations as x, y, z, w"""
    block = bytearray(struct.pack("<2H", len(tracks), length) + bytes(8 * len(tracks)))
    places = []
    for track in tracks.values():
        block += bytes(-len(block) % 16)
        places.append(len(block))
        block += struct.pack("<I", sum(track))
        for kind in (4, 2, 8, 16, 32):
            if kind not in track:
                continue
            keys = track[kind]
            block += struct.pack("<H", len(keys)) + b"".join(struct.pack("<H", t) for t, _ in keys)
            if kind != 16:
                block += bytes(-len(block) % (16 if kind == 4 else 4))
            texts = b""
            for _, v in keys:
                if kind == 32:
                    block += struct.pack("<I", len(texts))
                    texts += v + b"\0"
                else:
                    block += struct.pack("<H", v) if kind == 16 else struct.pack("<%df" % len(v), *v)
            block += texts
    for i, name in enumerate(tracks):
        struct.pack_into("<2I", block, 4 + 8 * i, len(block), places[i])
        block += name + b"\0"
    return b"5DS\0" + struct.pack("<H", version) + STAMP + struct.pack("<I", len(block)) + bytes(block)


def shadow():
    return (b"6DS\0" + struct.pack("<H", 12) + STAMP + struct.pack("<3H", 3, 3, 1)
            + struct.pack("<12f", 1, 2, 3, 9, 4, 5, 6, 9, 7, 8, 9, 9) + struct.pack("<3H", 0, 1, 2)
            + struct.pack("<2i", 3, 1) + text(b"body"))


def bmp(bits=8, compression=0):
    colors = 256 if bits == 8 else 0
    offset = 54 + 4 * colors
    row = bytes((4 * bits // 8 + 3) // 4 * 4)
    return (b"BM" + struct.pack("<IHHI", offset + 4 * len(row), 0, 0, offset)
            + struct.pack("<IiiHHIIiiII", 40, 4, 4, 1, bits, compression, 0, 0, 0, colors, 0) + bytes(4 * colors) + row * 4)


def chunk(kind, *parts):
    content = b"".join(parts)
    return struct.pack("<HI", kind, 6 + len(content)) + content


def effect(number, name=None, position=(1, 2, 3)):
    return chunk(1000, struct.pack("<16fI", *IDENTITY[:12], *position, 1, number), chunk(1001, name + b"\0") if name else b"")


def placed(name, model=None, kind=9, position=None, rotation=None, scale=None, parent=None):
    """An object of a scene2.bin; the rotation is w, x, y, z."""
    parts = [chunk(0x4011, struct.pack("<I", kind)), chunk(0x10, name + b"\0")]
    for part, values in ((0x20, position), (0x22, rotation), (0x2D, scale)):
        if values:
            parts.append(chunk(part, struct.pack("<%df" % len(values), *values)))
    if model:
        parts.append(chunk(0x2012, model + b"\0"))
    if parent:
        parts.append(chunk(0x4020, chunk(0x10, parent + b"\0")))
    return chunk(0x4010, *parts)


def scene2(*objects):
    return chunk(0x4C53, chunk(0x0001, bytes(8)), chunk(0x4000, *objects))


def face(flags, frame, corners, normal=(0, -1, 0), d=0):
    return struct.pack("<4I4f", flags | 5, *(frame << 16 | c for c in corners), *normal, d)


# The simple shapes, each with the type in its flags; the numbers are all different to see where they go
def aabb(flags=0, frame=0):
    return struct.pack("<2I6f", flags | 0x81, frame, 1, 2, 3, 4, 5, 6)


def solid_box(flags=0, frame=0):
    return struct.pack("<2I14f32f", flags | 0x80, frame, 1, 2, 3, 4, 5, 6, 7, 8, 9, -1, 10, 11, 12, -1, *range(100, 132))


def pole(flags=0, frame=0):
    return struct.pack("<2I3f12x", flags | 0x84, frame, 1, 2, 3)


def rectangle(flags=0, frame=0):
    return struct.pack("<2I6f32f", flags | 0x83, frame, 1, 2, 3, 4, 5, 6, *range(100, 132))


def sphere(flags=0, frame=0):
    return struct.pack("<2I6f", flags | 0x82, frame, 9, -1, 1, 2, 3, -1)


CONVEX, CAPSULE = struct.pack("<I", 0x85) + bytes(0x21C), struct.pack("<I", 0x87) + bytes(0x8C)
TABLE_ORDER = ("faces", "aabbs", "boxes", "poles", "rectangles", "spheres", "convexes", "unused", "capsules")
KINDS = {"faces": 0, "boxes": 0x80, "aabbs": 0x81, "spheres": 0x82, "rectangles": 0x83, "poles": 0x84, "convexes": 0x85,
         "capsules": 0x87}


def collision(names=(), cells=None, size=(1, 1, 1), own=(), version=0x10005, **tables):
    """size: the columns, layers and rows, each 10 wide; cells: {(column, layer, row): (height, [(table, number)])}"""
    columns, layers, rows = size
    table = {k: tables.get(k, ()) for k in TABLE_ORDER}
    records = [struct.pack("<I", 1) + n + b"\0" for n in names]
    places, place = [], 24 + 4 * len(names)
    for record in records:
        places.append(place)
        place += len(record)
    out = b"GifC" + struct.pack("<5I", version, place, len(names), 0x21F, 0) + struct.pack("<%dI" % len(places), *places) + b"".join(records)
    out += struct.pack("<6f2i", 0, 0, 10 * columns, 10 * rows, 10, 10, columns, rows)
    out += struct.pack("<4fi5I", 20, 0, 10 * layers, 10, layers, *[7] * 5)
    for k in ("faces", "boxes", "aabbs", "spheres", "rectangles", "poles", None, "convexes", "unused", "capsules"):
        out += struct.pack("<iI", len(table[k]) if k else len(own), 7)
    out += bytes(12)
    for count, more in ((columns, 0), (layers, 0), (rows, 4)):
        out += struct.pack("<%df" % (count + 1 + more), *(10 * i for i in range(count + 1 + more)))
    out += b"".join(b"".join(table[k]) for k in TABLE_ORDER)
    out += b"".join(struct.pack("<4f", *v, 1) for v in own) + bytes(16)
    for row in range(rows):
        for layer in range(layers):
            for column in range(columns):
                height, entries = (cells or {}).get((column, layer, row), (-10000, []))
                out += struct.pack("<2I2f", len(entries), 7, height, -10000)
                for kind, i in entries:
                    out += struct.pack("<I", KINDS[kind] << 24 | len(table[kind][0]) * i)
    return out
