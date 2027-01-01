import random
import struct
import unittest

from hd2_mafia import mafia_model
from hd2_mafia.binary import AlreadyMafia, ConversionError
from hd2_mafia.mafia_model import convert_model

from . import hd2_files as hd2
from . import mafia_reader as mafia


def convert(*args, **kw):
    data, warnings, _ = convert_model(hd2.model(*args, **kw))
    return mafia.read_model(data), [kind for kind, _ in warnings]


class Near(unittest.TestCase):
    def near(self, a, b, places=5):
        self.assertEqual(len(a), len(b))
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places)


class Materials(Near):
    def test_colours_change_places(self):
        m, warnings = convert([hd2.material()])
        m = m.materials[0]
        self.near(m.diffuse, (.1, .2, .3))
        self.near(m.ambient, (.4, .5, .6))
        self.near(m.emissive, (.7, .8, .9))
        self.assertEqual((m.alpha, m.texture, m.flags), (.5, b"wood.bmp", 0x40000))
        self.assertEqual(warnings, [])

    def test_specular_is_reported(self):
        self.assertEqual(convert([hd2.material(specular=.5)])[1], [mafia_model.SPECULAR])

    def test_all_textures(self):
        m, _ = convert([hd2.material(0x440C0000, b"fire00.bmp", b"env.bmp", b"fire_a.bmp", (3, 1, 0, 40, 0, 1)), hd2.material()])
        m = m.materials[0]
        self.assertEqual((m.texture, m.env, m.alpha_map, m.anim), (b"fire00.bmp", b"env.bmp", b"fire_a.bmp", (3, 1, 0, 40, 0, 1)))

    def test_additive_bit_moves_and_first_level_bit_goes(self):
        m, _ = convert([hd2.material(0x40880 | 0x40000000, alpha=b"a.bmp")])
        self.assertEqual(m.materials[0].flags, 0xC0040000)
        self.assertEqual(m.materials[0].alpha_map, b"")             # Mafia reads none for an additive one

    def test_texture_names(self):
        _, _, model = convert_model(hd2.model([hd2.material(0x46040000, b"fire00.bmp", alpha=b"mask00.bmp", anim=(3, 0, 0, 1, 0, 1)),
                                               hd2.material(0x440C0000, b"a.bmp", b"env.bmp", b"", (1, 1, 0, 1, 0, 1))]))
        names, alphas = mafia_model.textures_of(model)
        self.assertEqual(names, {b"fire00.bmp", b"fire01.bmp", b"fire02.bmp", b"a.bmp", b"env.bmp"})
        self.assertEqual(alphas, {b"mask00.bmp", b"mask01.bmp", b"mask02.bmp"})


