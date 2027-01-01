"""Reads Hidden & Dangerous 2's .4ds models (version 41).

The layout is described in OpenHD2's ls3df/docs/4ds_format.md. Parts that Mafia stores the same way stay raw bytes.
"""
from types import SimpleNamespace as Record

from .binary import ConversionError, Reader

VERSION = 41
MAFIA_VERSION = 29
MAX_LEVELS = 10
TEXTURE_LEVEL = 0xFFFF              # a vertex count that means: level 0's vertices with other texture coordinates

MAT_ENV_TEXTURE = 0x00080000
MAT_ANIM_ALPHA = 0x02000000
MAT_ANIMATED = 0x04000000
MAT_ALPHA = 0x40000000
MAT_NO_ALPHA_MAP = 0xA1000000       # own alpha, colour key or additive: no opacity map in the file

(FRAME_VISUAL, FRAME_LIGHT, FRAME_CAMERA, FRAME_SOUND, FRAME_SECTOR, FRAME_DUMMY, FRAME_TARGET, FRAME_USER, FRAME_MODEL,
 FRAME_JOINT, FRAME_VOLUME, FRAME_OCCLUDER, FRAME_SCENE, FRAME_AREA, FRAME_SHADOW) = range(1, 16)
(VIS_OBJECT, VIS_LIT_OBJECT, VIS_SKIN, VIS_SKIN_MORPH, VIS_BILLBOARD, VIS_MORPH, VIS_LENS, VIS_PROJECTOR, VIS_MIRROR,
 VIS_EMITTER, VIS_LANDSCAPE, VIS_SHADOW) = range(12)


def has_alpha_map(flags, texture):
    return bool(texture) and bool(flags & MAT_ALPHA) and not flags & MAT_NO_ALPHA_MAP


def read_material(r):
    m = Record(flags=r.take("I"), env=b"", env_factor=0.0, alpha=b"", anim=None)
    m.diffuse, m.ambient, m.specular, m.emissive = (r.take("4f") for _ in range(4))
    m.power, m.opacity = r.take("2f")
    if m.flags & MAT_ENV_TEXTURE:
        m.env_factor = r.take("f")
        m.env = r.string()
    m.texture = r.string()
    if has_alpha_map(m.flags, m.texture):
        m.alpha = r.string()
    if m.flags & MAT_ANIMATED:
        m.anim = r.raw(18)          # the two frame counts, then loop start and time per frame of each
    return m


def extra_size(formats):
    """Bytes of extra data per vertex."""
    size = 4 if formats & 1 else 0
    for bit, more in ((2, 8), (4, 16), (8, 24)):
        if formats & bit:
            return size + more
    return size


def read_level(r, first):
    level = Record(distance=r.take("f"), texture_only=False)
    extra = r.take("I")
    count = r.take("H")
    if count == TEXTURE_LEVEL:
        if first is None:
            raise ConversionError("a texture level without a first level")
        level.texture_only = True
        level.count = first.count
        uvs = r.raw(8 * first.count)
        level.vertices = b"".join(first.vertices[32 * i:32 * i + 24] + uvs[8 * i:8 * i + 8] for i in range(first.count))
    else:
        level.count = count
        level.vertices = r.raw(32 * count)
    level.has_extra = extra != 0
    r.raw(extra_size(extra) * level.count)
    level.groups = []
    for _ in range(r.take("B")):
        faces = r.raw(6 * r.take("H"))
        level.groups.append((faces, r.take("H")))
    return level


def read_mesh(r, frame, frames):
    frame.shares = r.take("H")
    if frame.shares:
        if frame.shares > len(frames) or frames[frame.shares - 1].levels is None:
            raise ConversionError("a mesh shared with a frame that has none")
        frame.levels = frames[frame.shares - 1].levels
        return
    frame.levels = []
    count = r.take("B")
    if count > MAX_LEVELS:
        raise ConversionError("%d detail levels (at most %d)" % (count, MAX_LEVELS))
    for _ in range(count):
        frame.levels.append(read_level(r, frame.levels[0] if frame.levels else None))


def read_skin(r, levels):
    count = r.take("B")
    if not count:
        return None
    skin = Record(box=r.raw(32), parents=r.raw(count), weights=[])
    skin.joints = [(r.raw(64), r.raw(32)) for _ in range(count)]        # the inverse of the bind pose, the box
    for level in levels:
        weights = r.raw(2 * r.take("I"))
        skin.weights.append(list(zip(weights[::2], weights[1::2])))     # each vertex's joint and its parent's weight x 256
        if level.texture_only:
            skin.weights[-1] = skin.weights[0]
    return skin


