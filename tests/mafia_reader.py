"""A strict reader of Mafia's formats, for the tests only.

It is written on its own, not with the converter's code, and follows what LS3DF 1.2 does when it loads a file. Whatever
would make the engine refuse a file, read past its end or crash is an error here.
"""
import struct
from types import SimpleNamespace as Record


class Stream:
    def __init__(self, data, pos=0):
        self.data, self.pos = data, pos

    def raw(self, size):
        assert 0 <= size <= len(self.data) - self.pos, "past the end at 0x%x" % self.pos
        self.pos += size
        return self.data[self.pos - size:self.pos]

    def get(self, fmt):
        v = struct.unpack("<" + fmt, self.raw(struct.calcsize("<" + fmt)))
        return v[0] if len(v) == 1 else v

    def text(self):
        return self.raw(self.get("B"))


def read_mesh(s, frames, materials):
    shared = s.get("H")
    if shared:
        assert shared <= len(frames), "shares a later mesh"
        assert frames[shared - 1].levels is not None, "shares no mesh"
        return frames[shared - 1].levels
    count, levels = s.get("B"), []
    assert count <= 10
    for _ in range(count):
        level = Record(distance=s.get("f"), count=s.get("H"), groups=[])
        assert level.count != 0xFFFF, "a texture level: LS3DF 1.2 does not draw it"
        level.vertices = [s.get("8f") for _ in range(level.count)]
        for _ in range(s.get("B")):
            faces = s.get("H")
            indices = struct.unpack("<%dH" % (3 * faces), s.raw(6 * faces))
            assert not indices or max(indices) < level.count, "a face past the vertices"
            material = s.get("H")
            assert material <= materials
            level.groups.append((indices, material))
        levels.append(level)
    return levels


def read_skin(s, levels):
    skins = []
    for level in levels:
        count = s.get("B")
        if not count:
            skins.append(None)
            continue
        assert count <= 64
        skin = Record(still=s.get("i"), box=s.get("6f"), joints=[])
        total = skin.still
        for _ in range(count):
            j = Record(matrix=s.get("16f"), alone=s.get("i"), shared=s.get("i"), blend=s.get("i"), box=s.get("6f"))
            j.weights = struct.unpack("<%df" % j.shared, s.raw(4 * j.shared))
            assert 0 <= j.blend <= count and j.alone >= 0
            total += j.alone + j.shared
            skin.joints.append(j)
        assert total == level.count, "the joints' vertices are not all vertices"
        skins.append(skin)
    return skins


