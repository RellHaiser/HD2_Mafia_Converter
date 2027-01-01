import unittest

from hd2_mafia.animation import convert_animation
from hd2_mafia.binary import AlreadyMafia, ConversionError
from hd2_mafia.shadow import convert_shadow

from . import hd2_files as hd2
from . import mafia_reader as mafia


class Animations(unittest.TestCase):
    def test_every_kind_of_track(self):
        for keys in range(5):                                       # odd and even counts are padded differently
            vectors = [(t, (t, 2, 3)) for t in range(keys)]
            tracks = {
                b"all": {4: [(t, (1, 2, 3, t)) for t in range(keys)], 2: vectors, 8: vectors, 32: [(t, b"s%d" % t) for t in range(keys)]},
                b"position": {2: vectors}, b"notes": {16: [(t, 5 * t) for t in range(keys)]}, b"none": {}}
            length, found = mafia.read_animation(convert_animation(hd2.animation(tracks, 77)))
            tracks[b"all"][4] = [(t, (t, 1, 2, 3)) for t in range(keys)]
            self.assertEqual((length, found), (77, tracks))

    def test_bad_files(self):
        data = hd2.animation({b"a": {4: [(0, (0, 0, 0, 1))]}})
        for bad in (b"", data[:20], data[:-5], data[:4] + b"\x14\0" + data[6:]):
            with self.assertRaises(ConversionError):
                convert_animation(bad)
        with self.assertRaises(AlreadyMafia):
            convert_animation(convert_animation(data))


class Shadows(unittest.TestCase):
    def test_shadow(self):
        s = mafia.read_shadow(convert_shadow(hd2.shadow()))
        self.assertEqual((s.vertices, s.indices, s.parts), ([(1, 2, 3), (4, 5, 6), (7, 8, 9)], [0, 1, 2], [((3, 1), b"body")]))


if __name__ == "__main__":
    unittest.main()