def read_morph(r):
    targets = r.take("B")
    if not targets:
        return None
    morph = Record(targets=targets, channels=r.take("B"), level_count=r.take("B"), parts=[])
    for _ in range(morph.channels * morph.level_count):
        count = r.take("H")
        part = Record(count=count, data=b"", indices=None)
        if count:
            part.data = r.raw(24 * targets * count)
            if r.take("B"):
                part.indices = r.take("%dH" % count) if count > 1 else (r.take("H"),)
        morph.parts.append(part)
    morph.bound = r.raw(48)
    return morph


def read_hull(r):
    """The vertex and the face count, before the vertices of sectors, occluders and mirrors."""
    vertices, faces = r.take("2i")
    if vertices < 0 or faces < 0:
        raise ConversionError("a negative vertex or face count")
    return vertices, faces


def read_visual(r, f, frames):
    if f.visual <= VIS_MORPH:
        read_mesh(r, f, frames)
        if f.visual in (VIS_SKIN, VIS_SKIN_MORPH) and f.levels:
            f.skin = read_skin(r, f.levels)
        if f.visual in (VIS_SKIN_MORPH, VIS_MORPH):
            f.morph = read_morph(r)
        if f.visual == VIS_BILLBOARD:
            f.axis, f.mode = r.take("IB")
    elif f.visual == VIS_LENS:
        f.glows = [r.take("ffH") for _ in range(r.take("B"))]           # position, size, material
    elif f.visual == VIS_PROJECTOR:
        f.projector = r.take("BBH")
    elif f.visual == VIS_MIRROR:
        f.bound = r.raw(48)
        f.matrix = r.raw(64)
        f.color = r.take("4f")
        f.range = r.take("f")
        vertices, faces = read_hull(r)
        f.vertices, f.faces = r.raw(16 * vertices), r.raw(6 * faces)
    elif f.visual == VIS_EMITTER:
        flags = r.take("I")
        if has_alpha_map(flags, r.string()):
            r.string()
    elif f.visual != VIS_SHADOW:
        raise ConversionError("unknown visual type %d" % f.visual)


def read_sector(r, f):
    f.sector_flags = r.take("I")
    r.take("i")                     # the sound environment
    vertices, faces = read_hull(r)
    f.box = r.raw(32)
    f.vertices, f.faces = r.raw(16 * vertices), r.raw(6 * faces)
    f.portals = []
    for _ in range(r.take("B")):
        count = r.take("B")
        p = Record(plane=r.raw(16), flags=r.take("I"), ranges=r.raw(8))
        r.take("I")
        p.vertices = r.raw(16 * count)
        f.portals.append(p)


def read_frame(r, frames):
    f = Record(type=r.take("B"), visual=None, levels=None, shares=0, skin=None, morph=None)
    if f.type == FRAME_VISUAL:
        f.visual, f.visual_flags = r.take("BH")
    f.parent = r.take("H")
    if f.parent > len(frames):
        raise ConversionError("frame %d has a parent after it" % (len(frames) + 1))
    f.name = f.properties = b""
    if f.type == FRAME_AREA:
        return f                    # the file has nothing else of it
    if not 0 < f.type < FRAME_AREA and f.type != FRAME_SHADOW:
        raise ConversionError("unknown frame type %d" % f.type)
    f.position, f.rotation, f.scale = r.take("3f"), r.take("4f"), r.take("3f")
    r.take("f")
    f.flags = r.take("B")
    f.name, f.properties = r.string(), r.string()
    if f.type == FRAME_VISUAL:
        read_visual(r, f, frames)
    elif f.type == FRAME_LIGHT:
        f.light = r.raw(96)
    elif f.type == FRAME_SECTOR:
        read_sector(r, f)
    elif f.type == FRAME_DUMMY:
        f.box = r.raw(32)
    elif f.type == FRAME_TARGET:
        f.target_mode = r.take("H")
        f.targets = [r.take("H") for _ in range(r.take("B"))]
    elif f.type == FRAME_JOINT:
        f.index = r.take("i")
    elif f.type == FRAME_OCCLUDER:
        vertices, faces = read_hull(r)
        f.vertices, f.faces = r.raw(16 * vertices), r.raw(6 * faces)
    return f


def read_model(data):
    r = Reader(data)
    model = Record(stamp=r.header(b"4DS", VERSION, MAFIA_VERSION))
    model.materials = [read_material(r) for _ in range(r.take("H"))]
    model.frames = []
    for _ in range(r.take("H")):
        model.frames.append(read_frame(r, model.frames))
    model.has_animation = r.take("B") != 0
    return model