def read_morph(s, levels):
    targets = s.get("B")
    if not targets:
        return None
    channels, count = s.get("B"), s.get("B")
    morph = Record(targets=targets, channels=channels, parts=[])
    for i in range(channels * count):
        n = s.get("H")
        part = Record(data=[], indices=None)
        if n:
            part.data = [s.get("6f") for _ in range(n * targets)]
            part.indices = struct.unpack("<%dH" % n, s.raw(2 * n)) if s.get("B") else tuple(range(n))
            assert max(part.indices) < levels[i // channels].count
        morph.parts.append(part)
    morph.bound = s.get("10f")
    return morph


def read_model(data):
    s = Stream(data)
    assert s.raw(4) == b"4DS\0" and s.get("H") == 29
    model = Record(stamp=s.raw(8), materials=[], frames=[])
    count = s.get("H")
    assert count <= 5000
    for _ in range(count):
        m = Record(flags=s.get("I"), ambient=s.get("3f"), diffuse=s.get("3f"), emissive=s.get("3f"), alpha=s.get("f"),
                   env=b"", alpha_map=b"", anim=None)
        if m.flags & 0x80000:
            m.env_alpha, m.env = s.get("f"), s.text()
        m.texture = s.text()
        if m.texture and m.flags & 0x40000000 and not m.flags & 0xA1000000:
            m.alpha_map = s.text()
        if m.flags & 0x4000000:
            m.anim = s.get("2B4i")
        model.materials.append(m)
    materials = count
    count = s.get("H")
    assert count <= 10000
    for i in range(count):
        f = Record(type=s.get("B"), visual=None, levels=None, skins=None, morph=None, name=b"")
        assert 1 <= f.type <= 17
        if f.type == 1:
            f.visual, f.visual_flags = s.get("B"), s.get("H")
            assert f.visual <= 8, "no such visual"
        f.parent = s.get("H")
        assert f.parent <= i
        model.frames.append(f)
        if f.type in (4, 14):                                   # the engine reads nothing of sounds and areas
            continue
        f.position, f.scale, f.rotation, f.flags = s.get("3f"), s.get("3f"), s.get("4f"), s.get("B")
        f.name, f.properties = s.text(), s.text()
        if f.visual is not None and f.visual <= 5:
            f.levels = read_mesh(s, model.frames[:-1], materials)
            if f.visual in (2, 3) and f.levels:
                f.skins = read_skin(s, f.levels)
            if f.visual in (3, 5):
                f.morph = read_morph(s, f.levels)
            if f.visual == 4:
                f.axis, f.mode = s.get("I"), s.get("B")
        elif f.visual == 6:
            f.glows = [s.get("fH") for _ in range(s.get("B"))]
            assert all(0 < m <= materials for _, m in f.glows), "a flare without a material crashes the engine"
        elif f.visual == 7:
            f.projector = s.get("2BH")
            assert 0 < f.projector[2] <= materials
        elif f.visual == 8:
            f.bound, f.matrix, f.color, f.range = s.get("10f"), s.get("16f"), s.get("3f"), s.get("f")
            v, n = s.get("2i")
            f.vertices, f.faces = s.get("%df" % (3 * v)), s.get("%dH" % (3 * n))
        elif f.type == 2:
            f.light = s.get("2I8f")
        elif f.type in (5, 12):
            if f.type == 5:
                f.sector_flags, f.group = s.get("2I")
            v, n = s.get("2i")
            f.vertices, f.faces = s.get("%df" % (3 * v)), s.get("%dH" % (3 * n))
            if f.type == 5:
                f.box, f.portals = s.get("6f"), []
                for _ in range(s.get("B")):
                    n = s.get("B")
                    assert n <= 8, "a portal's vertices past their array"
                    f.portals.append(Record(flags=s.get("I"), ranges=s.get("2f"), plane=s.get("4f"),
                                            vertices=s.get("%df" % (3 * n))))
        elif f.type == 6:
            f.box = s.get("6f")
        elif f.type == 7:
            f.mode = s.get("H")
            f.targets = [s.get("H") for _ in range(s.get("B"))]
            assert max(f.targets, default=0) <= count
        elif f.type == 10:
            f.matrix, f.index = s.get("16f"), s.get("i")
    model.animation = s.get("B")
    assert s.pos == len(data), "%d bytes left over" % (len(data) - s.pos)
    check_joints(model)
    return model


def check_joints(model):
    """As I3D_singlemesh::DBuild: all joints below a skin, whose number the engine then takes for its parts."""
    children = {}
    for i, f in enumerate(model.frames):
        children.setdefault(f.parent, []).append(i)

    def below(i):
        for k in children.get(i + 1, ()):
            if model.frames[k].type == 10:
                yield model.frames[k].index
            yield from below(k)

    for i, f in enumerate(model.frames):
        for skin in f.skins or ():
            if skin:
                assert sorted(below(i)) == list(range(len(skin.joints))), "joints and skin do not fit"


def read_animation(data):
    """{frame name: {kind: [(time, value)]}} and the length."""
    assert data[:4] == b"5DS\0" and struct.unpack_from("<H", data, 4)[0] == 20
    size, = struct.unpack_from("<I", data, 14)
    block = data[18:]
    assert size == len(block)
    count, length = struct.unpack_from("<2H", block)
    tracks = {}
    for i in range(count):
        name, keys = struct.unpack_from("<2I", block, 4 + 8 * i)
        assert keys % 4 == 0
        s = Stream(block, keys)
        flags, track = s.get("I"), {}
        for kind, fmt in ((4, "4f"), (2, "3f"), (8, "3f"), (16, "H"), (32, "I")):
            if flags & kind:
                n = s.get("H")
                times = [s.get("H") for _ in range(n)]
                if kind != 16:
                    s.pos += -s.pos % 4
                values = [s.get(fmt) for _ in range(n)]
                if kind == 32:
                    values = [block[s.pos + v:block.index(b"\0", s.pos + v)] for v in values]
                track[kind] = list(zip(times, values))
        tracks[block[name:block.index(b"\0", name)]] = track
    return length, tracks


def read_shadow(data):
    s = Stream(data)
    assert s.raw(4) == b"6DS\0" and s.get("H") == 2
    s.raw(8)
    v, n, parts = s.get("3H")
    shadow = Record(vertices=[s.get("3f") for _ in range(v)], indices=[s.get("H") for _ in range(n)],
                    parts=[(s.get("2i"), s.text()) for _ in range(parts)])
    assert s.pos == len(data)
    return shadow


# ---- how the engines move a skin ----

def transform(v, m):
    return tuple(v[0] * m[c] + v[1] * m[4 + c] + v[2] * m[8 + c] + m[12 + c] for c in range(3))


def product(a, b):
    return tuple(sum(a[4 * r + k] * b[4 * k + c] for k in range(4)) for r in range(4) for c in range(4))


def mafia_skinned(level, skin, pose):
    """The positions of the level's vertices, in the file's order, with the joints at the matrices of `pose`."""
    moves = [product(j.matrix, pose[k]) for k, j in enumerate(skin.joints)]
    out, i = [], 0
    for j, move in zip(skin.joints, moves):
        for _ in range(j.alone):
            out.append(transform(level.vertices[i], move))
            i += 1
        for w in j.weights:
            v = level.vertices[i][:3]
            a, b = transform(v, move), transform(v, moves[j.blend - 1]) if j.blend else v
            out.append(tuple(x * w + y * (1 - w) for x, y in zip(a, b)))
            i += 1
    return out + [v[:3] for v in level.vertices[i:]]


def read_effects(data):
    """effects.bin: a list of (number, matrix, frame's name or None)."""
    def chunk(s):
        start = s.pos
        kind, size = s.get("HI")
        assert size >= 6 and start + size <= len(s.data), "a chunk past the end"
        return kind, start + size

    s, found = Stream(data), []
    kind, end = chunk(s)
    assert kind == 100, "different versions"
    assert end == len(data)
    while s.pos < end:
        kind, stop = chunk(s)
        assert kind == 1000, "error in chunks"
        matrix, number, name = s.get("16f"), s.get("i"), None
        if s.pos < stop:
            _, last = chunk(s)
            name = s.raw(last - s.pos)
            assert name.endswith(b"\0") and last == stop
            name = name[:-1]
        assert s.pos == stop
        found.append((number, matrix, name))
    return found


NONFACE, DISABLED, REVERSED = 0x80, 0x20, 0x100
KNOWN_FLAGS = REVERSED | 0x80000 | 0x100000 | 0x400000 | 0x800000


def read_collision(data):
    """tree.klz as g_collision::LoadCollision (GAME 0x5c2b70) reads it."""
    s = Stream(data)
    assert s.raw(4) == b"GifC"
    _, block, count = s.get("3I")
    s.raw(8)
    level = Record(frames=[])
    for place in [s.get("I") for _ in range(count)]:
        end = data.index(b"\0", place + 4)
        assert 24 + 4 * count <= place and end < block
        level.frames.append((struct.unpack_from("<I", data, place)[0], data[place + 4:end]))
    s.pos = block
    level.min_x, level.min_z, level.max_x, level.max_z, level.cell_x, level.cell_z = s.get("6f")
    level.width, level.height, level.object_cell = s.get("2if")
    assert level.width > 0 and level.height > 0 and level.cell_x > 0 and level.cell_z > 0 and level.object_cell > 0
    s.raw(12)
    counts = {kind: s.get("I4x") for kind in (0, 0x80, 0x81, 0x82, 0x83, 0x84, None)}
    assert s.pos == block + 0x68
    level.lines_x = [s.get("f") for _ in range(level.width + 1)]
    level.lines_z = [s.get("f") for _ in range(level.height + 1)]
    s.raw(4)
    level.shapes = {}
    formats = {0: "I3I4f", 0x81: "2I6f", 0x80: "2I12f32f", 0x84: "2I3f", 0x83: "2I6f32f", 0x82: "2I4f"}
    for kind, fmt in formats.items():
        level.shapes[kind] = [s.get(fmt) for _ in range(counts[kind])]
        for shape in level.shapes[kind]:
            flags = shape[0]
            if flags & DISABLED:
                continue
            assert not flags & 0xFFFFFF & ~(KNOWN_FLAGS | 0xFF), "flags 0x%x" % flags
            if kind:
                assert flags & 0xFF == kind and shape[1] < count
            else:
                assert not flags & NONFACE and flags >> 24 not in (24, 41), "a face that Mafia would take for a shape"
    level.vertices = [s.get("3f") for _ in range(counts[None])]
    s.raw(4)
    level.cells = []
    for _ in range(level.width * level.height):
        number, _, _, height = s.get("3If")
        entries = []
        for _ in range(number):
            e = s.get("I")
            kind, offset = e >> 24, e & 0xFFFFFF
            size = struct.calcsize("<" + formats[kind])
            assert offset % size == 0 and offset // size < counts[kind]
            entries.append((kind, offset // size))
        s.raw(number + -number % 4)
        assert len(set(entries)) == number, "the same shape twice"
        level.cells.append((height, entries))
    assert s.pos == len(data), "%d bytes too many" % (len(data) - s.pos)
    return level


def face_hit(face, corners, start, way, t_max, two_sided=False):
    """Where a line meets a face, as a share of its way, or None."""
    n, d = face[4:7], face[7]
    cosine = n[0] * way[0] + n[1] * way[1] + n[2] * way[2]
    if (abs(cosine) if two_sided else cosine) < 1e-8:
        return None
    t = -(n[0] * start[0] + n[1] * start[1] + n[2] * start[2] + d) / cosine
    if not 0 <= t < t_max:
        return None
    drop = max(range(3), key=lambda i: abs(n[i]))
    i, j = [a for a in range(3) if a != drop]
    a, b, c = corners
    pi, pj = start[i] + way[i] * t - a[i], start[j] + way[j] * t - a[j]
    e1i, e1j, e2i, e2j = b[i] - a[i], b[j] - a[j], c[i] - a[i], c[j] - a[j]
    area = e1i * e2j - e1j * e2i
    if area == 0:
        return None
    u, v = (pi * e2j - pj * e2i) / area, (e1i * pj - e1j * pi) / area
    return t if u >= 0 and v >= 0 and u + v <= 1 else None


def cell_range(low, high, origin, size, count):
    return max(int((low - origin) / size), 0), min(int((high - origin) / size + 1), count)


def line_hit(level, corners_of, start, way):
    """g_collision::_TestLineV (GAME 0x5c6b10) for the faces: (share of the way, the face's number) or None."""
    end = [a + b for a, b in zip(start, way)]
    low, high = [min(p) for p in zip(start, end)], [max(p) for p in zip(start, end)]
    x0, x1 = cell_range(low[0], high[0], level.min_x, level.cell_x, level.width)
    z0, z1 = cell_range(low[2], high[2], level.min_z, level.cell_z, level.height)
    best, hit = 1.0, None
    for z in range(z0, z1):
        for x in range(x0, x1):
            height, entries = level.cells[x + z * level.width]
            if height < low[1]:
                continue
            for kind, i in entries:
                face = level.shapes[kind][i]
                if kind or face[0] & DISABLED:
                    continue
                corners = corners_of(face)
                if corners[2][0] < low[0]:
                    continue
                if corners[0][0] > high[0]:
                    break                                   # why the order matters
                t = face_hit(face, corners, start, way, best)
                if t is not None:
                    best, hit = t, (t, i)
    return hit
