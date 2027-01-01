"""Where the vertices of a Hidden & Dangerous 2 mission's meshes are: scene.4ds, and the models that scene2.bin places.

Only what tree.klz needs: a frame's first detail level in world space, by the frame's name.
"""
import os
import struct

from .binary import ConversionError
from .hd2_model import FRAME_MODEL, FRAME_VISUAL, VIS_MIRROR, read_model

CHUNK_SCENE = 0x4C53
CHUNK_OBJECTS = 0x4000
CHUNK_OBJECT = 0x4010
(OBJECT_NAME, OBJECT_POSITION, OBJECT_ROTATION, OBJECT_UNLINKED_POSITION, OBJECT_SCALE, OBJECT_MODEL, OBJECT_TYPE,
 OBJECT_PARENT) = (0x10, 0x20, 0x22, 0x2C, 0x2D, 0x2012, 0x4011, 0x4020)
CHUNK_HEADER = 6
NO_MOVE = (0.0, 0.0, 0.0)
NO_TURN = (0.0, 0.0, 0.0, 1.0)      # x, y, z, w
NO_SCALE = (1.0, 1.0, 1.0)


def chunks(data, start, end):
    """The chunks between two places: (id, start of its content, its end)."""
    while start < end:
        if start + CHUNK_HEADER > end:
            raise ConversionError("a chunk ends too early (at 0x%x)" % start)
        kind, size = struct.unpack_from("<HI", data, start)
        if size < CHUNK_HEADER or start + size > end:
            raise ConversionError("a chunk of a wrong size (at 0x%x)" % start)
        yield kind, start + CHUNK_HEADER, start + size
        start += size


def text(data, start, end):
    return data[start:end].split(b"\0")[0]


def local_matrix(position, rotation, scale):
    """The three axes and the position, each as x, y, z: a point is moved as x * axis + y * axis + z * axis + position."""
    x, y, z, w = rotation
    sx, sy, sz = scale
    return ((sx * (1 - 2 * (y * y + z * z)), sx * 2 * (x * y - z * w), sx * 2 * (x * z + y * w)),
            (sy * 2 * (x * y + z * w), sy * (1 - 2 * (x * x + z * z)), sy * 2 * (y * z - x * w)),
            (sz * 2 * (x * z - y * w), sz * 2 * (y * z + x * w), sz * (1 - 2 * (x * x + y * y))),
            position)


def move(p, m):
    x, y, z = p
    a, b, c, d = m
    return (x * a[0] + y * b[0] + z * c[0] + d[0], x * a[1] + y * b[1] + z * c[1] + d[1], x * a[2] + y * b[2] + z * c[2] + d[2])


def product(a, b):
    origin = b[3]
    axes = [move(row, b) for row in a[:3]]
    return tuple(tuple(v - o for v, o in zip(axis, origin)) for axis in axes) + (move(a[3], b),)


class Frame:
    __slots__ = ("type", "parent", "position", "rotation", "scale", "mesh", "world")

    def __init__(self, kind, parent=None, position=NO_MOVE, rotation=NO_TURN, scale=NO_SCALE, mesh=None):
        self.type, self.parent, self.mesh, self.world = kind, parent, mesh, None
        self.position, self.rotation, self.scale = position, rotation, scale

    def matrix(self):
        if self.world is None:
            self.world = local_matrix(self.position, self.rotation, self.scale)
            if self.parent is not None:
                self.world = product(self.world, self.parent.matrix())
        return self.world


