# HD2 Mafia Converter

Converts models, animations and shadows of *Hidden & Dangerous 2* (and *Sabre Squadron*) to the formats of *Mafia: The City of Lost Heaven*
(2002). Both games use versions of the same engine, LS3D, so their files are close, but neither game loads the other's.

| File | Hidden & Dangerous 2 | Mafia |
|---|---|---|
| `.4ds` models and scenes | version 41 | version 29 |
| `.5ds` animations | version 122 | version 20 |
| `.6ds` shadows | version 12 | version 2 |

Textures need no conversion (both games take BMP and TGA). The converter can collect the ones your models use.

> **Not tried in Mafia yet.** All 8,515 files of Hidden & Dangerous 2 convert, and a reader that follows Mafia's loader accepts every one. But no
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
```

- Give as many files, folders and wildcards as you like. Folders are converted with all their subfolders.
- A single model brings its animation and shadow (the `.5ds` and `.6ds` of the same name) along.
- Your originals are never changed. Files already in the output are left alone unless you add `--overwrite`.
- A file that fails does not stop the others. The summary at the end lists what failed and why.

| Option | |
|---|---|
| `-o`, `--output FOLDER` | Where the results go |
| `-m`, `--maps FOLDER` | Also copy the textures the models use from this folder to `maps` in the output. Can be repeated |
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

## What it cannot do

- **Characters and vehicles** convert as models, but Mafia's game code looks for joints and parts by its own names, and its animations are made for
  its own skeletons. Names and rig have to be adapted by hand.
- **Missions:** `scene.4ds` converts, but Mafia needs more files for a mission, such as `tree.klz` for collisions.
- It does not convert from Mafia to Hidden & Dangerous 2.

## Development

```
python -m unittest                                            # the tests; they need no game files
python -m tests.check_game_files Models Missions              # compares every file of an unpacked game with its original
```

`hd2_mafia/hd2_model.py` reads a model and `mafia_model.py` writes it. The tests have a reader of Mafia's formats of their own
(`tests/mafia_reader.py`), so that a mistake in the converter cannot hide itself.

**Never commit the games' files**, converted ones neither: they belong to their owners. Please don't publish converted files you have no right to.

## Thanks

The formats are known from two decompilations: [OpenHD2](https://github.com/RellHaiser/OpenHD2_game) (`ls3df/docs`) and
[Mafia-RE](https://github.com/Marvisak/mafia-re). The converter has no code of either.

[MIT licence](LICENSE). Not affiliated with the games' developers or publishers.
