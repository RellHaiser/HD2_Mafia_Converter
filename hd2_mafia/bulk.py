"""Converts many files at once: collects them from files, folders and wildcards, and spreads the work over the processors."""
import functools
import glob
import os
import shutil
from collections import namedtuple
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

from . import scene, textures
from .animation import convert_animation
from .binary import AlreadyMafia, ConversionError
from .collision import convert_collision
from .effects import convert_effects
from .mafia_model import convert_model, textures_of
from .shadow import convert_shadow

EXTENSIONS = (".4ds", ".5ds", ".6ds", ".klz")
EFFECTS = "effects.bin"            # (the other .bin files have other formats)
MAPS_FOLDER = "maps"
FEW_FILES = 32                      # not worth starting other processes for

Job = namedtuple("Job", "source target")
# models: the folders with the models that missions place; materials, effects: changes to the numbers (see mapping.py)
Settings = namedtuple("Settings", "models materials effects", defaults=((), None, None))
# status: "converted", "exists", "mafia" (already in Mafia's format) or "failed"
Result = namedtuple("Result", "source target status message warnings textures alphas")

MISSING_ANIMATION = "the model names an animation (.5ds) that is not beside it"


def kind_of(path):
    """What a file is: its extension, EFFECTS, or None for a file that cannot be converted."""
    name = os.path.basename(path).lower()
    extension = os.path.splitext(name)[1]
    return EFFECTS if name == EFFECTS else extension if extension in EXTENSIONS else None


def same_path(path):
    return os.path.normcase(os.path.abspath(path))


