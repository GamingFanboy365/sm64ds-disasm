#!/usr/bin/env python3
"""Recover classes from the C++ run-time type information in the programs.

    python3 tools/rtti.py ROM [--class NAME] [--json FILE]

The compiler left, for every class with virtual functions,

    type information   vtable of the describing class (one of three kinds),
                       pointer to the mangled name, then nothing (no base),
                       a pointer to the base (single inheritance), or flags,
                       a count and (base, offset << 8 | flags) pairs
    virtual table      offset to the start of the object, pointer to the type
                       information, then the function pointers

so class names, the inheritance tree and the owner of every virtual function
can be read from the user's ROM. Slot names come from annotations/slots.txt:

    fBase_c 08 name-of-the-function-in-that-slot

A slot name holds for the class it is given for and everything derived from
it. A function is named after the highest class that has it in that slot.
"""

import argparse
import collections
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import analyze  # noqa: E402

NAME = re.compile(rb"(?<![0-9A-Za-z_])(?:\d{1,2}[A-Za-z_][A-Za-z0-9_]*|N\d[A-Za-z0-9_]+E)\0")


class Class:
    __slots__ = ("name", "module", "info", "bases", "vtables", "users")

    def __init__(self, name, module, info):
        self.name, self.module, self.info = name, module, info
        self.bases = []         # (type info address, offset in the object)
        self.vtables = []       # (address of the first slot, offset, [functions])
        self.users = []


def readable(mangled):
    """'8dActor_c' -> 'dActor_c', nested names joined with '__'; None if the
    lengths do not add up."""
    nested = mangled.startswith("N") and mangled.endswith("E")
    text, parts = mangled[1:-1] if nested else mangled, []
    while text:
        match = re.match(r"\d+", text)
        if not match:
            return None
        size = int(match.group())
        text = text[match.end():]
        if len(text) < size or not size:
            return None
        parts.append(text[:size])
        text = text[size:]
    return "__".join(parts) if parts and (nested or len(parts) == 1) else None


