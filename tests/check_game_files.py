"""Converts all files of an unpacked Hidden & Dangerous 2 in memory and compares each with its original. Writes nothing.

    python -m tests.check_game_files FOLDER [FOLDER ...]

It reads the results with the tests' own reader of Mafia's formats and compares the corners of every face, the joints'
movement of every skin, and all keys of every animation. For collisions it tests the same lines in both games' way.
"""
import os
import random
import struct
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from hd2_mafia import animation, collision, effects, hd2_model, mapping, scene
from hd2_mafia.binary import drop_w
from hd2_mafia.bulk import EFFECTS, game_models, kind_of, models_in
from hd2_mafia.mafia_model import convert_model
from hd2_mafia.shadow import convert_shadow

from . import mafia_reader as mafia


def bits(values):
    """Floats to compare exactly: some of the game's files have NaNs, which are not equal to themselves."""
    return struct.pack("<%df" % len(values), *values)


def corners(level):
    vertices = [bits(v) for v in level.vertices]
    return [(vertices[i], material) for faces, material in level.groups for i in faces]


def check_skin(old, new, counts):
    rng = random.Random(1)
    count = len(old.skin.joints)
    matrices = [struct.unpack("<16f", m) for m, _ in old.skin.joints]
    pose = [tuple(0 if i % 4 == 3 and i < 15 else 1 if i == 15 else rng.uniform(-1, 1) for i in range(16)) for _ in range(count)]
    moves = [mafia.product(m, p) for m, p in zip(matrices, pose)]
    for a, weights, b, skin in zip(old.levels, old.skin.weights, new.levels, new.skins):
        where = {}
        for v, p in zip(b.vertices, mafia.mafia_skinned(b, skin, pose)):
            where.setdefault(v, []).append(p)
        for i in range(a.count):
            v = struct.unpack_from("<8f", a.vertices, 32 * i)
            joint, w = weights[i] if i < len(weights) else (0, 0)
            p = mafia.transform(v, moves[joint - 1]) if joint else v[:3]
            if joint and w:
                parent = old.skin.parents[joint - 1]
                q = mafia.transform(v, moves[parent - 1]) if parent else v[:3]
                p = tuple(x * (1 - w / 256) + y * w / 256 for x, y in zip(p, q))
            assert any(max(abs(x - y) for x, y in zip(p, q)) < 1e-4 for q in where[v]), "a vertex moves differently"
            counts["skinned vertices"] += 1


