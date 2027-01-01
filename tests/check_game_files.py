"""Converts all files of an unpacked Hidden & Dangerous 2 in memory and compares each with its original. Writes nothing.

    python -m tests.check_game_files FOLDER [FOLDER ...]

It reads the results with the tests' own reader of Mafia's formats and compares the corners of every face, the joints'
movement of every skin, and all keys of every animation.
"""
import os
import random
import struct
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from hd2_mafia import animation, hd2_model
from hd2_mafia.binary import drop_w
from hd2_mafia.bulk import EXTENSIONS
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


def check_model(data, counts):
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


def check_animation(data, counts):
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


def check_shadow(data, _):
    shadow = mafia.read_shadow(convert_shadow(data))
    assert struct.pack("<%df" % (3 * len(shadow.vertices)), *[x for v in shadow.vertices for x in v]) == drop_w(
        data[20:20 + 16 * len(shadow.vertices)])


CHECKS = {".4ds": check_model, ".5ds": check_animation, ".6ds": check_shadow}


def check(path):
    counts, extension = Counter(), os.path.splitext(path)[1].lower()
    try:
        with open(path, "rb") as f:
            CHECKS[extension](f.read(), counts)
        counts["files " + extension] += 1
        return counts, None
    except Exception as e:
        return counts, "%s: %s: %s" % (path, type(e).__name__, e)


def main(folders):
    paths = [os.path.join(r, n) for folder in folders for r, _, names in os.walk(folder) for n in names if n.lower().endswith(EXTENSIONS)]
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
