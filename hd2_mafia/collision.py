"""Converts tree.klz, a mission's collisions: faces that use the vertices of the scene's meshes, and simple shapes, in a grid.

Hidden & Dangerous 2's grid also has layers by height; Mafia's has only columns, so each column's layers become one cell.
Mafia stops at a cell's first face beyond what it tests, so that a cell's faces have to be in the order of their lowest x.
That needs the vertices: see scene.py.
"""
import struct

from .binary import AlreadyMafia, ConversionError, Reader, drop_w
from .mapping import BREAKABLE, LEAVE_OUT, MATERIALS, NO_MATERIAL, PAVING, WATER_DEATH

MAGIC = b"GifC"
VERSION = 0x10005
MAFIA_VERSION = 5                   # (Mafia does not look at it)
OWN_VERTICES = 0x7FFF               # instead of a frame's number: the file's own vertices
MAX_OFFSET = 0xFFFFFF               # of a shape in its table
MAX_FRAMES = 0x7FFF
NO_HEIGHT = -10000.0                # of a cell with nothing in it

FACE, BOX, AABB, SPHERE, RECTANGLE, POLE, CONVEX, UNUSED, CAPSULE = 0, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87
# Each game's tables in their order, with the size of an entry
HD2_TABLES = ((FACE, 0x20), (AABB, 0x20), (BOX, 0xC0), (POLE, 0x20), (RECTANGLE, 0xA0), (SPHERE, 0x20), (CONVEX, 0x220),
              (UNUSED, 0xA0), (CAPSULE, 0x90))
MAFIA_TABLES = ((FACE, 0x20), (AABB, 0x20), (BOX, 0xB8), (POLE, 0x14), (RECTANGLE, 0xA0), (SPHERE, 0x18))

# The flags beside the type (the low byte) and the material (the high one). REVERSED is the same in both games.
DISABLED = 0x20
REVERSED = 0x100
HD2_WATER = 0x10000                 # a surface of water: people and vehicles go through it
HD2_PEOPLE_PASS = 0x20000
HD2_TWO_SIDED = 0x40000
HD2_SEE_THROUGH = 0x100000
HD2_ONLY_VIEW = 0x200000            # bushes: they only stop the view
HD2_PLAYER_ONLY = 0x800000          # the player's squad and vehicles cannot pass it, others can
MAFIA_PLAYER_ONLY = 0x80000
MAFIA_SEE_THROUGH = 0x100000
MAFIA_SHOTS_PASS = 0x400000
MAFIA_PEOPLE_PASS = 0x800000
BORDERS = (76, 77)                  # the materials of invisible walls

NO_VERTICES = "faces whose meshes were not found beside the file or in the models: some may be passed through"
SHALLOW = "surfaces of shallow water left out: Mafia's people would walk on them"
BUSHES = "bushes that only hide people left out: in Mafia they would stop people and cars"
UNKNOWN_SHAPES = "convex shapes and capsules left out: Mafia has none"
LEFT_OUT = "collisions left out as the --materials file says"


class Shape:
    """What becomes of a face or a shape."""
    __slots__ = ("keep", "data")

    def __init__(self, keep, data):
        self.keep, self.data = keep, data


def read_frame_names(data, count, end):
    names = []
    for (place,) in struct.iter_unpack("<I", data[24:24 + 4 * count]):
        stop = data.find(b"\0", place + 4, end)
        if place < 24 + 4 * count or stop < 0:
            raise ConversionError("a frame's name outside the file's names")
        names.append(data[place + 4:stop])
    return names


def convert_flags(flags, materials, is_face, warnings):
    """Mafia's flags without the low byte, or None for what is left out."""
    old = flags >> 24
    material = materials.get(old, NO_MATERIAL)
    if material is LEAVE_OUT:
        warnings.append((LEFT_OUT, old))
        return None
    if flags & HD2_WATER and material != WATER_DEATH:
        warnings.append((SHALLOW, old))
        return None
    if flags & HD2_ONLY_VIEW:
        warnings.append((BUSHES, old))
        return None
    if is_face and material in BREAKABLE:
        material = PAVING
    new = flags & REVERSED | material << 24
    for bit, mafia in ((HD2_PEOPLE_PASS, MAFIA_PEOPLE_PASS), (HD2_SEE_THROUGH, MAFIA_SEE_THROUGH), (HD2_PLAYER_ONLY, MAFIA_PLAYER_ONLY)):
        if flags & bit:
            new |= mafia
    if old in BORDERS:
        new |= MAFIA_SHOTS_PASS     # (no bullet holes in the air)
    return new


