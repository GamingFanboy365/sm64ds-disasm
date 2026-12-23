#!/usr/bin/env python3
"""Measure how far the project is and write it into README.md.

    python3 tools/progress.py [--check]

Needs all ROMs in roms/ (one that is missing is left out of the table) and
build/<release>/rebuilt.nds of each, so run `tools/build.py --all` before.
--check changes nothing and fails if the README is out of date.

What is counted, for every release:

    rebuilt   whether the image built from the generated source is identical
    files     files of the cartridge that a tool turns into something usable
    named     functions with a name of their own: from annotations/, or a
              class member whose slot has a name. Names are written for the
              USA release; symbols/ says where the same function is elsewhere
"""

import argparse
import hashlib
import multiprocessing
import os
import re
import sys

import annotations
import graphics2d
import match
import ndsrom
import releases

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BEGIN, END = "<!-- progress:begin -->", "<!-- progress:end -->"
NUMBERED = re.compile(r"__v[0-9a-f]{2,3}(_at_[0-9a-f]+)?$")
CONVERTED = {"bmd", "bca", "btp", "kcl", "sdat", "narc"}
# Message files whose characters text.py can only write as codes.
ONLY_CODES = re.compile(r"_(jpn|hn|zh)\.bin$")
PICTURES = {"ncg", "ncl", "nsc", "icg", "icl", "isc"}


def bar(share, width=20):
    full = int(share * width)           # rounded down: full means done
    return "`" + "#" * full + "." * (width - full) + "`"


def percent(part, whole):
    """Rounded down, so that 100.0 % means all of it."""
    return "%.1f %%" % (part * 1000 // whole / 10 if whole else 0)


def functions(release_name, side):
    """[(module, has a name)]"""
    release = match.load(annotations.rom_path(release_name), side)
    names, _ = annotations.all_names(release_name, side, release)
    out = []
    for module, found in match.functions(release).items():
        for f in found:
            name = names.get((module, f.start))
            out.append((module, name is not None and
                        not NUMBERED.search(name)))
    return out


def digest(path):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).digest()


def rebuilt(release_name):
    return digest(annotations.rom_path(release_name)) == digest(
        os.path.join(ROOT, "build", release_name, "rebuilt.nds"))


def files(release_name):
    """(files with a converter, all files)"""
    with open(annotations.rom_path(release_name), "rb") as f:
        names = ndsrom.Rom(f.read()).names()
    done = sum(1 for path in names.values()
               if path.rsplit(".", 1)[-1] in CONVERTED
               or graphics2d.split_name(path)[0] in PICTURES
               or path.endswith("_spa.bin")
               or path == "BUILDTIME"       # readable as it is
               or path.startswith("data/message/")
               and not ONLY_CODES.search(path))
    return done, len(names)


def measure(release_name):
    """One row of the table."""
    arm9 = functions(release_name, "arm9")
    arm7 = functions(release_name, "arm7")

    def share(group):
        return sum(1 for f in group if f[1]), len(group)

    named, total = share(arm9 + arm7)
    return "| " + " | ".join([
        releases.RELEASES[release_name][3],
        "yes" if rebuilt(release_name) else "no",
        percent(*files(release_name)),
        "%s %s" % (bar(named / total), percent(named, total)),
        "%d of %d" % (named, total),
        percent(*share([f for f in arm9 if not f[0].startswith("ov")])),
        percent(*share([f for f in arm9 if f[0].startswith("ov")])),
        percent(*share(arm7))]) + " |"


def table():
    present = [name for name in releases.RELEASES
               if os.path.exists(annotations.rom_path(name))]
    with multiprocessing.Pool(min(3, os.cpu_count() or 1)) as pool:
        rows = pool.map(measure, present, 1)
    return "\n".join([
        "| Version | Rebuilds identically | Files with an extractor "
        "| Functions named | Count | Main program | Overlays | ARM7 |",
        "|---|---|---:|---|---:|---:|---:|---:|"] + rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not os.path.exists(annotations.rom_path(annotations.BASE)):
        sys.exit("roms/%s.nds is needed for this" % annotations.BASE)
    path = os.path.join(ROOT, "README.md")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        sys.exit("README.md has no place for the numbers")
    new = table()
    before, rest = text.split(BEGIN)
    after = rest.split(END)[1]
    updated = "%s%s\n%s\n%s%s" % (before, BEGIN, new, END, after)
    print(new)
    if args.check:
        sys.exit(0 if updated == text else "README.md is out of date")
    with open(path, "w", encoding="utf-8") as f:
        f.write(updated)


if __name__ == "__main__":
    main()
