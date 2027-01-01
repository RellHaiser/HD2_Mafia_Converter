"""Writes a Hidden & Dangerous 2 model as Mafia's .4ds (version 29), for its engine LS3DF 1.2.

Most of the two formats is the same data in another order. What is not:
  - Mafia has no specular colours, no lens flare sizes and no second billboard mode that faces the camera.
  - A skin: Hidden & Dangerous 2 gives each vertex its joint and the weight of the joint's parent. Mafia has the vertices
    sorted by joint: those that the joint moves alone, then those it shares with one other joint, last those that no joint
    moves. So the vertices get a new order, and the faces and morph targets that refer to them new numbers.
"""
import struct
from array import array

from . import hd2_model as hd2
from .binary import ConversionError, drop_w, pack_bound, pack_string

MAX_MATERIALS = 5000
MAX_FRAMES = 10000
MAX_JOINTS = 64
MAX_PORTAL_VERTICES = 8

MAT_ADDITIVE = 0x80000000
MAT_HD2_ADDITIVE = 0x80             # Mafia: part of the environment map's scale
MAT_FIRST_LEVEL = 0x800             # Mafia only: drawn from the first detail level
FRAME_ON, FRAME_LOCKED, FRAME_ROTATION_VALID = 0x01, 0x80, 0x08
VISUAL_TEXTURE_LEVELS = 0x10        # the levels are textures only (written as whole levels here)
VISUAL_NO_MIRROR = 0x20             # Mafia only: the mirrors leave it out
VISUAL_LOD_FROM_FRAME = 0x80        # Mafia: one average light for the whole mesh
SECTOR_FLAGS = 0x941                # what the files of both games use
# Facing the camera, without and with the frame's scale, are one mode in Mafia
BILLBOARD_MODES = {0: 0, 1: 1, 2: 2, 3: 2, 4: 3}

SPECULAR = "specular highlights are lost (Mafia has none)"
LENS_SIZE = "lens flare sizes are lost (Mafia takes the texture's size)"
LENS_MATERIAL = "lens flare elements without a material are left out"
BILLBOARD_SCALE = "a billboard now takes its frame's scale"
TEXTURE_LEVELS = "detail levels of textures only are written as whole meshes"
EXTRA_DATA = "extra data of vertices is lost"
LIGHT = "a light's fall-off is only approximate"
REPLACED = "a frame Mafia cannot load is now a dummy"
PORTAL = "a portal with more than 8 vertices is cut to 8"

# A light's attenuation has no counterpart; these types fade by distance
LIGHT_FOG, LIGHT_POINT_FOG = 5, 7