class Frames(Near):
    def test_common_data(self):
        m, _ = convert([], [hd2.frame(6, hd2.box(), name=b"a", properties=b"mass 5", scale=(2, 3, 4))], animation=7)
        f = m.frames[0]
        self.assertEqual((f.position, f.scale, f.name, f.properties, f.flags), ((1, 2, 3), (2, 3, 4), b"a", b"mass 5", 0x09))
        self.near(f.rotation, (.9, .1, .2, .3))
        self.assertEqual(f.box, (0, 0, 0, 1, 2, 3))
        self.assertEqual((m.animation, m.stamp), (1, hd2.STAMP))

    def test_sector_with_portals(self):
        corners = struct.pack("<16f", *range(16))
        portal = bytes([3]) + struct.pack("<4fI2fI", 0, 1, 0, 5, 0x44, 100, 200, 77) + corners[:48]
        long = bytes([10]) + struct.pack("<4fI2fI", 0, 1, 0, 5, 4, 1, 2, 0) + bytes(160)
        data = struct.pack("<I3i", 0x861, 3, 4, 1) + hd2.box() + corners + struct.pack("<3H", 0, 1, 2) + bytes([2]) + portal + long
        m, warnings = convert([], [hd2.frame(5, data)])
        f = m.frames[0]
        self.assertEqual((f.sector_flags, f.group, f.faces, f.box), (0x841, 0, (0, 1, 2), (0, 0, 0, 1, 2, 3)))
        self.assertEqual(f.vertices, (0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14))
        p = f.portals[0]
        self.assertEqual((p.flags, p.ranges, p.plane, p.vertices), (0x44, (100, 200), (0, 1, 0, 5), (0, 1, 2, 4, 5, 6, 8, 9, 10)))
        self.assertEqual(len(f.portals[1].vertices), 24)
        self.assertEqual(warnings, [mafia_model.PORTAL])

    def test_occluder_target_and_plain_frames(self):
        occluder = struct.pack("<2i8f3H", 2, 1, 1, 2, 3, 9, 4, 5, 6, 9, 0, 1, 1)
        m, _ = convert([], [hd2.frame(12, occluder), hd2.frame(7, struct.pack("<HB2H", 1, 2, 0, 4)), hd2.frame(14),
                            hd2.frame(8, name=b"last")])
        self.assertEqual(m.frames[0].vertices, (1, 2, 3, 4, 5, 6))
        self.assertEqual((m.frames[1].mode, m.frames[1].targets), (1, [0, 4]))
        self.assertEqual(m.frames[3].name, b"last")

    def test_light(self):
        light = struct.pack("<12f2I10f", 1, .5, .25, 9, *[0] * 8, 2, 2, 3, 0, 0, 40, 1, 1, 0, 0, .5, .75)
        m, warnings = convert([], [hd2.frame(2, light)])
        self.assertEqual(m.frames[0].light, (2, 2, 3, 1, .5, .25, 0, 40, .5, .75))
        self.assertEqual(warnings, [mafia_model.LIGHT])

    def test_frames_mafia_cannot_load_become_dummies(self):
        frames = [hd2.frame(4, name=b"sound"), hd2.frame(1, struct.pack("<I", 0) + hd2.text(b"p.bmp"), 9, name=b"smoke"),
                  hd2.frame(1, b"", 11), hd2.frame(1, struct.pack("<BBH", 1, 0, 0), 7), hd2.frame(6, hd2.box(), parent=2)]
        m, warnings = convert([], frames)
        self.assertEqual([f.type for f in m.frames], [6] * 5)
        self.assertEqual((m.frames[1].name, m.frames[4].parent), (b"smoke", 2))
        self.assertEqual(warnings, [mafia_model.REPLACED] * 4)

    def test_lens_mirror_projector_billboard(self):
        mirror = (hd2.box() + struct.pack("<4f", 1, 2, 3, 4) + struct.pack("<16f", *range(16)) + struct.pack("<5f", 1, .5, .25, 9, 100)
                  + struct.pack("<2i4f3H", 1, 1, 7, 8, 9, 9, 0, 0, 0))
        frames = [hd2.frame(1, bytes([3]) + struct.pack("<ffHffHffH", .1, 1, 0, .5, 1, 1, 1, 2, 0), 6), hd2.frame(1, mirror, 8),
                  hd2.frame(1, struct.pack("<BBH", 1, 4, 1), 7)]
        frames += [hd2.frame(1, hd2.mesh(hd2.level()) + struct.pack("<IB", 1, mode), 4) for mode in range(5)]
        m, warnings = convert([hd2.material()], frames)
        self.assertEqual(m.frames[0].glows, [(.5, 1), (1, 1)])      # the third has the second's material
        self.assertEqual(warnings, [mafia_model.LENS_MATERIAL, mafia_model.LENS_SIZE])
        f = m.frames[1]
        self.assertEqual((f.bound, f.color, f.range, f.vertices), ((0, 0, 0, 1, 2, 3, 1, 2, 3, 4), (1, .5, .25), 100, (7, 8, 9)))
        self.assertEqual(f.matrix, tuple(range(16)))
        self.assertEqual(m.frames[2].projector, (1, 4, 1))
        self.assertEqual([(f.axis, f.mode) for f in m.frames[3:]], [(1, 0), (1, 1), (1, 2), (1, 2), (1, 3)])


