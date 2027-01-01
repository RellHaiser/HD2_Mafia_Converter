# HD2 Mafia Converter

Converts models, animations, shadows, collisions and mission effects of *Hidden & Dangerous 2* (and *Sabre Squadron*) to the formats of
*Mafia: The City of Lost Heaven* (2002). Both games use versions of the same engine, LS3D, so their files are close, but neither game loads the
other's.

| File | Hidden & Dangerous 2 | Mafia |
|---|---|---|
| `.4ds` models and scenes | version 41 | version 29 |
| `.5ds` animations | version 122 | version 20 |
| `.6ds` shadows | version 12 | version 2 |
| `tree.klz` a mission's collisions | version 0x10005 | version 5 |
| `effects.bin` a mission's constant effects (fires, smoke) | version 201 or 101 | version 100 |

Textures need no conversion (both games take BMP and TGA). The converter can collect the ones your models use.

> **Not tried in Mafia yet.** All files of Hidden & Dangerous 2 convert (but for one damaged `tree.klz`, `NORMANDY3_MP_ZONE`'s), and a
> reader that follows Mafia's loader accepts every one. But no
> converted file has been loaded in the game itself so far. Reports are welcome.

## Use

You need [Python](https://www.python.org/downloads/) 3.8 or newer, nothing else, and Hidden & Dangerous 2's files unpacked from its `.dta` archives.

**On Windows**, drop files or whole folders on `convert.bat`. The results go beside them: `Models` to `Models_mafia`, a single file to a folder
`mafia`.

**On the command line:**

```
python convert.py Models\bedford.4ds
python convert.py Models -o out\models
python convert.py Models\w_*.4ds -o out --maps Maps --maps Maps_U
python convert.py Missions -o out\missions
```

- Give as many files, folders and wildcards as you like. Folders are converted with all their subfolders.
- A single model brings its animation and shadow (the `.5ds` and `.6ds` of the same name) along.
- Your originals are never changed. Files already in the output are left alone unless you add `--overwrite`.
- A file that fails does not stop the others. The summary at the end lists what failed and why.

| Option | |
|---|---|
| `-o`, `--output FOLDER` | Where the results go |
| `-m`, `--maps FOLDER` | Also copy the textures the models use from this folder to `maps` in the output. Can be repeated |
| `--models FOLDER` | The game's models, which `tree.klz` needs. Default: the folder `Models` beside `Missions`. Can be repeated |
| `--materials FILE` | Changes the surface materials of `tree.klz`, see [Collisions](#collisions) |
| `--effects FILE` | Mafia's numbers for the effects of `effects.bin`, see [Effects](#effects) |
| `-f`, `--overwrite` | Replace files that are already there |
| `-n`, `--check` | Only try it, write nothing |
| `-j`, `--jobs N` | How many processes work at once |
| `-v`, `--verbose` | List everything, not only the first of each kind |
| `--report FILE` | Write the full list of results and warnings to a text file |

## What changes

- **Specular highlights are lost.** Mafia's materials have none, so shiny surfaces look duller.
- Some rare things are only close: lights' fall-off, lens flare sizes, billboards that ignore their frame's scale. The converter says when a model
  has one of them.
- Sound frames and particle emitters become dummies, because Mafia cannot load them from a model.

## Collisions

`tree.klz` holds no positions for its faces, only the names of the scene's meshes and the numbers of their vertices. So:

- **Convert it where it is**, in its mission's folder: the converter looks up the meshes in `scene.4ds`, in the models that `scene2.bin` places and
  in the game's `Models`. It needs them to sort the faces the way Mafia expects.
- **Your Mafia mission needs the same meshes under the same names**, as in `house_1.wall` for the mesh `wall` of the model placed as `house_1`.
  Mafia ignores faces whose mesh it cannot find. The models that Hidden & Dangerous 2 places with `scene2.bin` are not in `scene.4ds`: you have to
  place them in Mafia yourself.

Not everything has a match in Mafia:

| Hidden & Dangerous 2 | In Mafia |
|---|---|
| Faces with two sides | Two faces, back to back |
| Walls that stop only the player's squad | Stop only the player |
| Faces that people walk through | Stop only vehicles |
| Bushes that only block the view | Left out: they would stop people and cars. Nobody can hide behind them |
| Surfaces of shallow water | Left out: people would walk on the water. The ground below stays |
| Deep water | Mafia's deadly water |

**Materials** decide the sound of steps, bullet marks and the like, and each game has its own numbers. The converter uses the closest of those whose
meaning in Mafia is known: asphalt, paving, grass, sand, soil, gravel, wood, carpet, metal, sheet metal, deadly water and death. The whole list is
`MATERIALS` in `hd2_mafia/mapping.py`. To change some, write a text file for `--materials`, with Hidden & Dangerous 2's number first
(`Tables\hdmaterials.def`):

```
52 = 7      # rock: soil instead of paving
62 = 24     # glass as Mafia's own glass, which breaks (shapes only, not faces)
85 = -      # leave out everything of this material
```

## Effects

Places and directions carry over, but **an effect is only a number**, and the same number is another effect in Mafia. The converter does not know
Mafia's list (`tables\effects.tbl`) and keeps the numbers until you give it a file for `--effects`:

```
31 = 12     # the flame of an oil lamp: the number of a fitting effect in Mafia
34 = -      # bubbles: leave them out
```

These are the ones the missions use, by `Tables\effects.def`:

| | | | |
|---|---|---|---|
| 8 condensation trail | 46 fire | 73 steam from a radiator | 83 smoke from doors |
| 18 waterfall | 50 smoke (Burma 2) | 78 smoke of a destroyed vehicle | 93 vehicle explosion |
| 27 fire in a fireplace | 52 chimney smoke (Arctic 3) | 79 destroyed vehicle | 95 destroyed vehicle, big |
| 28 steam from a sewer | 55 steam of a standing locomotive | 81 steam from a pot | 109 locomotive smoke (Czech 1) |
| 31 flame of an oil lamp | 60 smoke (London) | 82 steam of a crashed locomotive | 111 water from a roof |
| 34, 35 bubbles | 68 tanker smoke | | 112 water on the ground |
| 40 fire | | | |

An effect that is fixed to a moving object stays in its place in Mafia. The converter lists them.

## What it cannot do

- **Characters and vehicles** convert as models, but Mafia's game code looks for joints and parts by its own names, and its animations are made for
  its own skeletons. Names and rig have to be adapted by hand.
- **Whole missions:** `scene.4ds`, `tree.klz` and `effects.bin` convert, but not the others, such as `scene2.bin` (placed models, lights and
  game objects), scripts and sounds.
- It does not convert from Mafia to Hidden & Dangerous 2.

## Development

```
python -m unittest                                            # the tests; they need no game files
python -m tests.check_game_files Models Missions              # compares every file of an unpacked game with its original
```

`hd2_mafia/hd2_model.py` reads a model and `mafia_model.py` writes it; `collision.py` converts `tree.klz`, with the meshes that `scene.py` finds.

The tests have a reader of Mafia's formats of their own
(`tests/mafia_reader.py`), so that a mistake in the converter cannot hide itself.

**Never commit the games' files**, converted ones neither: they belong to their owners. Please don't publish converted files you have no right to.

## Thanks

The formats are known from two decompilations: [OpenHD2](https://github.com/RellHaiser/OpenHD2_game) (`ls3df/docs`) and
[Mafia-RE](https://github.com/Marvisak/mafia-re). The converter has no code of either.

[MIT licence](LICENSE). Not affiliated with the games' developers or publishers.