def convert_shape(kind, entry):
    """A shape's entry without its flags."""
    if kind == BOX:
        return entry[4:0x20] + drop_w(entry[0x20:0x40]) + entry[0x40:]
    if kind == POLE:
        return entry[4:0x14]
    if kind == SPHERE:
        return entry[4:8] + entry[0x10:0x1C] + entry[8:12]
    return entry[4:]


def lowest_x(faces, names, own, scene):
    """The x of each face's first vertex (the lowest: they are sorted), None where its mesh was not found."""
    meshes, found = {}, []
    for first in struct.iter_unpack("<4xI24x", faces):
        frame, index = first[0] >> 16, first[0] & 0xFFFF
        if frame not in meshes:
            if frame == OWN_VERTICES:
                meshes[frame] = [v[0] for v in struct.iter_unpack("<4f", own)]
            elif frame >= len(names):
                raise ConversionError("a face of a frame that is not in the file")
            else:
                vertices = scene.vertices(names[frame]) if scene else None
                meshes[frame] = [v[0] for v in vertices or ()]
        found.append(meshes[frame][index] if index < len(meshes[frame]) else None)
    return found


def convert_collision(data, scene=None, materials=None):
    """Returns (the converted file, warnings). `scene`: a scene.Scene; `materials`: changes to mapping.MATERIALS."""
    materials = {**MATERIALS, **(materials or {})}
    r = Reader(data)
    if r.raw(4) != MAGIC:
        raise ConversionError("not a .klz file")
    version, block, frame_count = r.take("3I")
    if version == MAFIA_VERSION:
        raise AlreadyMafia("already in Mafia's format (version %d)" % version)
    if version != VERSION:
        raise ConversionError("version 0x%x, not Hidden & Dangerous 2's 0x%x" % (version, VERSION))
    r.raw(8)
    if frame_count > MAX_FRAMES or not 24 + 4 * frame_count <= block <= len(data):
        raise ConversionError("a wrong header")
    names = read_frame_names(data, frame_count, block)

    r.pos = block
    bounds = r.raw(24)                                      # the lowest and highest x and z, a cell's size
    columns, rows = r.take("2i")
    object_cell = r.raw(4)                                  # the size of the cells for what moves
    r.raw(12)
    layers = r.take("i")
    if columns < 1 or rows < 1 or layers < 1:
        raise ConversionError("a grid without cells")
    r.raw(20)                                               # pointers, as all others below
    counts = {}
    for kind in (FACE, BOX, AABB, SPHERE, RECTANGLE, POLE, None, CONVEX, UNUSED, CAPSULE):
        counts[kind] = r.take("i4x")
    r.raw(12)
    lines_x = r.raw(4 * (columns + 1))
    r.raw(4 * (layers + 1))
    lines_z = r.raw(4 * (rows + 1))
    r.raw(16)
    tables = {kind: r.raw(size * counts[kind]) for kind, size in HD2_TABLES}
    own = r.raw(16 * counts[None])
    r.raw(16)

    warnings = [(UNKNOWN_SHAPES, kind) for kind in (CONVEX, UNUSED, CAPSULE) for _ in range(counts[kind])]
    shapes, twins = {}, {}
    for kind, size in HD2_TABLES:
        if kind in (CONVEX, UNUSED, CAPSULE):
            continue
        shapes[kind] = table = []
        for i in range(counts[kind]):
            entry = tables[kind][size * i:size * i + size]
            old = struct.unpack_from("<I", entry)[0]
            flags = None if old & DISABLED else convert_flags(old, materials, kind == FACE, warnings)
            keep = flags is not None
            table.append(Shape(keep, struct.pack("<I", (flags if keep else DISABLED) | kind) + convert_shape(kind, entry)))
            if kind == FACE and keep and old & HD2_TWO_SIDED:
                twins[i] = flags
    lowest = lowest_x(tables[FACE], names, own, scene)
    # Mafia's faces have one side: the other one is a face with the same corners and the opposite plane.
    faces = shapes[FACE]
    for i, flags in twins.items():
        plane = struct.pack("<4f", *(-v for v in struct.unpack_from("<4f", faces[i].data, 16)))
        twins[i] = len(faces)
        faces.append(Shape(True, struct.pack("<I", flags ^ REVERSED) + faces[i].data[4:16] + plane))
        lowest.append(lowest[i])

    cells = read_cells(r, columns, rows, layers, shapes, twins)
    if r.pos != len(data):
        raise ConversionError("%d bytes after the end" % (len(data) - r.pos))
    lost = [i for i, x in enumerate(lowest) if x is None]
    if lost:
        warnings += [(NO_VERTICES, i) for i in lost if i < counts[FACE]]
        guess_lowest(lowest, cells, columns, struct.unpack("<%df" % (columns + 1), lines_x))
    order = {i: place for place, i in enumerate(sorted(range(len(lowest)), key=lowest.__getitem__))}

    sizes = dict(MAFIA_TABLES)
    for kind, size in MAFIA_TABLES:
        if size * len(shapes[kind]) > MAX_OFFSET + 1:
            raise ConversionError("too many shapes for Mafia's format")
    out = [MAGIC, struct.pack("<5I", MAFIA_VERSION, block, frame_count, 0, 0), data[24:block], bounds,
           struct.pack("<2i", columns, rows), object_cell, bytes(12)]
    for kind in (FACE, BOX, AABB, SPHERE, RECTANGLE, POLE):
        out.append(struct.pack("<2I", len(shapes[kind]), 0))
    out += [struct.pack("<2I", counts[None], 0), lines_x, lines_z, bytes(4)]
    for kind, _ in MAFIA_TABLES:
        out += [shape.data for shape in shapes[kind]]
    out += [drop_w(own), bytes(4)]
    for height, others, numbers in cells:
        numbers = sorted(numbers, key=order.__getitem__)
        entries = [kind << 24 | sizes[kind] * i for kind, i in others] + [sizes[FACE] * i for i in numbers]
        count = len(entries)
        out.append(struct.pack("<3If%dI" % count, count, 0, 0, height, *entries) + bytes(count + -count % 4))
    return b"".join(out), warnings