def find(release):
    """{(module name, type info address): Class}"""
    classes = {}
    names = []
    for m in release.modules:
        for match in NAME.finditer(m.data):
            name = readable(match.group()[:-1].decode())
            if name:
                names.append((m, m.base + match.start(), name))
    words = {m.name: struct.unpack("<%dI" % (len(m.data) // 4), m.data[:len(m.data) & ~3])
             for m in release.modules}
    index = {}
    for m in release.modules:
        table = index[m.name] = collections.defaultdict(list)
        for i, value in enumerate(words[m.name]):
            if value >= 0x2000000 and m.map[i * 2] in (analyze.UNKNOWN, analyze.LITERAL):
                table[value].append(m.base + 4 * i)
    describing = collections.Counter()
    found = []
    for m, addr, name in names:
        for at in index[m.name].get(addr, ()):
            if at - 4 in m:
                describing[m.word(at - 4)] += 1
                found.append((m, at - 4, name))
    kinds = {value for value, count in describing.items()
             if count >= 2 or release.owner(value) is not None}
    for m, info, name in found:
        if m.word(info) not in kinds or release.owner(m.word(info)) is None:
            continue
        cls = Class(name, m, info)
        classes[m.name, info] = cls
    for cls in classes.values():
        m, info = cls.module, cls.info
        third = m.word(info + 8) if info + 12 <= m.end else 0
        if resolve(release, classes, m, third):
            cls.bases.append((third, 0))
        elif third < 4 and info + 16 <= m.end and 1 <= m.word(info + 12) <= 8:
            bases = []
            for i in range(m.word(info + 12)):
                at = info + 16 + 8 * i
                if at + 8 > m.end or not resolve(release, classes, m, m.word(at)):
                    break
                offset = m.word(at + 4)
                bases.append((m.word(at), (offset >> 8) - (offset >> 31 << 24)))
            else:
                cls.bases = bases
    for (name, info), cls in classes.items():
        m = cls.module
        for at in index[name].get(info, ()):
            if at - 4 not in m:
                continue
            offset = m.word(at - 4)
            offset -= offset >> 31 << 32
            if not -0x10000 < offset <= 0:
                continue
            slots, pos = [], at + 4
            while pos + 4 <= m.end:
                if slots and pos in index[name]:
                    break                   # something else starts here
                value = m.word(pos)
                if value == 0 and slots and function(release, m, m.word(pos + 4) if
                                                     pos + 8 <= m.end else 0):
                    slots.append(None)      # pure virtual
                elif value == 0 and not slots:
                    slots.append(None)
                elif function(release, m, value):
                    slots.append(value)
                else:
                    break
                pos += 4
            while slots and slots[-1] is None:
                slots.pop()
            if slots:
                cls.vtables.append((at + 4, offset, slots))
    return classes


def resolve(release, classes, m, addr):
    owner = release.owner(addr, m)
    got = classes.get((owner.name, addr)) if owner is not None else None
    if got is None:
        # Some classes name a base that lives in an overlay which is never
        # loaded together with them. Nothing at run time follows the pointer.
        there = [c for (_, info), c in classes.items() if info == addr] \
            if addr & 3 == 0 and addr > 0x2000000 else []
        if len(there) == 1:
            got = there[0]
    return got


def function(release, m, value):
    owner = release.owner(value & ~1, m)
    return owner is not None and (value & ~1) in owner.starts


def slot_names(path=None):
    path = path or os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "annotations", "slots.txt")
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                parts = line.split("#")[0].split()
                if parts:
                    out[parts[0], int(parts[1], 16)] = parts[2]
    return out


def chain(release, classes, cls):
    """The class and its bases at offset 0, nearest first."""
    out = [cls]
    while True:
        for info, offset in out[-1].bases:
            if offset == 0:
                base = resolve(release, classes, out[-1].module, info)
                if base is not None and base not in out:
                    out.append(base)
                    break
        else:
            return out


def names(release, classes=None, given=None):
    """Names for the assembler: {(module name, address): name}."""
    classes = classes if classes is not None else find(release)
    given = given if given is not None else slot_names()
    out, count = {}, collections.Counter(c.name for c in classes.values())

    def title(cls):
        return cls.name if count[cls.name] == 1 else "%s_%s" % (cls.name, cls.module.name)

    # Base classes first, so that inherited functions keep the base's name.
    depth = {id(c): len(chain(release, classes, c)) for c in classes.values()}
    owned = {}
    for cls in sorted(classes.values(), key=lambda c: (depth[id(c)], c.module.name, c.info)):
        m = cls.module
        out[m.name, cls.info] = "typeinfo_" + title(cls)
        line = chain(release, classes, cls)
        for table, offset, slots in cls.vtables:
            suffix = "" if offset == 0 else "_at_%x" % -offset
            out[m.name, table - 8] = "vtable_%s%s" % (title(cls), suffix)
            for i, value in enumerate(slots):
                if value is None:
                    continue
                owner = release.owner(value & ~1, m)
                key = owner.name, value & ~1
                if key in owned:
                    owned[key].add((i, suffix))
                    continue
                owned[key] = {(i, suffix)}
                slot = None
                if not suffix:
                    for base in line:
                        slot = slot or given.get((base.name, i * 4))
                out[key] = "%s__%s%s" % (title(cls), slot or "v%02x" % (i * 4), suffix)
    # A function that sits in different slots (an empty one shared by the
    # linker or the programmer) says nothing about a single slot.
    for key, uses in owned.items():
        if len(uses) > 1:
            del out[key]
    return out


def main():
    import ndsrom
    import program
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("rom")
    parser.add_argument("--class", dest="cls", help="show one class with its slots")
    parser.add_argument("--json", help="write everything to a file")
    args = parser.parse_args()
    with open(args.rom, "rb") as f:
        release = program.analyze_arm9(ndsrom.Rom(f.read()))
    classes = find(release)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump([{
                "name": c.name, "module": c.module.name, "typeinfo": "%08x" % c.info,
                "bases": [resolve(release, classes, c.module, i).name for i, _ in c.bases],
                "vtables": [{"address": "%08x" % a, "offset": -o,
                             "functions": [v and "%08x" % v for v in s]}
                            for a, o, s in c.vtables]}
                for c in classes.values()], f, indent=1)
    if args.cls:
        named = names(release, classes)
        for c in classes.values():
            if c.name == args.cls:
                print("%s:%08x %s" % (c.module.name, c.info, " < ".join(
                    b.name for b in chain(release, classes, c))))
                for table, offset, slots in c.vtables:
                    print("  vtable %08x, object offset %#x" % (table, -offset))
                    for i, value in enumerate(slots):
                        owner = value and release.owner(value & ~1, c.module)
                        print("    %02x  %s" % (i * 4, "pure" if value is None else
                                                "%s:%08x %s" % (owner.name, value, named.get(
                                                    (owner.name, value & ~1), "(shared)"))))
        return
    children = collections.defaultdict(list)
    for c in classes.values():
        line = chain(release, classes, c)
        children[id(line[1]) if len(line) > 1 else None].append(c)

    def tree(key, level):
        for c in sorted(children[key], key=lambda c: c.name):
            print("%s%s  %s %s" % ("  " * level, c.name, c.module.name,
                                   "%d slots" % len(c.vtables[0][2]) if c.vtables else "-"))
            tree(id(c), level + 1)

    tree(None, 0)


if __name__ == "__main__":
    main()
