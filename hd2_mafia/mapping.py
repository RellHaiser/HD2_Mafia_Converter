"""The numbers that mean different things in the two games: surface materials and effects.

A number of Hidden & Dangerous 2 becomes one of Mafia, or LEAVE_OUT. A text file can change the built-in ones, a line for
each number:

    52 = 2      # rock: paving
    85 = -      # left out
"""
from .binary import ConversionError

LEAVE_OUT = None

# The materials of Mafia (its tables\materials.def) whose meaning is known from the game's code
ASPHALT, PAVING, GRASS, SAND, SOIL, GRAVEL, WOOD, CARPET, METAL, SHEET_METAL = 1, 2, 5, 6, 7, 8, 13, 18, 19, 20
WATER_DEATH, DEATH = 31, 40
NO_MATERIAL = 0
# Glass and crash collisions: Mafia breaks the frame that the shape names. A face has none: the game would crash.
BREAKABLE = (24, 41)

# Hidden & Dangerous 2's (Tables\hdmaterials.def). What is not here becomes NO_MATERIAL.
MATERIALS = {
    11: SHEET_METAL, 12: SHEET_METAL,                                       # a car's bonnet; 2-6 mm
    13: METAL, 14: METAL, 15: METAL, 16: METAL, 17: METAL,                  # armour
    18: METAL, 19: METAL, 20: METAL,                                        # pipes, gratings, wire mesh
    21: WOOD, 22: WOOD, 23: WOOD, 24: WOOD, 25: WOOD, 26: WOOD, 27: WOOD, 28: WOOD, 29: WOOD, 30: WOOD,
    31: SAND,                                                               # the ground of shallow water
    32: WATER_DEATH,                                                        # deep water
    33: PAVING, 34: SAND, 35: SAND, 36: SAND, 37: PAVING,                   # ice and snow
    38: CARPET, 39: PAVING, 40: PAVING,                                     # carpet, stone stairs
    41: SAND, 42: SAND, 43: SOIL, 44: SOIL, 45: SAND, 46: SOIL, 47: SOIL,   # sand, soil, sandbags, forest floor
    48: ASPHALT, 49: GRAVEL, 50: GRASS, 51: PAVING, 52: PAVING,             # road, gravel, grass, rock
    53: PAVING, 54: PAVING, 55: PAVING,                                     # concrete
    56: PAVING, 57: PAVING, 58: PAVING, 59: PAVING, 60: PAVING,             # the walls of houses
    61: GRAVEL, 62: PAVING, 63: PAVING, 64: PAVING, 65: PAVING,             # rubble, glass (see BREAKABLE), paving
    67: CARPET, 68: SOIL, 69: SOIL,                                         # a tent's canvas, minefields
    70: WATER_DEATH, 72: DEATH, 73: DEATH,                                  # cold water, falling to death
    74: WOOD, 75: METAL, 78: METAL, 79: METAL,                              # ladders, metal stairs
    80: PAVING, 81: PAVING, 82: PAVING, 83: PAVING, 84: PAVING,             # roof tiles, tiled walls
    85: CARPET, 86: SOIL, 87: CARPET, 88: CARPET, 89: CARPET,               # paper, mud, mattresses, leather, books
    90: METAL, 91: GRASS, 92: GRASS, 93: SOIL, 94: SAND, 95: SOIL,          # barbed wire, grass, swamp, sea bed, dirt road
    96: WOOD, 97: GRAVEL}                                                   # fallen trees, gravel
MAX_MATERIAL = 255
MAX_EFFECT = 0x7FFFFFFF


def read_mapping(path, highest):
    """The numbers of a text file, as a dictionary."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = f.read().splitlines()
    found = {}
    for number, line in enumerate(lines, 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        old, equals, new = (part.strip() for part in line.partition("="))
        if not (equals and old.isdecimal() and (new == "-" or new.isdecimal())):
            raise ConversionError('%s, line %d: not "number = number" or "number = -"' % (path, number))
        value = LEAVE_OUT if new == "-" else int(new)
        if int(old) > highest or value is not LEAVE_OUT and value > highest:
            raise ConversionError("%s, line %d: a number above %d" % (path, number, highest))
        found[int(old)] = value
    return found