def read_cells(r, columns, rows, layers, shapes, twins):
    """Each column's (highest point, the (kind, number) of its shapes, the numbers of its faces), row by row."""
    sizes = dict(HD2_TABLES)
    cells = []
    for _ in range(rows):
        row = [(NO_HEIGHT, {}, {}) for _ in range(columns)]         # (dictionaries: sets that keep the order)
        for _ in range(layers):
            for x in range(columns):
                count, _, top, _ = r.take("2I2f")
                if not count:
                    continue
                entries = struct.unpack("<%dI" % count, r.raw(4 * count))
                height, others, faces = row[x]
                row[x] = max(height, top), others, faces
                for entry in entries:
                    kind, (number, rest) = entry >> 24, divmod(entry & MAX_OFFSET, sizes.get(entry >> 24, 1))
                    if kind in (CONVEX, UNUSED, CAPSULE):
                        continue
                    if kind not in shapes or rest or number >= len(shapes[kind]):
                        raise ConversionError("a cell with a shape that is not in the file")
                    if not shapes[kind][number].keep:
                        continue
                    if kind:
                        others[kind, number] = True
                    else:
                        faces[number] = True
                        if number in twins:
                            faces[twins[number]] = True
        cells += row
    return cells


def guess_lowest(lowest, cells, columns, lines):
    """For faces without vertices: the left edge of the first column that has them, less than a cell too low."""
    first = {}
    for place, (_, _, faces) in enumerate(cells):
        column = place % columns
        for i in faces:
            if lowest[i] is None:
                first[i] = min(first.get(i, columns), column)
    for i, x in enumerate(lowest):
        if x is None:
            lowest[i] = lines[first.get(i, 0)]
