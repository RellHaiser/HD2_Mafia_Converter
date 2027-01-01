import struct
import unittest

from hd2_mafia import collision, effects, mapping
from hd2_mafia.binary import AlreadyMafia, ConversionError
from hd2_mafia.hd2_model import read_model
from hd2_mafia.scene import Scene

from . import hd2_files as hd2
from . import mafia_reader as mafia

WATER, TWO_SIDED, SEE_THROUGH, ONLY_VIEW, PLAYER_ONLY = 0x10000, 0x40000, 0x100000, 0x200000, 0x800000
GRASS, ROCK, DEEP_WATER, SHALLOW_WATER, GLASS, BORDER = (n << 24 for n in (50, 52, 32, 31, 62, 77))


def convert(data, scene=None, materials=None):
    out, warnings = collision.convert_collision(data, scene, materials)
    return mafia.read_collision(out), [kind for kind, _ in warnings]


def mesh(*points):
    return hd2.mesh(struct.pack("<fIH", 0, 0, len(points)) + b"".join(struct.pack("<8f", *p, 0, 1, 0, 0, 0) for p in points) + b"\0")


class Collisions(unittest.TestCase):
    def test_every_kind_of_shape(self):
        names = [b"house", b"car_1.body"]
        data = hd2.collision(
            names, {(0, 0, 0): (7, [(k, 0) for k in ("boxes", "aabbs", "spheres", "rectangles", "poles", "faces")])}, own=[(1, 2, 3), (4, 5, 6)],
            faces=[hd2.face(GRASS, 1, (0, 1, 2), (0, -1, 0), 4)], aabbs=[hd2.aabb(ROCK, 1)], boxes=[hd2.solid_box(ROCK, 1)],
            poles=[hd2.pole(ROCK, 1)], rectangles=[hd2.rectangle(ROCK, 1)], spheres=[hd2.sphere(ROCK, 1)])
        level, _ = convert(data)
        self.assertEqual(level.frames, [(1, n) for n in names])
        rock = mapping.PAVING << 24
        self.assertEqual(level.shapes[0], [(mapping.GRASS << 24, 0x10000, 0x10001, 0x10002, 0, -1, 0, 4)])
        self.assertEqual(level.shapes[0x81], [(rock | 0x81, 1, 1, 2, 3, 4, 5, 6)])
        self.assertEqual(level.shapes[0x80], [(rock | 0x80, 1, *range(1, 13), *range(100, 132))])
        self.assertEqual(level.shapes[0x84], [(rock | 0x84, 1, 1, 2, 3)])
        self.assertEqual(level.shapes[0x83], [(rock | 0x83, 1, 1, 2, 3, 4, 5, 6, *range(100, 132))])
        self.assertEqual(level.shapes[0x82], [(rock | 0x82, 1, 1, 2, 3, 9)])
        self.assertEqual(level.vertices, [(1, 2, 3), (4, 5, 6)])
        self.assertEqual(level.cells, [(7, [(0x80, 0), (0x81, 0), (0x82, 0), (0x83, 0), (0x84, 0), (0, 0)])])
        self.assertEqual((level.width, level.height, level.object_cell, level.lines_x), (1, 1, 20, [0, 10]))

    def layered(self):
        """Three faces in one column, in two layers; the lower layer's are to the right of the upper one's."""
        own = [(x + a, y, b) for x, y in ((6, 1), (1, 12), (3, 2)) for a, b in ((0, 1), (1, 9), (3, 1))]
        faces = [hd2.face(GRASS, 0x7FFF, (i, i + 1, i + 2), d=y) for i, y in ((0, 1), (3, 12), (6, 2))]
        return hd2.collision(cells={(0, 0, 0): (2, [("faces", 2), ("faces", 0)]), (0, 1, 0): (12, [("faces", 1)])}, size=(1, 2, 1),
                             own=own, faces=faces)

    def test_layers_become_one_cell_in_the_order_of_x(self):
        level, warnings = convert(self.layered())
        self.assertEqual((level.cells, warnings), ([(12, [(0, 1), (0, 2), (0, 0)])], []))

    def test_a_line_finds_what_is_behind_a_face_farther_right(self):
        level, _ = convert(self.layered())

        def corners(face):
            return [level.vertices[v & 0xFFFF] for v in face[1:4]]

        self.assertEqual(mafia.line_hit(level, corners, (2, 20, 2), (0, -20, 0)), (.4, 1))
        level.cells[0][1].reverse()                     # without the order Mafia would fall through it
        self.assertIsNone(mafia.line_hit(level, corners, (2, 20, 2), (0, -20, 0)))

    def test_rows_and_columns(self):
        shapes = [hd2.sphere(ROCK) for _ in range(6)]
        cells = {(x, layer, z): (x, [("spheres", x + 3 * z)]) for x in range(3) for z in range(2) for layer in range(2)}
        level, _ = convert(hd2.collision([b"a"], cells, size=(3, 2, 2), spheres=shapes))
        self.assertEqual(level.cells, [(i % 3, [(0x82, i)]) for i in range(6)])

    def flags(self, old, table="faces", **more):
        shape = hd2.face(old, 0, (0, 1, 2)) if table == "faces" else hd2.sphere(old)
        level, warnings = convert(hd2.collision([b"a"], {(0, 0, 0): (1, [(table, 0)])}, **{table: [shape]}), **more)
        shapes = level.shapes[hd2.KINDS[table]]
        return [shapes[i][0] & ~0xFF for _, i in level.cells[0][1]], warnings

    def test_flags_that_mean_something_else(self):
        rock = mapping.PAVING << 24
        for old, new in ((0x100, 0x100), (0x2000, 0), (0x4000, 0), (0x20000, 0x800000), (0x80000, 0), (SEE_THROUGH, 0x100000),
                         (PLAYER_ONLY, 0x80000)):
            self.assertEqual(self.flags(ROCK | old)[0], [rock | new], hex(old))
        self.assertEqual(self.flags(BORDER | 0x580000)[0], [0x500000])

    def test_two_sided_faces_become_two(self):
        level, _ = convert(hd2.collision([b"a"], {(0, 0, 0): (1, [("faces", 0)])}, faces=[hd2.face(ROCK | TWO_SIDED, 0, (0, 1, 2), (0, -1, 0), 4)]))
        rock = mapping.PAVING << 24
        self.assertEqual(level.shapes[0], [(rock, 0, 1, 2, 0, -1, 0, 4), (rock | 0x100, 0, 1, 2, 0, 1, 0, -4)])
        self.assertEqual(level.cells, [(1, [(0, 0), (0, 1)])])

    def test_what_is_left_out(self):
        self.assertEqual(self.flags(SHALLOW_WATER | WATER), ([], [collision.SHALLOW, collision.NO_VERTICES]))
        self.assertEqual(self.flags(85 << 24 | ONLY_VIEW, "spheres"), ([], [collision.BUSHES]))
        self.assertEqual(self.flags(ROCK, "spheres", materials={52: mapping.LEAVE_OUT}), ([], [collision.LEFT_OUT]))
        self.assertEqual(self.flags(DEEP_WATER | WATER, "spheres"), ([mapping.WATER_DEATH << 24], []))
        level, warnings = convert(hd2.collision([b"a"], {(0, 0, 0): (1, [("convexes", 0), ("spheres", 0), ("capsules", 0)])},
                                                spheres=[hd2.sphere()], convexes=[hd2.CONVEX], capsules=[hd2.CAPSULE]))
        self.assertEqual((level.cells, warnings), ([(1, [(0x82, 0)])], [collision.UNKNOWN_SHAPES] * 2))

    def test_only_shapes_can_be_glass(self):
        self.assertEqual(self.flags(GLASS, "spheres")[0], [mapping.PAVING << 24])
        self.assertEqual(self.flags(GLASS, "spheres", materials={62: 24})[0], [24 << 24])
        self.assertEqual(self.flags(GLASS, materials={62: 24})[0], [mapping.PAVING << 24])

    def test_built_in_materials(self):
        self.assertLessEqual(set(mapping.MATERIALS.values()), set(range(44)) - set(mapping.BREAKABLE))

    def test_bad_files(self):
        data = self.layered()
        for bad in (b"", b"Gif", data[:16], data[:100], data[:-4], data + b"\0" * 4, b"4DS\0" + data[4:], data[:4] + b"\6" + data[5:]):
            with self.assertRaises(ConversionError):
                collision.convert_collision(bad)
        with self.assertRaises(ConversionError):
            collision.convert_collision(hd2.collision([b"a"], {(0, 0, 0): (1, [("spheres", 1)])}, spheres=[hd2.sphere()]))
        with self.assertRaises(AlreadyMafia):
            collision.convert_collision(collision.convert_collision(data)[0])