def check_model(data, counts, _):
    converted, _, old = convert_model(data)
    new = mafia.read_model(converted)
    assert len(old.frames) == len(new.frames) and len(old.materials) == len(new.materials)
    for a, b in zip(old.frames, new.frames):
        assert (a.name, a.properties, a.parent) == (b.name, b.properties, b.parent)
        assert a.position == b.position and a.scale == b.scale and a.rotation == b.rotation[1:] + b.rotation[:1]
        if a.levels is None:
            continue
        assert len(a.levels) == len(b.levels)
        if a.shares and a.skin is None and b.levels is new.frames[a.shares - 1].levels:
            counts["shared meshes"] += 1
            continue
        for x, y in zip(a.levels, b.levels):
            counts["levels"] += 1
            vertices = [bits(v) for v in struct.iter_unpack("<8f", x.vertices)]
            old_corners = [(vertices[i], m) for faces, m in x.groups for i in struct.unpack("<%dH" % (len(faces) // 2), faces)]
            assert x.distance == y.distance and old_corners == corners(y), "a face changed"
        if a.skin is not None:
            check_skin(a, b, counts)


def check_animation(data, counts, _):
    length, tracks = mafia.read_animation(animation.convert_animation(data))
    body = data[18:]
    count, old_length = struct.unpack_from("<2H", body)
    assert (count, old_length) == (len(tracks), length)
    for i in range(count):
        name, place = struct.unpack_from("<2I", body, 4 + 8 * i)
        flags, sections = animation.read_track(body, place)
        track = tracks[animation.c_string(body, name)]
        assert flags == sum(track)
        for kind, times, values in sections:
            new_times, new_values = [t for t, _ in track[kind]], [v for _, v in track[kind]]
            assert list(struct.unpack("<%dH" % (len(times) // 2), times)) == new_times
            if kind == animation.ROTATION:
                assert [bits(v) for v in struct.iter_unpack("<4f", values)] == [bits(v[1:] + v[:1]) for v in new_values]
            elif kind in (animation.POSITION, animation.SCALE):
                assert [bits(v) for v in struct.iter_unpack("<3f", values)] == [bits(v) for v in new_values]
            elif kind == animation.TEXT_NOTE:
                assert values == new_values
            counts["tracks"] += 1


def check_shadow(data, *_):
    shadow = mafia.read_shadow(convert_shadow(data))
    assert struct.pack("<%df" % (3 * len(shadow.vertices)), *[x for v in shadow.vertices for x in v]) == drop_w(
        data[20:20 + 16 * len(shadow.vertices)])


LINES = 400                         # to test in each mission
WATER, TWO_SIDED, ONLY_VIEW = 0x10000, 0x40000, 0x200000
SHAPES = {0x80: 0xC0, 0x81: 0x20, 0x82: 0x20, 0x83: 0xA0, 0x84: 0x20}


def read_hd2_collision(data):
    """The faces, the shapes' bytes by (type, number), the grid, and the cells by (x, y, z)."""
    block, count = struct.unpack_from("<2I", data, 8)
    places = struct.unpack_from("<%dI" % count, data, 24)
    names = [data[p + 4:data.index(b"\0", p + 4)] for p in places]
    low_x, low_z, _, _, cell_x, cell_z, columns, rows, _, low_y, _, cell_y, layers = struct.unpack_from("<6f2i4fi", data, block)
    counts = dict(zip((0, 0x80, 0x81, 0x82, 0x83, 0x84), struct.unpack_from("<" + "I4x" * 6, data, block + 0x48)))
    at = block + 0xA4 + 4 * (columns + 1 + layers + 1 + rows + 5)
    faces = list(struct.iter_unpack("<4I4f", data[at:at + 32 * counts[0]]))
    at += 32 * counts[0]
    shapes = {}
    for kind in (0x81, 0x80, 0x84, 0x83, 0x82):
        for i in range(counts[kind]):
            shapes[kind, i] = data[at:at + SHAPES[kind]]
            at += SHAPES[kind]
    at += 16
    cells = {}
    for z in range(rows):
        for y in range(layers):
            for x in range(columns):
                number = struct.unpack_from("<I", data, at)[0]
                if number:
                    cells[x, y, z] = struct.unpack_from("<%dI" % number, data, at + 16)
                at += 16 + 4 * number
    assert at == len(data)
    return names, faces, shapes, ((low_x, cell_x, columns), (low_y, cell_y, layers), (low_z, cell_z, rows)), cells


def is_left_out(flags):
    deep = mapping.MATERIALS.get(flags >> 24) == mapping.WATER_DEATH
    return bool(flags & ONLY_VIEW or flags & WATER and not deep)


def is_stale(face, corners):
    """Some of the game's collisions are older than its scenes: the mesh is gone, or no longer where the face's plane is."""
    a, b, c = corners
    return (a[0] > b[0] + 1e-3 or b[0] > c[0] + 1e-3
            or max(abs(sum(n * x for n, x in zip(face[4:7], p)) + face[7]) for p in corners) > .05)


def hd2_line_hit(faces, corners_of, grid, cells, stale, start, way):
    """As OpenHD2's C_CollisionWorld::RayTestBrute, for the faces that Mafia has too."""
    end = [a + b for a, b in zip(start, way)]
    low, high = [min(p) for p in zip(start, end)], [max(p) for p in zip(start, end)]
    (x0, x1), (y0, y1), (z0, z1) = (mafia.cell_range(a, b, *g) for a, b, g in zip(low, high, grid))
    best, hit, tested = 1.0, None, set()
    for z in range(z0, z1):
        for y in range(y0, y1):
            for x in range(x0, x1):
                for i in cells.get((x, y, z), ()):
                    i //= 32
                    if i >= len(faces) or i in tested:
                        continue
                    tested.add(i)
                    face = faces[i]
                    if is_left_out(face[0]) or i in stale:
                        continue
                    t = mafia.face_hit(face, corners_of(face), start, way, best, face[0] & TWO_SIDED)
                    if t is not None:
                        best, hit = t, (t, i)
    return hit


def check_collision(data, counts, path):
    if len(data) < 24:                      # one of the game's own is cut off
        counts["cut off collisions"] += 1
        return
    mission = os.path.dirname(path)
    place = scene.mission_scene(mission, models_in(game_models(mission)))
    level = mafia.read_collision(collision.convert_collision(data, place)[0])
    names, faces, shapes, grid, cells = read_hd2_collision(data)
    assert [n for _, n in level.frames] == names
    meshes = {}

    def corners_of(face):
        frame = face[1] >> 16
        if frame not in meshes:
            meshes[frame] = place.vertices(names[frame])
        return meshes[frame] and [meshes[frame][v & 0xFFFF] for v in face[1:4]]

    stale = set()
    for i, (old, new) in enumerate(zip(faces, level.shapes[0])):
        assert old[1:] == new[1:] and bool(new[0] & mafia.DISABLED) == is_left_out(old[0]), "a face changed"
        corners = corners_of(old)
        if not corners or is_stale(old, corners):
            stale.add(i)
            counts["collision faces whose mesh is gone" if not corners else "collision faces whose mesh was moved"] += 1
    # (The most are 16 %, in CZECH2_MP_ZONE: its collisions are those of CZECH2, whose scene they fit.)
    assert len(stale) < .2 * len(faces) + 1, "many faces are not where their meshes are"
    for (kind, i), old in shapes.items():
        new, head = level.shapes[kind][i], struct.unpack_from("<2I", old)
        assert new[1] == head[1]
        where = {0x80: (8, 12, 16, 20, 24, 28, 32, 36, 40, 48, 52, 56, *range(64, 192, 4)), 0x82: (16, 20, 24, 8), 0x84: (8, 12, 16)}.get(
            kind, range(8, SHAPES[kind], 4))
        assert bits(new[2:]) == b"".join(old[p:p + 4] for p in where), "a shape changed"
        counts["collision shapes"] += 1
    counts["collision faces"] += len(faces)
    wanted = {}                             # the cells' contents without the layers
    for (x, _, z), entries in cells.items():
        for e in entries:
            kind = e >> 24
            i = (e & 0xFFFFFF) // (SHAPES[kind] if kind else 32)
            flags = struct.unpack_from("<I", shapes[kind, i])[0] if kind else faces[i][0]
            if not is_left_out(flags):
                wanted.setdefault(x + z * level.width, set()).add((kind, i))
    for i, (_, entries) in enumerate(level.cells):
        found = [corners_of(level.shapes[0][n]) for kind, n in entries if not kind]
        in_order = [c[0][0] for c in found if c]
        assert in_order == sorted(in_order), "a cell out of order"
        assert {e for e in entries if e[0] or e[1] < len(faces)} == wanted.get(i, set()), "a cell changed"

    twin = len(faces)                       # (the other sides follow the faces, in their order)
    for i, face in enumerate(faces):
        if face[0] & TWO_SIDED and not is_left_out(face[0]):
            if i in stale:
                stale.add(twin)
            twin += 1
    assert twin == len(level.shapes[0])
    for i in stale:
        level.shapes[0][i] = (mafia.DISABLED, *level.shapes[0][i][1:])
    sound = [face for i, face in enumerate(faces) if i not in stale]
    rng = random.Random(1)
    for _ in range(LINES if sound else 0):
        a, b, c = corners_of(rng.choice(sound))
        start = [(x + y + z) / 3 + rng.uniform(-3, 3) for x, y, z in zip(a, b, c)]
        way = [0.0, -50.0, 0.0] if rng.random() < .3 else [rng.uniform(-15, 15) for _ in range(3)]
        old, new = hd2_line_hit(faces, corners_of, grid, cells, stale, start, way), mafia.line_hit(level, corners_of, start, way)
        counts["lines"] += 1
        counts["lines that hit"] += old is not None
        assert (old and old[0]) == (new and new[0]), "a line hits something else: %r %r" % (old, new)


def check_effects(data, counts, _):
    if data[0] == effects.CHUNK_MAFIA:
        counts["effects in Mafia's format"] += 1
        return
    found = mafia.read_effects(effects.convert_effects(data)[0])
    at = 6
    for number, matrix, _ in found:
        size = struct.unpack_from("<I", data, at + 2)[0]
        assert struct.unpack_from("<16fI", data, at + 6) == matrix + (number,)
        at += size
        counts["effects"] += 1
    assert at == len(data)


CHECKS = {".4ds": check_model, ".5ds": check_animation, ".6ds": check_shadow, ".klz": check_collision, EFFECTS: check_effects}


def check(path):
    counts, kind = Counter(), kind_of(path)
    try:
        with open(path, "rb") as f:
            CHECKS[kind](f.read(), counts, path)
        counts["files " + kind] += 1
        return counts, None
    except Exception as e:
        return counts, "%s: %s: %s" % (path, type(e).__name__, e)


def main(folders):
    paths = [os.path.join(r, n) for folder in folders for r, _, names in os.walk(folder) for n in names if kind_of(n)]
    paths.sort(key=os.path.getsize, reverse=True)               # the large ones first, so that no process is left with one
    total, errors = Counter(), []
    with ProcessPoolExecutor(min(os.cpu_count() or 1, 12)) as pool:
        for counts, error in pool.map(check, paths, chunksize=8):
            total += counts
            if error:
                errors.append(error)
    for kind, count in sorted(total.items()):
        print("%9d %s" % (count, kind))
    print("\n".join(errors[:20] + ["%d files, %d wrong" % (len(paths), len(errors))]))
    return bool(errors or not paths)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
