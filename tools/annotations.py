#!/usr/bin/env python3
"""Names and comments kept in the repository.

annotations/arm9/*.txt and annotations/arm7/*.txt describe the USA release:

    # a remark about the file, not written anywhere
    main:02058504 MemFill32
        r0 = value, r1 = destination, r2 = size in bytes
      +0c compares against the end address

A name line has a module, an address and optionally a name ("-" keeps the
automatic one). Indented lines are comment lines for it; lines that start
with "+offset" (hex) are comments on one instruction and must not be blank.

symbols/<release>.txt holds the addresses of the same names in the other
releases. It is written by

    python3 tools/annotations.py port [release ...]

which needs the USA ROM and the ROM of each release in roms/.

    python3 tools/annotations.py check

looks for duplicate names and addresses, and, with the USA ROM at hand, for
names on addresses that are not a function or data.
"""

import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

BASE = "us"
LINE = re.compile(r"^(\w+):([0-9a-f]{8})(?:\s+(\S+))?\s*$")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class AnnotationError(ValueError):
    pass


class Entry:
    __slots__ = ("module", "addr", "name", "notes", "inline", "where")

    def __init__(self, module, addr, name, where):
        self.module, self.addr, self.name, self.where = module, addr, name, where
        self.notes, self.inline = [], []


def read(side, root=ROOT):
    """All annotations of one processor, checked for duplicates."""
    entries, names, addresses = [], {}, {}
    for path in sorted(glob.glob(os.path.join(root, "annotations", side, "*.txt"))):
        short = os.path.relpath(path, root)
        with open(path, encoding="utf-8") as f:
            entry = None
            for number, line in enumerate(f, 1):
                where = "%s:%d" % (short, number)
                line = line.rstrip()
                if not line or line.startswith("#"):
                    continue
                if line[0] in " \t":
                    if entry is None:
                        raise AnnotationError(where + ": comment without a name line")
                    text = line.strip()
                    match = re.match(r"\+([0-9a-f]+)\s+(.+)", text)
                    if match:
                        entry.inline.append((int(match.group(1), 16), match.group(2)))
                    else:
                        entry.notes.append(text)
                    continue
                match = LINE.match(line)
                if not match:
                    raise AnnotationError(where + ": cannot read this line")
                name = match.group(3)
                if name == "-":
                    name = None
                if name and not NAME.match(name):
                    raise AnnotationError("%s: bad name %r" % (where, name))
                entry = Entry(match.group(1), int(match.group(2), 16), name, where)
                key = entry.module, entry.addr
                if key in addresses:
                    raise AnnotationError("%s: address already described at %s"
                                          % (where, addresses[key]))
                if name and name in names:
                    raise AnnotationError("%s: name already used at %s"
                                          % (where, names[name]))
                addresses[key] = names[name] = where
                entries.append(entry)
    return entries


def symbol_file(release, root=ROOT):
    return os.path.join(root, "symbols", release + ".txt")


def read_symbols(release, side, root=ROOT):
    """{(module, address in the USA release): (module, address, same code)}"""
    out, path = {}, symbol_file(release, root)
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            parts = line.split()
            if not parts or parts[0].startswith("#") or parts[0] != side:
                continue
            module, addr = parts[1].split(":")
            other, there = parts[2].split(":")
            out[module, int(addr, 16)] = other, int(there, 16), parts[3] == "="
    return out


def load(release, side, root=ROOT):
    """(names, comments) for the disassembler."""
    names, comments = {}, {}
    if release is None:
        return names, comments
    moved = None if release == BASE else read_symbols(release, side, root)
    for entry in read(side, root):
        key, same = (entry.module, entry.addr), True
        if moved is not None:
            got = moved.get(key)
            if got is None:
                continue
            key, same = got[:2], got[2]
        if entry.name:
            names[key] = entry.name
        notes = list(entry.notes)
        if notes and not same:
            notes.append("(written for the USA release; this function differs from it)")
        if notes:
            comments[key] = notes
        if same:
            for offset, text in entry.inline:
                comments[key[0], key[1] + offset, "inline"] = text
    return names, comments


def all_names(release_name, side, release):
    """Class names found in the program itself, overruled by annotations.
    What is left of the static constructors (each fills in the static objects
    of one source file) is numbered in the order they run."""
    names, comments = load(release_name, side)
    if side == "arm9":
        import rtti
        taken = set(names.values())
        for key, name in rtti.names(release).items():
            if key not in names and name not in taken:
                names[key] = name
        rtti.name_stubs(release, names)
        for module in release.modules:
            for i, addr in enumerate(module.constructors):
                names.setdefault((module.name, addr),
                                 "StaticInit_%s_%d" % (module.name, i))
    return names, comments


def port_one(release):
    import match
    lines, lost = [], []
    for side in ("arm9", "arm7"):
        entries = read(side)
        if not entries:
            continue
        matcher = match.Matcher(match.load(rom_path(BASE), side),
                                match.load(rom_path(release), side))
        for entry in sorted(entries, key=lambda e: (e.module, e.addr)):
            got = matcher.locate(entry.module, entry.addr)
            if got is None:
                lost.append(entry.name or "%s:%08x" % (entry.module, entry.addr))
                continue
            full = matcher.functions.get((entry.module, entry.addr))
            lines.append("%s %s:%08x %s:%08x %s" % (
                side, entry.module, entry.addr, got[0], got[1],
                "~" if full and not full[2] else "="))
    os.makedirs(os.path.join(ROOT, "symbols"), exist_ok=True)
    with open(symbol_file(release), "w", encoding="utf-8") as f:
        f.write("# Written by tools/annotations.py port. Address in the USA release,\n"
                "# address in this one, = same code / ~ changed code.\n")
        f.write("\n".join(lines) + "\n")
    return release, len(lines), lost


def rom_path(release):
    return os.path.join(ROOT, "roms", release + ".nds")


def port(names):
    import multiprocessing
    import releases
    if not os.path.exists(rom_path(BASE)):
        sys.exit("roms/%s.nds is needed for this" % BASE)
    names = names or [n for n in releases.RELEASES
                      if n != BASE and os.path.exists(rom_path(n))]
    with multiprocessing.Pool() as pool:
        for release, count, lost in pool.imap_unordered(port_one, names, 1):
            print("%-5s %d carried over, %d not found%s" % (
                release, count, len(lost), ": " + ", ".join(sorted(lost)[:8]) if lost else ""))


def check():
    problems = 0
    for side in ("arm9", "arm7"):
        entries = read(side)
        print("%s: %d entries, %d names" % (side, len(entries),
                                            sum(1 for e in entries if e.name)))
        if not os.path.exists(rom_path(BASE)):
            continue
        import match
        release = match.load(rom_path(BASE), side)
        modules = {m.name: m for m in release.modules}
        for e in entries:
            m, text = modules.get(e.module), None
            if m is None:
                text = "no such module"
            elif e.addr in m and m.kind(e.addr) in (1, 2) and e.addr not in m.starts:
                text = "inside a function"
            elif not m.base <= e.addr < m.bss_end:
                text = "outside the module"
            if text:
                problems += 1
                print("%s: %s:%08x is %s" % (e.where, e.module, e.addr, text))
    return problems


def main():
    parser = argparse.ArgumentParser(description="Work on names and comments.")
    parser.add_argument("action", choices=("port", "check"))
    parser.add_argument("releases", nargs="*")
    args = parser.parse_args()
    if args.action == "port":
        port(args.releases)
    else:
        sys.exit(1 if check() else 0)


if __name__ == "__main__":
    main()