class Places(unittest.TestCase):
    def near(self, found, wanted):
        for a, b in zip(found, wanted):
            for x, y in zip(a, b):
                self.assertAlmostEqual(x, y, 5)

    def scene(self, model, *objects):
        scene = Scene({"Tree": model}.get)
        scene.add_model(read_model(hd2.model([], [])))
        scene.add_objects(hd2.scene2(*objects))
        return scene

    def test_a_models_mesh(self):
        half = .5 ** .5
        model = hd2.model([], [hd2.frame(1, mesh((1, 0, 0), (0, 1, 0), (0, 0, 2)), 0, name=b"top")])
        plain = self.scene(model, hd2.placed(b"tree_1", b"Tree.i3d")).vertices(b"tree_1.top")
        scene = self.scene(model, hd2.placed(b"tree_1", b"Tree.i3d", position=(10, 0, 0), rotation=(half, 0, half, 0), scale=(2, 2, 2)))
        # A quarter turn about y takes x to z and z to -x (the planes in the game's files show which way the engine turns).
        self.near(scene.vertices(b"tree_1.top"), [(10 - 2 * z, 2 * y, 2 * x) for x, y, z in plain])

    def test_parents_and_missing_ones(self):
        model = hd2.model([], [hd2.frame(1, mesh((1, 0, 0)), 0, name=b"top")])
        plain = self.scene(model, hd2.placed(b"t", b"Tree.i3d")).vertices(b"t.top")
        scene = self.scene(model, hd2.placed(b"boat", kind=6, position=(0, 5, 0)),
                           hd2.placed(b"t", b"Tree.i3d", position=(1, 1, 1), parent=b"boat"), hd2.placed(b"u", b"Bush.i3d"))
        self.near(scene.vertices(b"t.top"), [tuple(a + b for a, b in zip(plain[0], (1, 6, 1)))])
        self.assertIsNone(scene.vertices(b"u.top"))
        self.assertEqual(scene.missing_models, {"Bush"})


