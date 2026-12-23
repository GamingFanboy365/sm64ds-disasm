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
import bisect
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
    profiles = {addr for _, _, addr in profile_table(release)[0]}

    def read_table(m, at, least):
        """Functions of the virtual table at this address. It ends where
        something else starts, but has at least the slots of the base."""
        slots, pos = [], at
        while pos + 4 <= m.end:
            if len(slots) >= max(least, 1) and (
                    pos in index[m.name] or pos in profiles
                    and is_profile(release, m, pos)):
                break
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
        return slots

    lines = {id(c): chain(release, classes, c) for c in classes.values()}
    for (name, info), cls in sorted(classes.items(),
                                    key=lambda item: len(lines[id(item[1])])):
        m, base = cls.module, lines[id(cls)][1:2]
        inherited = max((len(slots) for c in base for _, offset, slots in c.vtables
                         if offset == 0), default=0)
        for at in index[name].get(info, ()):
            if at - 4 not in m:
                continue
            offset = m.word(at - 4)
            offset -= offset >> 31 << 32
            if not -0x10000 < offset <= 0:
                continue
            slots = read_table(m, at + 4, 0 if offset else inherited)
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


ADJUST = re.compile(r"__v[0-9a-f]{2,3}(_at_[0-9a-f]+)$")


def name_stubs(release, names):
    """A slot of a second base often holds a stub that corrects the object's
    address and goes on to the function of the whole class:
    ldr ip, =-offset; add r0, r0, ip; b function. Name it after that one."""
    modules = {m.name: m for m in release.modules}
    for (name, addr), old in list(names.items()):
        found, m = ADJUST.search(old), modules.get(name)
        if not found or addr not in m.loads or m.word(addr + 4) != 0xE080000C:
            continue
        target = m.calls.get(addr + 8, (None,))[0]
        for start, end in m.edges:
            if start == addr + 8:
                target = end
        owner = release.owner(target, m) if target else None
        goal = names.get((owner.name, target)) if owner is not None else None
        if goal and not ADJUST.search(goal):
            names[name, addr] = goal + found.group(1)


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
    for key, name in creators(release, classes, title, set(owned)).items():
        out.setdefault(key, name)
    # A function that sits in different slots (an empty one shared by the
    # linker or the programmer) says nothing about a single slot.
    for key, uses in owned.items():
        if len(uses) > 1:
            del out[key]
    return out


def text(module, addr):
    """The C string at addr, or None."""
    at = addr - module.base
    if not 0 <= at < len(module.data):
        return None
    end = module.data.find(b"\0", at)
    raw = module.data[at:end] if 0 < end - at < 64 else b""
    return raw.decode("ascii") if raw and all(32 < c < 127 for c in raw) else None


def profile_table(release):
    """The main program has a table with a pointer to the profile of every
    kind of object and, after it, one with their names, closed by END_OF.
    Returns [(index, name, profile address)] and the addresses of both."""
    main = release.modules[0]
    last = main.data.find(b"\0END_OF\0")
    if last < 0:
        return [], None, None
    pointer = main.data.find(struct.pack("<I", main.base + last + 1))
    if pointer < 0 or pointer % 4:
        return [], None, None
    names, at = [], main.base + pointer - 4
    while text(main, main.word(at)):
        names.insert(0, text(main, main.word(at)))
        at -= 4
    table = at + 4 - 4 * len(names)
    return ([(i, name, main.word(table + 4 * i)) for i, name in enumerate(names)],
            table, at + 4)


def is_profile(release, m, addr):
    """Overlays share addresses, so the address of a profile may be anything
    in another overlay. A profile is a function and two small priorities."""
    if addr % 4 or addr not in m or addr + 8 > m.end:
        return False
    order = m.word(addr + 4)
    return release.owner(m.word(addr), m) is not None \
        and order & 0xffff < 0x200 and order >> 16 < 0x200


