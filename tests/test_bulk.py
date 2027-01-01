import contextlib
import io
import os
import tempfile
import unittest

from hd2_mafia import bulk, collision, textures
from hd2_mafia.cli import main

from . import hd2_files as hd2
from . import mafia_reader as mafia

MODEL = hd2.model([hd2.material()], [hd2.frame(1, hd2.mesh(hd2.level()), 0)])
ANIMATED = hd2.model([hd2.material(0x44040000, b"fire00.bmp", alpha=b"Mask.bmp", anim=(2, 0, 0, 40, 0, 1))], [], animation=1)
ANIMATION = hd2.animation({b"a": {2: [(0, (1, 2, 3))]}})


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def put(self, name, data):
        path = self.path(*name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def files(self, folder):
        top = self.path(*folder.split("/"))
        return sorted(os.path.relpath(os.path.join(r, n), top).replace(os.sep, "/") for r, _, names in os.walk(top) for n in names)

    def run_main(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(a) for a in args]), code, out.getvalue())
        return out.getvalue()


class Bulk(Folder):
    def test_a_folder_with_subfolders(self):
        for name, data in (("in/a.4ds", MODEL), ("in/sub/B.4DS", ANIMATED), ("in/sub/b.5ds", ANIMATION), ("in/sub/b.6ds", hd2.shadow()),
                           ("in/readme.txt", b"x")):
            self.put(name, data)
        text = self.run_main(self.path("in"), "-o", self.path("out"))
        self.assertEqual(self.files("out"), ["a.4ds", "sub/B.4DS", "sub/b.5ds", "sub/b.6ds"])
        self.assertIn("2 models, 1 animation, 1 shadow", text)
        with open(self.path("out", "a.4ds"), "rb") as f:
            mafia.read_model(f.read())

    def test_one_file_brings_its_companions(self):
        for name, data in (("a.4ds", ANIMATED), ("a.5ds", ANIMATION), ("ab.5ds", ANIMATION)):
            self.put(name, data)
        self.run_main(self.path("a.4ds"))
        self.assertEqual(self.files("mafia"), ["a.4ds", "a.5ds"])

    def test_a_missing_animation_is_reported(self):
        self.put("a.4ds", ANIMATED)
        self.assertIn(bulk.MISSING_ANIMATION, self.run_main(self.path("a.4ds")))

    def test_wildcards(self):
        for name in ("w_a.4ds", "w_b.4ds", "x.4ds", "w_c.txt"):
            self.put(name, MODEL)
        self.run_main(self.path("w_*"), "-o", self.path("out"))
        self.assertEqual(self.files("out"), ["w_a.4ds", "w_b.4ds"])

    def test_several_folders_stay_apart(self):
        self.put("one/a.4ds", MODEL)
        self.put("two/a.4ds", MODEL)
        self.run_main(self.path("one"), self.path("two"), "-o", self.path("out"))
        self.assertEqual(self.files("out"), ["one/a.4ds", "two/a.4ds"])

    def test_two_files_of_one_name_do_not_replace_each_other(self):
        a, b = self.put("one/a.4ds", MODEL), self.put("two/a.4ds", MODEL)
        self.assertIn("has the same output file as", self.run_main(a, b, "-o", self.path("out"), code=1))

    def test_a_bad_file_does_not_stop_the_others(self):
        self.put("in/a.4ds", MODEL[:50])
        self.put("in/b.4ds", MODEL)
        text = self.run_main(self.path("in"), self.path("nothing"), "-o", self.path("out"), code=1)
        self.assertEqual(self.files("out"), ["b.4ds"])
        self.assertIn("FAILED (2)", text)

    def test_existing_files_stay_unless_told(self):
        self.put("in/a.4ds", MODEL)
        self.put("out/a.4ds", b"mine")
        args = self.path("in"), "-o", self.path("out")
        self.assertIn("already there: 1 file", self.run_main(*args))
        with open(self.path("out", "a.4ds"), "rb") as f:
            self.assertEqual(f.read(), b"mine")
        self.run_main(*args, "--overwrite")
        with open(self.path("out", "a.4ds"), "rb") as f:
            mafia.read_model(f.read())

    def test_originals_are_never_replaced(self):
        path = self.put("in/a.4ds", MODEL)
        self.run_main(self.path("in"), "-o", self.path("in"), "--overwrite", code=1)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), MODEL)

    def test_output_inside_the_input_is_not_converted_again(self):
        self.put("in/a.4ds", MODEL)
        for _ in range(2):
            self.run_main(self.path("in"), "-o", self.path("in", "out"), "-f")
        self.assertEqual(self.files("in"), ["a.4ds", "out/a.4ds"])

    def test_mafias_own_files_are_skipped(self):
        self.put("in/a.4ds", hd2.model(version=29))
        self.assertIn("already in Mafia's format: 1 file", self.run_main(self.path("in"), "-o", self.path("out")))

    def test_check_writes_nothing(self):
        self.put("in/a.4ds", MODEL)
        self.put("maps/wood.bmp", hd2.bmp())
        self.run_main(self.path("in"), "-o", self.path("out"), "--maps", self.path("maps"), "--check")
        self.assertFalse(os.path.exists(self.path("out")))

    def test_many_files_in_several_processes(self):
        for i in range(60):
            self.put("in/%02d.4ds" % i, MODEL if i != 30 else b"broken")
        self.run_main(self.path("in"), "-o", self.path("out"), "-j", 3, "--report", self.path("report.txt"), code=1)
        self.assertEqual(len(self.files("out")), 59)
        with open(self.path("report.txt"), encoding="utf-8") as f:
            self.assertIn("30.4ds: not a .4ds file", f.read())