class Effects(unittest.TestCase):
    def test_effects(self):
        data = hd2.chunk(201, hd2.effect(31), hd2.effect(8, b"plane_1.wing", (7, 8, 9)), hd2.effect(40))
        out, warnings = effects.convert_effects(data, {31: 5, 40: mapping.LEAVE_OUT})
        found = mafia.read_effects(out)
        self.assertEqual([(n, m[12:15], name) for n, m, name in found], [(5, (1, 2, 3), None), (8, (7, 8, 9), None)])
        self.assertEqual(warnings, [(effects.NUMBERS, 8), (effects.DETACHED, b"plane_1.wing"), (effects.LEFT_OUT, 40)])

    def test_the_older_version_keeps_the_frames(self):
        out, _ = effects.convert_effects(hd2.chunk(101, hd2.effect(8, b"wing")))
        self.assertEqual([(n, name) for n, _, name in mafia.read_effects(out)], [(8, b"wing")])
        self.assertEqual(mafia.read_effects(effects.convert_effects(hd2.chunk(101))[0]), [])

    def test_bad_files(self):
        good = hd2.chunk(201, hd2.effect(31, b"a"))
        for bad in (b"", good[:-1], good + b"\0", hd2.chunk(7), hd2.chunk(201, hd2.chunk(5)), hd2.chunk(201, hd2.chunk(1000))):
            with self.assertRaises(ConversionError):
                effects.convert_effects(bad)
        with self.assertRaises(AlreadyMafia):
            effects.convert_effects(hd2.chunk(100))


if __name__ == "__main__":
    unittest.main()