def plain(name):
    return name.replace("_", "").lower()


def creators(release, classes, title, methods):
    """The functions that make objects, and the profiles that point to them.

    A profile starts with a pointer to the function; two halfwords follow, the
    priorities the base class constructor copies into the execute and the draw
    list. The function is named after the most derived class whose virtual
    table it stores. Overlays share addresses, so an entry of the profile
    table counts only where an overlay has a function that stores a virtual
    table of an fBase_c class there; where two have, the names decide. Classes
    with several profiles get the profile's name added."""
    tables = {}
    for cls in classes.values():
        line = chain(release, classes, cls)
        if line[-1].name == "fBase_c" and len(line) > 1:
            for table, offset, _ in cls.vtables:
                if offset == 0:
                    tables[cls.module.name, table] = cls, len(line)
    makers = {}
    for m in release.modules:
        starts = sorted(m.starts)
        for pc, literal in m.loads.items():
            value = m.word(literal)
            owner = release.owner(value, m)
            found = tables.get((owner.name, value)) if owner is not None else None
            if found:
                key = m.name, starts[bisect.bisect_right(starts, pc) - 1]
                if key not in methods and found[1] > makers.get(key, (None, 0))[1]:
                    makers[key] = found
    profiles, table, name_table = profile_table(release)
    # Some leave the tables to a constructor of their own.
    entries = {addr for _, _, addr in profiles}
    outer = {}
    for m in release.modules:
        starts = sorted(m.starts)
        wanted = {m.word(a) for a in entries if a % 4 == 0 and a in m and a + 4 <= m.end}
        for pc, (target, _) in m.calls.items():
            key = m.name, starts[bisect.bisect_right(starts, pc) - 1]
            owner = release.owner(target, m)
            if key[1] in wanted and key not in makers and owner is not None:
                found = makers.get((owner.name, target))
                if found and found[1] > outer.get(key, (None, 0))[1]:
                    outer[key] = found
    makers.update(outer)
    out, uses = {}, collections.defaultdict(list)
    shared = []
    for _, name, addr in profiles:
        fits = []
        for m in release.modules:
            if is_profile(release, m, addr):
                key = release.owner(m.word(addr), m).name, m.word(addr)
                if key in makers:
                    fits.append((m, key))
        shared.append((name, addr, fits))
    taken = set()
    for final in (False, True):
        for name, addr, fits in shared:
            if name in taken:
                continue
            left = [f for f in fits if (f[0].name, addr) not in out]
            if len(fits) > 1:       # two overlays: the names must agree
                same = [f for f in left if plain(name) in plain(makers[f[1]][0].name)]
                left = same or (left if final else [])
            if len(left) == 1:
                taken.add(name)
                out[left[0][0].name, addr] = "profile_" + name
                key = left[0][1]
                uses[makers[key][0].info, key[0]].append((name, key))
    for users in uses.values():
        for name, key in users:
            cls = title(makers[key][0])
            alone = len({k for _, k in users}) == 1
            out[key] = cls + "__new" + ("" if alone else "_" + name)
    if table:
        out["main", table] = "profiles"
        out["main", name_table] = "profile_names"
    return out


def main():
    import ndsrom
    import program
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("rom")
    parser.add_argument("--class", dest="cls", help="show one class with its slots")
    parser.add_argument("--profiles", action="store_true",
                        help="list the kinds of objects and their classes")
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
    if args.profiles:
        named = names(release, classes)
        for index, name, addr in profile_table(release)[0]:
            where = [m for m in release.modules
                     if named.get((m.name, addr)) == "profile_" + name]
            maker = "?"
            if where:
                owner = release.owner(where[0].word(addr), where[0])
                maker = named[owner.name, where[0].word(addr)].split("__new")[0]
            print("%3d %-24s %-6s %08x  %s" % (
                index, name, where[0].name if where else "?", addr, maker))
        return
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