class Missions(Folder):
    def setUp(self):
        super().setUp()
        triangle = hd2.level(3, ((0, 1, 2),))
        self.put("game/MODELS/Trees/Tree.4ds", hd2.model([], [hd2.frame(1, hd2.mesh(triangle), 0, name=b"top")]))
        for name in ("A", "B"):
            self.put("game/Missions/%s/Scene.4ds" % name, MODEL)
            self.put("game/Missions/%s/scene2.bin" % name, hd2.scene2(hd2.placed(b"t", b"trees\\tree.i3d")))
            self.put("game/Missions/%s/effects.bin" % name, hd2.chunk(201, hd2.effect(31)))
            self.put("game/Missions/%s/tree.klz" % name, hd2.collision(
                [b"t.top"], {(0, 0, 0): (1, [("faces", 0)])}, faces=[hd2.face(52 << 24, 0, (0, 1, 2))]))

    def read(self, *parts):
        with open(self.path(*parts), "rb") as f:
            return f.read()

    def test_missions(self):
        text = self.run_main(self.path("game", "Missions"), "-o", self.path("out"))
        self.assertEqual(self.files("out"), [m + n for m in ("A/", "B/") for n in ("Scene.4ds", "effects.bin", "tree.klz")])
        self.assertIn("2 models, 2 collision files, 2 effects files", text)
        self.assertNotIn(collision.NO_VERTICES, text)           # (found in the game's own folder of models)
        self.assertEqual(mafia.read_collision(self.read("out", "A", "tree.klz")).shapes[0][0][0], 2 << 24)
        self.assertEqual(mafia.read_effects(self.read("out", "A", "effects.bin"))[0][0], 31)

    def test_one_file_and_other_models(self):
        klz = self.path("game", "Missions", "A", "tree.klz")
        os.makedirs(self.path("empty"))
        self.assertIn(collision.NO_VERTICES, self.run_main(klz, "--models", self.path("empty"), "-o", self.path("out")))
        self.assertEqual(self.files("out"), ["tree.klz"])
        mafia.read_collision(self.read("out", "tree.klz"))

    def test_a_broken_scene_is_reported(self):
        self.put("game/Missions/A/Scene.4ds", b"broken")
        text = self.run_main(self.path("game", "Missions", "A", "tree.klz"), "-o", self.path("out"))
        self.assertIn("the mission's scene cannot be read", text)

    def test_mapping_files(self):
        materials = self.put("materials.txt", b"\xef\xbb\xbf# mine\n52 = 9  # rock\n\n")
        effects = self.put("effects.txt", b"31 = -\r\n")
        self.run_main(self.path("game", "Missions", "A"), "-o", self.path("out"), "--materials", materials, "--effects", effects)
        self.assertEqual(mafia.read_collision(self.read("out", "tree.klz")).shapes[0][0][0], 9 << 24)
        self.assertEqual(mafia.read_effects(self.read("out", "effects.bin")), [])
        for bad in (b"52", b"a = 1", b"1 = 256", b"300 = 1", b"1 = -2"):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main([self.root, "--materials", self.put("bad.txt", bad)])

    def test_several_processes(self):
        for i in range(4):
            self.put("game/Missions/%d/tree.klz" % i, self.read("game", "Missions", "A", "tree.klz"))
        self.run_main(self.path("game", "Missions"), "-o", self.path("out"), "-j", 2)
        self.assertEqual(len(self.files("out")), 10)


class Textures(Folder):
    def test_copies_what_the_models_use(self):
        self.put("in/a.4ds", MODEL)
        self.put("in/b.4ds", ANIMATED)
        for name in ("m1/WOOD.bmp", "m1/other.bmp", "m2/wood.bmp", "m2/sub/fire00.bmp"):
            self.put(name, hd2.bmp())
        self.put("m2/mask.bmp", hd2.bmp(32))
        text = self.run_main(self.path("in"), "-o", self.path("out"), "-m", self.path("m1"), "-m", self.path("m2"))
        self.assertEqual(self.files("out/maps"), ["WOOD.bmp", "fire00.bmp", "mask.bmp"])
        self.assertIn("Textures not found (1):\n  fire01.bmp", text)
        self.assertIn("Mask.bmp: an opacity map with 32 bits", text)

    def test_images(self):
        good = [("a.bmp", hd2.bmp()), ("b.bmp", hd2.bmp(24)), ("c.tga", bytes([0, 0, 2]) + bytes(13) + bytes([32, 0]))]
        bad = [("d.bmp", hd2.bmp(compression=1)), ("e.bmp", b"DDS " + bytes(100)), ("f.tga", bytes([0, 0, 10]) + bytes(13) + bytes([32, 0])),
               ("g.bmp", hd2.bmp(4)), ("h.dds", bytes(60)), ("i.bmp", b"BM")]
        for name, data in good + bad:
            self.assertEqual(textures.problem(self.put(name, data)) is None, (name, data) in good, name)


if __name__ == "__main__":
    unittest.main()
