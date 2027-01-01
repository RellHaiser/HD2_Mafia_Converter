"""The command line."""
import argparse
import os
import sys
import time
from collections import Counter, OrderedDict

from . import __version__, bulk, mapping
from .binary import ConversionError

SHOWN = 10                          # of a long list, unless --verbose

EPILOG = """examples:
  python convert.py Models\\bedford.4ds                       one model (and its animation and shadow)
  python convert.py Models -o Mafia\\models                   a whole folder with its subfolders
  python convert.py Models\\w_*.4ds -o out --maps Maps        all weapons, with the textures they use
  python convert.py Missions -o out\\missions                  all missions' scenes, collisions and effects
"""


def parser():
    p = argparse.ArgumentParser(
        prog="convert.py", epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Converts Hidden & Dangerous 2 models (.4ds), animations (.5ds), shadows (.6ds), collisions (tree.klz) "
                    "and mission effects (effects.bin) for Mafia (2002).")
    p.add_argument("inputs", nargs="+", metavar="INPUT", help="files, folders (with all their subfolders) or wildcards")
    p.add_argument("-o", "--output", metavar="FOLDER",
                   help='where the converted files go (default: beside each input, in "<folder>_mafia" or "mafia")')
    p.add_argument("-m", "--maps", metavar="FOLDER", action="append", default=[],
                   help='also copy the textures the models use from this folder to "maps" in the output; can be repeated, '
                        "the first folder that has a texture wins")
    p.add_argument("--models", metavar="FOLDER", action="append", default=[],
                   help='the game\'s models, which tree.klz needs (default: the folder "Models" beside "Missions"); can be repeated')
    p.add_argument("--materials", metavar="FILE", help="a text file that changes tree.klz's surface materials (see the README)")
    p.add_argument("--effects", metavar="FILE", help="a text file with Mafia's numbers for the effects of effects.bin (see the README)")
    p.add_argument("-f", "--overwrite", action="store_true", help="replace files that are already there")
    p.add_argument("-n", "--check", action="store_true", help="only try the conversion, write nothing")
    p.add_argument("-j", "--jobs", type=int, metavar="N", help="how many processes work at once (default: up to 8)")
    p.add_argument("-v", "--verbose", action="store_true", help="list everything, not only the first of each kind")
    p.add_argument("--report", metavar="FILE", help="write the full list of results and warnings to a text file")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return p


def plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def section(title, lines, limit):
    """A title and its lines, at most `limit` of them."""
    if not lines:
        return []
    shown = lines if limit is None else lines[:limit]
    text = ["", title] + ["  " + line for line in shown]
    if len(shown) < len(lines):
        text.append("  ... and %d more (--verbose or --report lists them)" % (len(lines) - len(shown)))
    return text


def summary(results, missing, clashes, texture_report, check_only, limit):
    counts = Counter(r.status for r in results)
    kinds = Counter(bulk.kind_of(r.source) for r in results if r.status == "converted")
    names = {".4ds": "model", ".5ds": "animation", ".6ds": "shadow", ".klz": "collision file", bulk.EFFECTS: "effects file"}
    done = ", ".join(plural(kinds[k], names[k]) for k in names if kinds[k]) or "nothing"
    text = [("Can be converted: " if check_only else "Converted: ") + done]
    if counts["exists"]:
        text.append("Left alone, already there: %s (--overwrite replaces them)" % plural(counts["exists"], "file"))
    if counts["mafia"]:
        text.append("Skipped, already in Mafia's format: %s" % plural(counts["mafia"], "file"))
    if texture_report:
        text.append("Textures: %d %s, %d already there" % (
            len(texture_report.copied), "to copy" if check_only else "copied", len(texture_report.existing)))

    warnings = OrderedDict()
    for r in results:
        for kind, count in Counter(kind for kind, _ in r.warnings).items():
            warnings.setdefault(kind, []).append((r.source, count))
    if warnings:
        text += ["", "Differences to know about:"]
        for kind, files in sorted(warnings.items(), key=lambda w: -len(w[1])):
            text.append("  %s: %s, e.g. %s" % (kind, plural(len(files), "file"), files[0][0]))
            if limit is None:
                text += ["    %s (%d)" % f for f in files]
    if texture_report:
        text += section("Textures not found (%d):" % len(texture_report.missing), texture_report.missing, limit)
        text += section("Textures that Mafia will not load (%d):" % len(texture_report.problems),
                        ["%s: %s" % p for p in texture_report.problems], limit)
    failed = ["%s: %s" % (r.source, r.message) for r in results if r.status == "failed"]
    failed += ["%s: no such file or folder" % m for m in missing]
    failed += ["%s: has the same output file as %s" % c for c in clashes]
    text += section("FAILED (%d):" % len(failed), failed, limit)
    return text, bool(failed)


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")        # (names a console cannot show)
    if args.jobs is not None and args.jobs < 1:
        p.error("--jobs must be at least 1")
    for folder in args.maps + args.models:
        if not os.path.isdir(folder):
            p.error("no such folder: " + folder)
    try:
        settings = bulk.Settings(tuple(args.models), args.materials and mapping.read_mapping(args.materials, mapping.MAX_MATERIAL),
                                 args.effects and mapping.read_mapping(args.effects, mapping.MAX_EFFECT))
    except (ConversionError, OSError) as e:
        p.error(str(e))
    if args.output and os.path.exists(args.output) and not os.path.isdir(args.output):
        p.error("the output is not a folder: " + args.output)

    paths, missing = bulk.expand(args.inputs)
    jobs, outputs, clashes = bulk.collect(paths, args.output)
    if args.maps and len(outputs) > 1:
        p.error("--maps needs one --output folder when the inputs are in several places")
    start = time.time()
    interactive = sys.stderr.isatty()

    def progress(done, total):
        if interactive:
            print("\r%d / %d files" % (done, total), end="", file=sys.stderr, flush=True)

    results = bulk.convert_all(jobs, args.jobs, args.overwrite, args.check, progress, settings)
    if interactive and jobs:
        print(file=sys.stderr)
    texture_report = None
    if args.maps and outputs:
        texture_report = bulk.copy_textures(results, args.maps, args.output or outputs[0], args.overwrite, args.check)

    text, failed = summary(results, missing, clashes, texture_report, args.check, None if args.verbose else SHOWN)
    print("\n".join(text))
    if not jobs and not failed:
        print("No .4ds, .5ds, .6ds, .klz or effects.bin files found.")
        failed = True
    elif not args.check and outputs:
        print("\nOutput: %s (%.1f s)" % (", ".join(outputs), time.time() - start))
    if args.report:
        full, _ = summary(results, missing, clashes, texture_report, args.check, None)
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(full) + "\n")
        print("Report: " + args.report)
    return 1 if failed else 0