class Meshes(Near):
    def test_levels_and_sharing(self):
        m, warnings = convert([hd2.material()], [
            hd2.frame(1, hd2.mesh(hd2.level(distance=100), hd2.level(3, [(2, 1, 0)], 0, 400)), 0, 0x38B0),
            hd2.frame(1, hd2.mesh(shares=1), 0), hd2.frame(1, hd2.mesh(), 0)])
        a, b, c = m.frames
        self.assertEqual([(x.distance, x.count, x.groups) for x in a.levels],
                         [(100, 4, [((0, 1, 2, 1, 2, 3), 1)]), (400, 3, [((2, 1, 0), 0)])])
        self.assertEqual(struct.pack("<8f", *a.levels[0].vertices[3]), hd2.vertex(3))
        self.assertIs(a.levels, b.levels)
        self.assertEqual((c.levels, a.visual_flags, warnings), ([], 0x3800, []))

    def test_texture_levels_and_extra_data(self):
        uvs = [(.5, i) for i in range(4)]
        m, warnings = convert([hd2.material()], [hd2.frame(1, hd2.mesh(hd2.level(extra=3), hd2.level(uvs=uvs, distance=9)), 0)])
        first, second = m.frames[0].levels
        self.assertEqual([v[:6] for v in second.vertices], [v[:6] for v in first.vertices])
        self.assertEqual([v[6:] for v in second.vertices], uvs)
        self.assertEqual(warnings, [mafia_model.EXTRA_DATA, mafia_model.TEXTURE_LEVELS])


def random_pose(rng, count):
    """Joint matrices that are no rotations even: the two ways must agree for any."""
    return [tuple(0 if i % 4 == 3 and i < 15 else 1 if i == 15 else rng.uniform(-2, 2) for i in range(16)) for _ in range(count)]


