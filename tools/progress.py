#!/usr/bin/env python3
"""Measure how far the project is and write it into README.md.

    python3 tools/progress.py [--check]

Needs roms/us.nds; the rebuild row also looks at build/<release>/rebuilt.nds
for every other ROM in roms/, so run `tools/build.py --all` before. --check
changes nothing and fails if the README is out of date.

What is counted, always in the USA release:

    named     functions with a name of their own: from annotations/, or a
              class member whose slot has a name
    placed    functions known to belong to a class, but with a number for a
              name (dActor_c__v40)
    files     files of the cartridge that a tool turns into something usable
"""

import argparse
import hashlib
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
PICTURES = {"ncg", "ncl", "nsc", "icg", "icl", "isc"}


def bar(share, width=20):
    full = int(share * width)           # rounded down: full means done
    return "`" + "#" * full + "." * (width - full) + "`"


def percent(part, whole):
    """Rounded down, so that 100.0 % means all of it."""
    return "%.1f %%" % (part * 1000 // whole / 10 if whole else 0)


def functions(side):
    """[(module, name kind, size in bytes)]"""
    release = match.load(annotations.rom_path(annotations.BASE), side)
    names, _ = annotations.all_names(annotations.BASE, side, release)
    out = []
    for module, found in match.functions(release).items():
        for f in found:
            name = names.get((module, f.start))
            kind = "unnamed" if name is None else \
                "placed" if NUMBERED.search(name) else "named"
            out.append((module, kind, f.end - f.start))
    return out


def rebuilt():
    """(identical images, images looked at)"""
    same = total = 0
    for name in releases.RELEASES:
        rom = os.path.join(ROOT, "roms", name + ".nds")
        image = os.path.join(ROOT, "build", name, "rebuilt.nds")
        if os.path.exists(rom):
            total += 1
            if os.path.exists(image):
                with open(rom, "rb") as a, open(image, "rb") as b:
                    same += hashlib.sha1(a.read()).digest() == \
                        hashlib.sha1(b.read()).digest()
    return same, total


def files():
    """(files with a converter, all files)"""
    with open(annotations.rom_path(annotations.BASE), "rb") as f:
        names = ndsrom.Rom(f.read()).names()
    done = sum(1 for path in names.values()
               if path.rsplit(".", 1)[-1] in CONVERTED
               or graphics2d.split_name(path)[0] in PICTURES
               or path == "BUILDTIME"       # readable as it is
               or path.startswith("data/message/")
               and "_jpn" not in path)      # only its codes, see text.py
    return done, len(names)


def table():
    arm9, arm7 = functions("arm9"), functions("arm7")
    everything = arm9 + arm7
    size = sum(f[2] for f in everything)

    def row(title, part, whole):
        return "| %s | %s | %s | %d of %d |" % (
            title, bar(part / whole if whole else 0), percent(part, whole), part, whole)

    def count(group, *kinds):
        return sum(1 for f in group if f[1] in kinds), len(group)

    main = [f for f in arm9 if not f[0].startswith("ov")]
    overlays = [f for f in arm9 if f[0].startswith("ov")]
    named = sum(f[2] for f in everything if f[1] == "named")
    return "\n".join([
        "| | | | Count |", "|---|---|---:|---:|",
        row("**ROMs rebuilt identically**", *rebuilt()),
        row("**Files with an extractor**", *files()),
        row("**Functions named**", *count(everything, "named")),
        row("- main program", *count(main, "named")),
        row("- overlays", *count(overlays, "named")),
        row("- ARM7", *count(arm7, "named")),
        row("Named or placed in a class", *count(everything, "named", "placed")),
        row("Bytes of code in named functions", named, size)])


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