class Scene:
    """The frames of a mission by their names. `read_file(name)` gives the content of a model's file, or None."""

    def __init__(self, read_file):
        self.read_file = read_file
        self.models = {}                                # those placed, by their lower-case names
        self.frames = {}
        self.missing_models = set()

    def placed_model(self, name):
        key = name.lower()
        if key not in self.models:
            data = self.read_file(name)
            self.models[key] = None if data is None else read_model(data)
        return self.models[key]

    def add_model(self, model, parent=None, prefix=b""):
        added = []
        for f in model.frames:
            if not hasattr(f, "position"):              # an area has only its type
                added.append(Frame(f.type, parent))
                continue
            mesh = f.levels[0] if f.type == FRAME_VISUAL and f.levels and f.visual != VIS_MIRROR else None
            frame = Frame(f.type, added[f.parent - 1] if f.parent else parent, f.position, f.rotation, f.scale, mesh)
            added.append(frame)
            self.frames.setdefault(prefix + f.name, frame)

    def add_objects(self, data):
        """The content of a scene2.bin."""
        for kind, start, end in chunks(data, 0, len(data)):
            if kind != CHUNK_SCENE:
                continue
            for part, a, b in chunks(data, start, end):
                if part == CHUNK_OBJECTS:
                    for item, c, d in chunks(data, a, b):
                        if item == CHUNK_OBJECT:
                            self.add_object(data, c, d)

    def add_object(self, data, start, end):
        frame, kind, unlinked, name = None, 0, None, b""
        given = {}
        for part, a, b in chunks(data, start, end):
            if part == OBJECT_TYPE:
                kind = struct.unpack_from("<I", data, a)[0]
            elif part == OBJECT_NAME:
                name = text(data, a, b)
                frame = self.frames.get(name)
                if frame is None and kind:
                    frame = self.frames[name] = Frame(kind)
            elif part == OBJECT_POSITION:
                given["position"] = struct.unpack_from("<3f", data, a)
            elif part == OBJECT_UNLINKED_POSITION:
                unlinked = struct.unpack_from("<3f", data, a)
            elif part == OBJECT_ROTATION:
                w, x, y, z = struct.unpack_from("<4f", data, a)
                given["rotation"] = (x, y, z, w)
            elif part == OBJECT_SCALE:
                given["scale"] = struct.unpack_from("<3f", data, a)
            elif part == OBJECT_MODEL and frame is not None and frame.type == FRAME_MODEL:
                file = os.path.splitext(text(data, a, b).decode("cp1250", "replace"))[0]
                model = self.placed_model(file)
                if model is None:
                    self.missing_models.add(file)
                else:
                    self.add_model(model, frame, name + b".")
            elif part == OBJECT_PARENT and frame is not None:
                for inner, c, d in chunks(data, a, b):
                    if inner == OBJECT_NAME:
                        parent = self.frames.get(text(data, c, d))
                        if parent is not None:
                            given["parent"] = parent
                        elif unlinked is not None:
                            given["position"] = unlinked
                    break
        if frame is not None:
            for key, value in given.items():
                setattr(frame, key, value)

    def vertices(self, name):
        """The positions of a mesh's vertices in the world, or None."""
        frame = self.frames.get(name)
        if frame is None or frame.mesh is None:
            return None
        m = frame.matrix()
        data = frame.mesh.vertices
        return [move(struct.unpack_from("<3f", data, i), m) for i in range(0, len(data), 32)]


def entries(folder):
    """A folder's entries by their lower-case names."""
    try:
        return {n.lower(): os.path.join(folder, n) for n in os.listdir(folder)}
    except OSError:
        return {}


class Models:
    """Finds models in folders (with their subfolders), whatever the case of their names."""

    def __init__(self, folders):
        self.paths = {}
        for folder in folders:
            for root, _, files in os.walk(folder):
                for name in files:
                    if name.lower().endswith(".4ds"):
                        key = os.path.relpath(os.path.join(root, name), folder).replace("\\", "/").lower()[:-4]
                        self.paths.setdefault(key, os.path.join(root, name))

    def __call__(self, name):
        path = self.paths.get(name.replace("\\", "/").lower())
        if path is None:
            return None
        with open(path, "rb") as f:
            return f.read()


def mission_scene(folder, read_file):
    """The scene of a mission's folder, or None when it has no scene.4ds. `read_file`: see Scene."""
    files = entries(folder)
    if "scene.4ds" not in files:
        return None
    scene = Scene(read_file)
    with open(files["scene.4ds"], "rb") as f:
        scene.add_model(read_model(f.read()))
    if "scene2.bin" in files:
        with open(files["scene2.bin"], "rb") as f:
            scene.add_objects(f.read())
    return scene