def is_below(path, folder):
    path, folder = same_path(path), same_path(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def companions(path):
    """The animation and shadow with the model's name."""
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    folder = os.path.dirname(path) or "."
    return [os.path.join(os.path.dirname(path), name) for name in sorted(os.listdir(folder))
            if os.path.splitext(name.lower()) in ((stem, ".5ds"), (stem, ".6ds"))]


def expand(inputs):
    """Wildcards to the files they match (Windows' shells pass them on as they are). Returns (paths, those not found)."""
    paths, missing = [], []
    for item in inputs:
        if os.path.exists(item):
            paths.append(item)
            continue
        found = sorted(glob.glob(item, recursive=True))
        if any(c in item for c in "*?["):
            found = [p for p in found if os.path.isdir(p) or kind_of(p)]
        if found:
            paths += found
        else:
            missing.append(item)
    return paths, missing


def default_output(path):
    """Beside the input: "Models_mafia" for a folder, a folder "mafia" for a file."""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        return path.rstrip("\\/") + "_mafia"
    return os.path.join(os.path.dirname(path), "mafia")


def collect(paths, output=None):
    """The jobs for all paths. A folder's subfolders are kept; with several folders and one output each gets its own there.

    Returns (jobs, output folders, clashes); a clash is a source whose output another source has already.
    """
    folders = [p for p in paths if os.path.isdir(p)]
    wanted, outputs = [], []
    for path in paths:
        target = output or default_output(path)
        outputs.append(target)
        if os.path.isdir(path):
            if output and len(folders) > 1:
                target = os.path.join(target, os.path.basename(os.path.abspath(path)))
            wanted.append((path, target))
        else:
            wanted.append((path, os.path.join(target, os.path.basename(path))))
            if path.lower().endswith(".4ds"):
                wanted += [(p, os.path.join(target, os.path.basename(p))) for p in companions(path)]
    jobs, sources, targets, clashes = [], set(), {}, []

    def add(source, target):
        if same_path(source) in sources:
            return
        sources.add(same_path(source))
        if targets.setdefault(same_path(target), source) is not source:
            clashes.append((source, targets[same_path(target)]))
        else:
            jobs.append(Job(source, target))

    for path, target in wanted:
        if not os.path.isdir(path):
            add(path, target)
            continue
        for root, dirs, files in os.walk(path):
            # (An output folder inside the input is not input)
            dirs[:] = sorted(d for d in dirs if not any(same_path(os.path.join(root, d)) == same_path(o) for o in outputs))
            for name in sorted(files):
                if kind_of(name):
                    add(os.path.join(root, name), os.path.join(target, os.path.relpath(root, path), name))
    return [Job(s, os.path.normpath(t)) for s, t in jobs], sorted({os.path.abspath(o) for o in outputs}), clashes


def write_file(path, data):
    """Writes all of the file or nothing."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    part = path + ".part"
    try:
        with open(part, "wb") as f:
            f.write(data)
        os.replace(part, path)
    except OSError:
        if os.path.exists(part):
            os.remove(part)
        raise


@functools.lru_cache(maxsize=4)
def models_in(folders):
    return scene.Models(folders)


def game_models(mission):
    """The game's folder "Models" for a mission's folder (Missions\\<name>), as a tuple."""
    game = os.path.dirname(os.path.dirname(os.path.abspath(mission)))
    found = scene.entries(game).get("models")
    return (found,) if found else ()


def convert_mission_collision(path, data, settings):
    mission = os.path.dirname(path) or "."
    folders = tuple(settings.models) or game_models(mission)
    place, warnings = None, []
    try:
        place = scene.mission_scene(mission, models_in(folders))
    except (ConversionError, OSError) as e:
        warnings.append(("the mission's scene cannot be read", str(e)))
    data, more = convert_collision(data, place, settings.materials)
    return data, warnings + more


def convert_file(job, overwrite=False, check_only=False, settings=Settings()):
    def result(status, message="", warnings=(), names=(), alphas=()):
        return Result(job.source, job.target, status, message, list(warnings), set(names), set(alphas))

    try:
        if same_path(job.source) == same_path(job.target):
            return result("failed", "the output would replace the original")
        exists = os.path.exists(job.target) and not overwrite and not check_only
        kind = kind_of(job.source)
        if exists and kind != ".4ds":
            return result("exists")
        with open(job.source, "rb") as f:
            data = f.read()
        warnings, names, alphas = [], (), ()
        if kind == ".4ds":
            data, warnings, model = convert_model(data)
            names, alphas = textures_of(model)
            if model.has_animation and not any(p.lower().endswith(".5ds") for p in companions(job.source)):
                warnings.append((MISSING_ANIMATION, ""))
        elif kind == ".5ds":
            data = convert_animation(data)
        elif kind == ".6ds":
            data = convert_shadow(data)
        elif kind == ".klz":
            data, warnings = convert_mission_collision(job.source, data, settings)
        elif kind == EFFECTS:
            data, warnings = convert_effects(data, settings.effects)
        else:
            return result("failed", "not a .4ds, .5ds, .6ds, .klz or effects.bin file")
        if exists:                  # (read all the same, for its textures)
            return result("exists", names=names, alphas=alphas)
        if not check_only:
            write_file(job.target, data)
        return result("converted", "", warnings, names, alphas)
    except AlreadyMafia as e:
        return result("mafia", str(e))
    except (ConversionError, OSError) as e:
        return result("failed", str(e))
    except Exception as e:          # one bad file must not stop the others
        return result("failed", "%s: %s" % (type(e).__name__, e))


def convert_chunk(jobs, overwrite, check_only, settings):
    return [convert_file(job, overwrite, check_only, settings) for job in jobs]


def split(jobs, size):
    """The jobs in chunks of at most `size`; collisions take long, so each is a chunk of its own."""
    chunks, room = [], False
    for job in jobs:
        alone = kind_of(job.source) == ".klz"
        if alone or not room or len(chunks[-1]) == size:
            chunks.append([])
        chunks[-1].append(job)
        room = not alone
    return chunks


def convert_all(jobs, workers=None, overwrite=False, check_only=False, progress=None, settings=Settings()):
    """Converts all jobs; the results are in the jobs' order. progress(done, total) is called now and then."""
    workers = workers or min(os.cpu_count() or 1, 8)
    results = []
    if workers == 1 or len(jobs) <= FEW_FILES and sum(kind_of(j.source) == ".klz" for j in jobs) < 4:
        for job in jobs:
            results.append(convert_file(job, overwrite, check_only, settings))
            if progress:
                progress(len(results), len(jobs))
        return results
    chunks = split(jobs, max(1, min(50, len(jobs) // (workers * 4))))
    with ProcessPoolExecutor(min(workers, len(chunks))) as pool:
        work = functools.partial(convert_chunk, overwrite=overwrite, check_only=check_only, settings=settings)
        for done in pool.map(work, chunks):
            results += done
            if progress:
                progress(len(results), len(jobs))
    return results


TextureReport = namedtuple("TextureReport", "copied existing missing problems")


def copy_textures(results, folders, output, overwrite=False, check_only=False):
    """Copies the textures that the models use from the maps folders into the output's folder "maps"."""
    names = {n.decode("cp1250", "replace") for r in results for n in r.textures | r.alphas}
    alphas = {n.decode("cp1250", "replace").lower() for r in results for n in r.alphas}
    names = {n.lower(): n for n in sorted(names)}
    found = textures.index_folders(folders)
    target_folder = os.path.join(output, MAPS_FOLDER)
    if not check_only:
        os.makedirs(target_folder, exist_ok=True)

    def copy(name):
        source = found.get(name)
        if source is None:
            return "missing", names[name]
        target = os.path.join(target_folder, os.path.basename(source))
        trouble = textures.problem(source, name in alphas)
        if same_path(source) == same_path(target) or os.path.exists(target) and not overwrite:
            state = "existing"
        else:
            state = "copied"
            if not check_only:
                shutil.copyfile(source, target)
        return state, (names[name], trouble)

    report = TextureReport([], [], [], [])
    with ThreadPoolExecutor(8) as pool:
        for state, item in pool.map(copy, sorted(names)):
            if state == "missing":
                report.missing.append(item)
                continue
            getattr(report, state).append(item[0])
            if item[1]:
                report.problems.append(item)
    return report