class ModelWriter:
    def __init__(self, model):
        self.model = model
        self.frames = model.frames
        self.out = bytearray()
        self.warnings = []
        self.orders = {}            # the new vertex order of each level, by frame index
        self.boxes = self.find_joint_boxes()

    def warn(self, kind, frame=None):
        name = frame.name.decode("cp1250", "replace") if frame is not None else ""
        self.warnings.append((kind, name))

    def put(self, fmt, *values):
        self.out += struct.pack("<" + fmt, *values)

    # ---- joints ----

    def find_joint_boxes(self):
        """Checks that every skin has its joints below it, as the game looks for them; returns the joints' boxes.

        Mafia counts the joints below the skin and reads as many parts of it from memory: a wrong number would crash it.
        """
        children = [[] for _ in range(len(self.frames) + 1)]
        for i, f in enumerate(self.frames):
            children[f.parent].append(i)
        boxes = {}
        for i, f in enumerate(self.frames):
            if f.skin is None:
                continue
            found, stack = [], list(children[i + 1])
            while stack:
                k = stack.pop()
                if self.frames[k].type == hd2.FRAME_JOINT:
                    found.append(k)
                stack += children[k + 1]
            count = len(f.skin.joints)
            if count > MAX_JOINTS:
                raise ConversionError("a skin with %d joints (Mafia: at most %d)" % (count, MAX_JOINTS))
            if sorted(self.frames[k].index for k in found) != list(range(count)):
                raise ConversionError("the joints below the skin '%s' are not the %d it needs (Mafia would crash)"
                                      % (f.name.decode("cp1250", "replace"), count))
            for k in found:
                boxes[k] = struct.unpack("<8f", f.skin.joints[self.frames[k].index][1])
        return boxes

    def joint_matrix(self, index):
        """The joint's box as the transformation of a cube from -1 to 1 (Mafia's game does not use it)."""
        size, centre = [0.01] * 3, [0.0] * 3
        box = self.boxes.get(index)
        if box and all(box[a] <= box[a + 4] for a in range(3)):
            size = [(box[a + 4] - box[a]) / 2 for a in range(3)]
            centre = [(box[a + 4] + box[a]) / 2 for a in range(3)]
        return struct.pack("<16f", size[0], 0, 0, 0, 0, size[1], 0, 0, 0, 0, size[2], 0, *centre, 1)

    # ---- materials ----

    def material(self, m):
        flags = m.flags & ~(MAT_HD2_ADDITIVE | MAT_FIRST_LEVEL)
        if m.flags & MAT_HD2_ADDITIVE:
            flags |= MAT_ADDITIVE
        self.put("I", flags)
        self.put("10f", *m.ambient[:3], *m.diffuse[:3], *m.emissive[:3], m.opacity)
        if flags & hd2.MAT_ENV_TEXTURE:
            self.put("f", m.env_factor)
            self.out += pack_string(m.env)
        self.out += pack_string(m.texture)
        if hd2.has_alpha_map(flags, m.texture):
            self.out += pack_string(m.alpha)
        if flags & hd2.MAT_ANIMATED:
            self.out += m.anim
        if m.power and any(m.specular[:3]):
            self.warn(SPECULAR)

    # ---- meshes ----

    def skin_order(self, level, weights, skin):
        """The vertices in Mafia's order, and each joint's vertices: how many alone, the weights of the shared ones."""
        count = len(skin.joints)
        alone = [[] for _ in range(count + 1)]
        shared = [[] for _ in range(count + 1)]
        if len(weights) > level.count:
            raise ConversionError("a skin with more weights than vertices")
        for i, (joint, parent_weight) in enumerate(weights):
            if joint > count:
                raise ConversionError("a vertex of joint %d, of %d" % (joint, count))
            (shared if parent_weight and joint else alone)[joint].append(i)
        order, parts = [], []
        for joint in range(1, count + 1):
            order += alone[joint] + shared[joint]
            parts.append((len(alone[joint]), [1 - weights[i][1] / 256 for i in shared[joint]]))
        still = alone[0] + list(range(len(weights), level.count))
        return order + still, parts, len(still)

    def level(self, level, order, frame):
        vertices, number = level.vertices, None
        if order is not None:
            vertices = b"".join([vertices[32 * i:32 * i + 32] for i in order])
            number = new_numbers(order)
        if level.texture_only:
            self.warn(TEXTURE_LEVELS, frame)
        if level.has_extra:
            self.warn(EXTRA_DATA, frame)
        self.put("fH", level.distance, level.count)
        self.out += vertices
        self.put("B", len(level.groups))
        for faces, material in level.groups:
            if material > len(self.model.materials):
                raise ConversionError("a mesh with material %d, of %d" % (material, len(self.model.materials)))
            indices = struct.unpack("<%dH" % (len(faces) // 2), faces)
            if indices and max(indices) >= level.count:
                raise ConversionError("a face with vertex %d, of %d" % (max(indices), level.count))
            if number is not None:
                faces = struct.pack("<%dH" % len(indices), *[number[i] for i in indices])
            self.put("H", len(indices) // 3)
            self.out += faces
            self.put("H", material)

    def mesh(self, index, f):
        skins = None
        if f.skin is not None:
            skins = [self.skin_order(level, weights, f.skin) for level, weights in zip(f.levels, f.skin.weights)]
            self.orders[index] = [order for order, _, _ in skins]
        if f.shares and skins is None and f.shares - 1 not in self.orders:
            self.put("H", f.shares)
        else:
            # A mesh of its own, also where a skin's order of the vertices keeps it from sharing
            orders = self.orders.get(index) or [None] * len(f.levels)
            self.put("HB", 0, len(f.levels))
            for level, order in zip(f.levels, orders):
                self.level(level, order, f)
        if f.visual in (hd2.VIS_SKIN, hd2.VIS_SKIN_MORPH):
            for i in range(len(f.levels)):
                if skins is None:
                    self.put("B", 0)
                else:
                    self.skin_level(f.skin, *skins[i][1:])
        if f.visual in (hd2.VIS_SKIN_MORPH, hd2.VIS_MORPH):
            self.morph(f, self.orders.get(index))
        if f.visual == hd2.VIS_BILLBOARD:
            if f.mode == 3 and any(abs(s - 1) > 1e-3 for s in f.scale):
                self.warn(BILLBOARD_SCALE, f)
            # (Out of range: what the engines make of it)
            self.put("IB", f.axis, BILLBOARD_MODES.get(f.mode, 1))

    def skin_level(self, skin, parts, still):
        self.put("Bi", len(parts), still)
        self.out += drop_w(skin.box)
        for (matrix, box), parent, (alone, weights) in zip(skin.joints, skin.parents, parts):
            if parent > len(parts):
                raise ConversionError("a joint with parent %d, of %d" % (parent, len(parts)))
            self.out += matrix
            self.put("3i", alone, len(weights), parent)
            self.out += drop_w(box)
            self.put("%df" % len(weights), *weights)

    def morph(self, f, orders):
        morph = f.morph
        if morph is None:
            self.put("B", 0)
            return
        if morph.level_count > len(f.levels):
            raise ConversionError("morph targets for a detail level that is not there")
        self.put("3B", morph.targets, morph.channels, morph.level_count)
        numbers = [new_numbers(order) for order in orders] if orders else None
        for i, part in enumerate(morph.parts):
            level = i // morph.channels
            self.put("H", part.count)
            if not part.count:
                continue
            indices = part.indices
            if max(indices or (part.count - 1,)) >= f.levels[level].count:
                raise ConversionError("a morph target for a vertex that is not there")
            if numbers:
                indices = [numbers[level][k] for k in (range(part.count) if indices is None else indices)]
            self.out += part.data
            self.put("B", indices is not None)
            if indices is not None:
                self.put("%dH" % part.count, *indices)
        self.out += pack_bound(morph.bound)

    # ---- frames ----

    def lens(self, f):
        glows, material = [], 0
        for position, size, new_material in f.glows:
            material = new_material or material             # 0: the element before's
            if material > len(self.model.materials):
                raise ConversionError("a lens flare with a material that is not there")
            if not material:
                self.warn(LENS_MATERIAL, f)
                continue
            if size != 1:
                self.warn(LENS_SIZE, f)
            glows.append((position, material))
        self.put("B", len(glows))
        for glow in glows:
            self.put("fH", *glow)

    def light(self, f):
        v = struct.unpack("<12f2I10f", f.light)
        color, mode, kind, power, reach = v[:3], v[12], v[13], v[14], v[17]
        near = v[19] if kind in (LIGHT_FOG, LIGHT_POINT_FOG) else 0.0
        self.warn(LIGHT, f)
        self.put("2I8f", mode, kind, power, *color, near, reach, v[22], v[23])

    def sector(self, f):
        self.put("2I2i", f.sector_flags & SECTOR_FLAGS, 0, len(f.vertices) // 16, len(f.faces) // 6)
        self.out += drop_w(f.vertices) + f.faces + drop_w(f.box)
        self.put("B", len(f.portals))
        for p in f.portals:
            vertices = p.vertices[:16 * MAX_PORTAL_VERTICES]
            if len(vertices) < len(p.vertices):
                self.warn(PORTAL, f)
            self.put("BI", len(vertices) // 16, p.flags)
            self.out += p.ranges + p.plane + drop_w(vertices)

    def unsupported(self, f):
        """Frames that Mafia's loader has no data for, or none that fits."""
        if f.type == hd2.FRAME_SOUND:
            return True             # (Mafia's loader skips it without reading its name and place: the rest would be misread)
        if f.type != hd2.FRAME_VISUAL:
            return False
        return (f.visual in (hd2.VIS_EMITTER, hd2.VIS_SHADOW)
                or f.visual == hd2.VIS_PROJECTOR and not 0 < f.projector[2] <= len(self.model.materials))

    def frame(self, index, f):
        replaced = self.unsupported(f)
        if replaced:
            self.warn(REPLACED, f)
        self.put("B", hd2.FRAME_DUMMY if replaced else f.type)
        if f.type == hd2.FRAME_VISUAL and not replaced:
            self.put("BH", f.visual, f.visual_flags & ~(VISUAL_TEXTURE_LEVELS | VISUAL_NO_MIRROR | VISUAL_LOD_FROM_FRAME))
        self.put("H", f.parent)
        if f.type == hd2.FRAME_AREA:
            return
        x, y, z, w = f.rotation
        self.put("3f3f4f", *f.position, *f.scale, w, x, y, z)
        self.put("B", f.flags & (FRAME_ON | FRAME_LOCKED) | FRAME_ROTATION_VALID)
        self.out += pack_string(f.name) + pack_string(f.properties)
        if replaced:
            self.put("6f", *[0.0] * 6)
        elif f.levels is not None:
            self.mesh(index, f)
        elif f.visual == hd2.VIS_LENS:
            self.lens(f)
        elif f.visual == hd2.VIS_PROJECTOR:
            self.put("BBH", *f.projector)
        elif f.visual == hd2.VIS_MIRROR:
            self.out += pack_bound(f.bound) + f.matrix
            self.put("4f2i", *f.color[:3], f.range, len(f.vertices) // 16, len(f.faces) // 6)
            self.out += drop_w(f.vertices) + f.faces
        elif f.type == hd2.FRAME_LIGHT:
            self.light(f)
        elif f.type == hd2.FRAME_SECTOR:
            self.sector(f)
        elif f.type == hd2.FRAME_DUMMY:
            self.out += drop_w(f.box)
        elif f.type == hd2.FRAME_TARGET:
            if max(f.targets, default=0) > len(self.frames):
                raise ConversionError("a target with a frame that is not there")
            self.put("HB%dH" % len(f.targets), f.target_mode, len(f.targets), *f.targets)
        elif f.type == hd2.FRAME_JOINT:
            self.out += self.joint_matrix(index)
            self.put("i", f.index)
        elif f.type == hd2.FRAME_OCCLUDER:
            self.put("2i", len(f.vertices) // 16, len(f.faces) // 6)
            self.out += drop_w(f.vertices) + f.faces

    def write(self):
        model = self.model
        if len(model.materials) > MAX_MATERIALS:
            raise ConversionError("%d materials (Mafia: at most %d)" % (len(model.materials), MAX_MATERIALS))
        if len(self.frames) > MAX_FRAMES:
            raise ConversionError("%d frames (Mafia: at most %d)" % (len(self.frames), MAX_FRAMES))
        self.out += b"4DS\0"
        self.put("H", hd2.MAFIA_VERSION)
        self.out += model.stamp
        self.put("H", len(model.materials))
        for m in model.materials:
            self.material(m)
        self.put("H", len(self.frames))
        for i, f in enumerate(self.frames):
            self.frame(i, f)
        self.put("B", model.has_animation)
        return bytes(self.out)


def new_numbers(order):
    """Each old vertex's place in the new order."""
    numbers = array("H", bytes(2 * len(order)))
    for new, old in enumerate(order):
        numbers[old] = new
    return numbers


def textures_of(model):
    """The file names of all textures the materials use, numbered ones too. Returns (names, names of opacity maps)."""
    names, alphas = set(), set()
    for m in model.materials:
        count = env_count = 0
        if m.anim is not None:
            count, env_count = m.anim[0], m.anim[1]
        names.update(numbered(m.texture, count))
        names.update(numbered(m.env, env_count))
        alphas.update(numbered(m.alpha, count if m.flags & hd2.MAT_ANIM_ALPHA else 0))
    return names, alphas


def numbered(name, count):
    if not name:
        return []
    if count < 2 or len(name) < 6:
        return [name]
    return [name[:-6] + b"%02d" % i + name[-4:] for i in range(count)]


def convert_model(data):
    """Returns Mafia's file, the warnings (kind, frame name) and the model read."""
    model = hd2.read_model(data)
    writer = ModelWriter(model)
    return writer.write(), writer.warnings, model