class Skins(Near):
    PARENTS = [0, 1, 1]
    WEIGHTS = [(2, 0), (1, 0), (3, 64), (0, 0), (2, 128), (1, 200), (3, 0), (2, 1)]
    COUNT = 10                                                      # two more vertices than weights

    def setUp(self):
        self.rng = random.Random(1)
        self.matrices = random_pose(self.rng, 3)
        faces = [(i, i + 1, i + 2) for i in range(self.COUNT - 2)]
        self.level = hd2.level(self.COUNT, faces)
        self.data = hd2.mesh(self.level) + hd2.skin(self.PARENTS, self.matrices, self.WEIGHTS)
        # (The joints in another order than their numbers)
        self.joints = [hd2.joint(1, 1), hd2.joint(0, 1), hd2.joint(2, 3)]

    def hd2_skinned(self, i, pose):
        """Hidden & Dangerous 2's way: a vertex by its joint, blended with the joint's parent."""
        v = struct.unpack("<8f", hd2.vertex(i))[:3]
        joint, weight = self.WEIGHTS[i] if i < len(self.WEIGHTS) else (0, 0)

        def moved(j):
            return mafia.transform(v, mafia.product(self.matrices[j - 1], pose[j - 1])) if j else v
        if not weight:
            return moved(joint)
        return tuple(a * (1 - weight / 256) + b * weight / 256 for a, b in zip(moved(joint), moved(self.PARENTS[joint - 1])))

    def check(self, f):
        level, skin = f.levels[0], f.skins[0]
        # A vertex's first coordinate is its old number
        order = [int(v[0]) for v in level.vertices]
        self.assertEqual(sorted(order), list(range(self.COUNT)))
        faces = [order[i] for i in level.groups[0][0]]
        self.assertEqual(faces, [k for i in range(self.COUNT - 2) for k in (i, i + 1, i + 2)])
        self.assertEqual(skin.still, 3)
        pose = random_pose(self.rng, 3)
        for old, position in zip(order, mafia.mafia_skinned(level, skin, pose)):
            self.near(position, self.hd2_skinned(old, pose), 3)
        return order

    def test_same_movement(self):
        m, warnings = convert([hd2.material()], [hd2.frame(1, self.data, 2)] + self.joints)
        self.check(m.frames[0])
        self.assertEqual(warnings, [])
        self.near(m.frames[1].matrix, (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2, 0, 0, 0, 1, 1))

    def test_morph_targets_follow_the_vertices(self):
        def part(indices, count):
            data = b"".join(struct.pack("<6f", k, t, 0, 0, 0, 0) for k in (indices or range(count)) for t in range(2))
            return struct.pack("<H", count) + data + (b"\1" + struct.pack("<%dH" % count, *indices) if indices else b"\0")
        morph = bytes([2, 3, 1]) + part([7, 2, 5], 3) + part(None, 4) + struct.pack("<H", 0) + hd2.box() + struct.pack("<4f", 1, 2, 3, 4)
        m, _ = convert([hd2.material()], [hd2.frame(1, self.data + morph, 3)] + self.joints)
        f = m.frames[0]
        order = self.check(f)
        self.assertEqual([len(p.data) for p in f.morph.parts], [6, 8, 0])
        for p in f.morph.parts[:2]:
            # Each target's first coordinate is the vertex it was made for
            self.assertEqual([order[i] for i in p.indices], [int(v[0]) for v in p.data[::2]])
        self.assertEqual(f.morph.bound, (0, 0, 0, 1, 2, 3, 1, 2, 3, 4))

    def test_a_shared_skinned_mesh_gets_its_own_copy(self):
        skin = hd2.skin(self.PARENTS, self.matrices, self.WEIGHTS)
        frames = [hd2.frame(1, hd2.mesh(self.level), 0), hd2.frame(1, hd2.mesh(shares=1) + skin, 2)]
        frames += [hd2.joint(1, 2), hd2.joint(0, 2), hd2.joint(2, 2), hd2.frame(1, hd2.mesh(shares=2), 0), hd2.frame(1, hd2.mesh(shares=1), 0)]
        m, _ = convert([hd2.material()], frames)
        self.check(m.frames[1])
        for i in (0, 5, 6):                                         # the others keep the first's order
            self.assertEqual([v[0] for v in m.frames[i].levels[0].vertices], list(range(self.COUNT)))

    def test_joints_that_do_not_fit_are_refused(self):
        for joints in (self.joints[:2], self.joints + [hd2.joint(2, 1)], self.joints + [hd2.joint(3, 1)]):
            with self.assertRaisesRegex(ConversionError, "joints below the skin"):
                convert([hd2.material()], [hd2.frame(1, self.data, 2)] + joints)


class BadFiles(unittest.TestCase):
    def test_other_files(self):
        for data in (b"", b"5DS\0", hd2.model(version=40)):
            with self.assertRaises(ConversionError):
                convert_model(data)
        with self.assertRaises(AlreadyMafia):
            convert_model(hd2.model(version=29))

    def test_every_shortened_file_is_an_error(self):
        data = hd2.model([hd2.material()], [hd2.frame(1, hd2.mesh(hd2.level()), 0), hd2.frame(6, hd2.box())])
        for size in range(len(data)):
            with self.assertRaises(ConversionError):
                convert_model(data[:size])

    def test_references_to_nothing(self):
        for frames in ([hd2.frame(1, hd2.mesh(hd2.level(mat=2)), 0)], [hd2.frame(1, hd2.mesh(hd2.level(faces=[(0, 1, 4)])), 0)],
                       [hd2.frame(1, hd2.mesh(shares=1), 0)], [hd2.frame(6, hd2.box(), parent=1)],
                       [hd2.frame(7, struct.pack("<HBH", 1, 1, 2))]):
            with self.assertRaises(ConversionError):
                convert([hd2.material()], frames)


if __name__ == "__main__":
    unittest.main()
