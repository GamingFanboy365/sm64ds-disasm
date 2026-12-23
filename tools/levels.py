#!/usr/bin/env python3
"""Extract the level data, the object tables and the actor tables of a ROM.

usage: levels.py ROM [--out DIR] [--only SUBSTRING]

Every level is an overlay of its own.  This tool finds the tables the program
uses to get at the level overlays, walks the level header the way the program
does and writes one JSON per level, plus

  tables.json    object id -> actor, doors, file ids, skyboxes, overlay sets
  actors.json    every actor: name, profile, constructor, class, overlay
  overview.json  what is placed where, and what is never placed or spawned
  coverage.json  bytes of the level overlays that nothing found here explains

The structures are described in docs/formats-levels.md.  Nothing is guessed:
a field whose reading code has not been found is called unknown_XX.
"""

import argparse
import collections
import json
import multiprocessing
import os
import re
import struct
import sys

import lz77
import ndsrom
import releases

ARCHIVE_FIRST = 0x8000
LEVELS = 52
OBJECTS = 326
GROUP_SLOTS = 7
KINDS = ("objects", "entrances", "path_nodes", "paths", "views",
         "simple_objects", "teleporters", "teleport_points", "fog", "doors",
         "exits", "minimap_tilemaps", "minimap_scales", "unknown_13",
         "scripts")
SIZES = (16, 16, 6, 6, 14, 8, 8, 8, 8, 12, 14, 2, 2, 0, 4)
MAP_HEIGHT_ID = 0x1FF
BOSS_OVERLAY, BOSS_LEVELS = 60, (36, 38, 40)
COMMON_OVERLAYS = (98, 102)
SURFACE_MAGIC = b"CLPS"


# First halfwords of a function: push, ldr from the pool, sub sp.
STARTS = (0xE92D, 0xE59F, 0xE24D)


class LevelError(ValueError):
    pass


# -- memory --------------------------------------------------------------

class Module:
    """A program part at its load address."""

    def __init__(self, name, base, data, overlay=None):
        self.name, self.base, self.data = name, base, data
        self.end = base + len(data)
        self.overlay = overlay

    def has(self, address, size=1):
        return self.base <= address and address + size <= self.end

    def raw(self, address, size):
        if size < 0 or not self.has(address, size):
            raise LevelError("%s: 0x%x is outside" % (self.name, address))
        return self.data[address - self.base:address - self.base + size]

    def unpack(self, fmt, address):
        return struct.unpack("<" + fmt,
                             self.raw(address, struct.calcsize("<" + fmt)))

    def u32(self, address):
        return self.unpack("I", address)[0]

    def words(self):
        return struct.unpack_from("<%dI" % (len(self.data) // 4), self.data)

    def text(self, address, limit=100):
        """The printable string at `address`, or None."""
        if not self.has(address):
            return None
        at = address - self.base
        end = self.data.find(b"\0", at, at + limit)
        if end <= at:
            return None
        part = self.data[at:end]
        if all(32 <= c < 127 for c in part):
            return part.decode("ascii")
        return None


def load_literal(module, address):
    """The value an `ldr rX, [pc, #n]` at `address` loads, or None."""
    word = module.u32(address)
    if word & 0x0F7F0000 != 0x051F0000:
        return None
    offset = word & 0xFFF
    target = address + 8 + (offset if word & 1 << 23 else -offset)
    return module.u32(target) if module.has(target, 4) else None


def branch_target(word, address):
    """Where a B or BL at `address` goes, or None."""
    if word >> 25 & 7 != 5 or word >> 28 == 15:
        return None
    offset = (word & 0xFFFFFF ^ 0x800000) - 0x800000
    return address + 8 + offset * 4 & 0xFFFFFFFF


def literals_from(module, address, count):
    """Literal loads among the `count` instructions from `address` on."""
    found = []
    for at in range(address, min(address + count * 4, module.end - 3), 4):
        value = load_literal(module, at)
        if value is not None:
            found.append(value)
    return found


# -- archives ------------------------------------------------------------

def archive_names(data):
    """{index: path} of a file archive with a name table."""
    if data[:4] != b"NARC":
        raise LevelError("not an archive")
    at, names = 16, None
    while at + 8 <= len(data):
        kind, size = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if kind == b"BTNF":
            names = at + 8
        if size < 8:
            raise LevelError("broken archive")
        at += size
    if names is None:
        raise LevelError("archive without names")
    found = {}

    def walk(directory, prefix):
        sub, first = struct.unpack_from("<IH", data,
                                        names + (directory & 0xFFF) * 8)
        pos = names + sub
        while data[pos]:
            length = data[pos] & 0x7F
            name = data[pos + 1:pos + 1 + length].decode("shift_jis")
            is_dir = data[pos] & 0x80
            pos += 1 + length
            if is_dir:
                walk(struct.unpack_from("<H", data, pos)[0],
                     prefix + name + "/")
                pos += 2
            else:
                found[first] = prefix + name
                first += 1

    walk(0xF000, "")
    return found


def archive_files(data):
    """The contents of all files of an archive, in order."""
    count = struct.unpack_from("<I", data, 24)[0]
    at, start = 16, None
    while at + 8 <= len(data):
        kind, size = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if kind == b"GMIF":
            start = at + 8
        at += max(size, 8)
    if start is None:
        raise LevelError("archive without contents")
    spans = [struct.unpack_from("<2I", data, 28 + 8 * i) for i in range(count)]
    return [data[start + a:start + b] for a, b in spans]


# -- finding the tables --------------------------------------------------

class Program:
    """The static program, the overlays and the tables found in them."""

    def __init__(self, rom):
        self.rom = rom
        self.static = Module("arm9", rom.arm9_ram, rom.arm9_expanded())
        self.overlays = [Module("overlay %d" % o.index, o.ram, o.expanded(),
                                o.index) for o in rom.overlays]
        self.modules = [self.static] + self.overlays
        self.names = rom.names()
        self.where = collections.OrderedDict()
        self._find_level_tables()
        self._find_files()
        self._find_handlers()
        self._find_actors()
        self._find_small_tables()

    def note(self, name, address):
        self.where[name] = address

    # levels
    def _find_level_tables(self):
        words = self.static.words()
        base = self.static.base
        starts = [i for i in range(len(words) - LEVELS)
                  if words[i + 1] == words[i] + 1 and 0 < words[i] < 64
                  and all(words[i + n] == words[i] + n for n in range(LEVELS))]
        starts = [i for i in starts
                  if len({self.overlays[words[i + n]].base
                          for n in range(LEVELS)}) == 1]
        if len(starts) != 1:
            raise LevelError("found %d level overlay tables" % len(starts))
        at = starts[0]
        self.level_overlays = list(words[at:at + LEVELS])
        self.note("level_overlays", base + at * 4)
        modules = [self.overlays[n] for n in self.level_overlays]

        def fits(index):
            for n, module in enumerate(modules):
                pointer = words[index + n]
                if not module.has(pointer, 28) or pointer & 3:
                    return False
                surfaces = module.u32(pointer)
                if (not module.has(surfaces, 8)
                        or module.raw(surfaces, 4) != SURFACE_MAGIC):
                    return False
            return True

        found = [i for i in range(len(words) - LEVELS) if fits(i)]
        if len(found) != 1:
            raise LevelError("found %d level header tables" % len(found))
        self.level_headers = list(words[found[0]:found[0] + LEVELS])
        self.note("level_headers", base + found[0] * 4)

        # Overlay sets: seven tables of seven overlays before the level
        # overlay table, one index into each per level behind it.
        size = GROUP_SLOTS * GROUP_SLOTS
        self.groups = [list(words[at - size + s * GROUP_SLOTS:
                                  at - size + (s + 1) * GROUP_SLOTS])
                       for s in range(GROUP_SLOTS)]
        picks = self.static.raw(base + (at + LEVELS) * 4, LEVELS * GROUP_SLOTS)
        self.group_picks = [list(picks[n * GROUP_SLOTS:(n + 1) * GROUP_SLOTS])
                            for n in range(LEVELS)]
        self.note("overlay_sets", base + (at - size) * 4)
        self.note("level_overlay_sets", base + (at + LEVELS) * 4)
        # The loader adds three overlays by number: one for the three levels
        # with a boss of their own, two for (nearly) every level.
        loader = {BOSS_OVERLAY, *COMMON_OVERLAYS}
        if not any(loader <= set(words[i:i + 6]) for i, w in enumerate(words)
                   if w == self.where["overlay_sets"]):
            raise LevelError("overlay loader not understood")
        if (any(o >= len(self.overlays) for row in self.groups for o in row)
                or any(p >= GROUP_SLOTS for p in picks)):
            raise LevelError("overlay sets not understood")
        for address in (self.where["overlay_sets"],
                        self.where["level_overlay_sets"]):
            if address not in self._literal_values():
                raise LevelError("no code refers to the overlay sets")

    def _literal_values(self):
        if not hasattr(self, "_literals"):
            self._literals = set(self.static.words())
        return self._literals

    # files
    def _find_files(self):
        module, best = self.overlays[0], (0, 0)
        words, run = module.words(), 0
        for i, word in enumerate(words + (0,)):
            text = module.text(word)
            if text and "." in text and "/" in text:
                run += 1
            else:
                best = max(best, (run, i - run))
                run = 0
        if best[0] < 1000:
            raise LevelError("file path table not found")
        self.paths = [module.text(w)
                      for w in words[best[1]:best[1] + best[0]]]
        self.note("file_paths", module.base + best[1] * 4)

        self.archives = []
        words = self.static.words()
        ids = {path: n for n, path in self.names.items()}
        for i in range(2, len(words) - 2):
            first, last = words[i] & 0xFFFF, words[i] >> 16
            if first < ARCHIVE_FIRST or last < first or words[i - 2]:
                continue
            path = self.static.text(words[i + 2])
            if not path or not path.endswith(".narc"):
                continue
            path = path.lstrip("/")
            data = lz77.load(self.rom.file(ids[path]))
            if not self.archives:
                self.note("archives", self.static.base + (i - 2) * 4)
            self.archives.append((first, last, path, archive_names(data)))
        if not self.archives:
            raise LevelError("archive table not found")

    def file_path(self, number):
        """Path of the file the program calls `number`."""
        if number < ARCHIVE_FIRST:
            if number >= len(self.paths):
                raise LevelError("file id 0x%x is too large" % number)
            return self.paths[number]
        for first, last, path, names in self.archives:
            if first <= number < last:
                return "%s:%s" % (path, names[number - first])
        raise LevelError("file id 0x%x is in no archive" % number)

    # objects
    def _find_handlers(self):
        module = self.overlays[2]
        words = module.words()
        count = len(KINDS)
        found = []
        for i in range(len(words) - count):
            if not all(module.has(w, 4) and not w & 3
                       for w in words[i:i + count]):
                continue
            table = module.base + (i + count) * 4
            if table in literals_from(module, words[i], 16):
                found.append((i, table))
        if len(found) != 1:
            raise LevelError("found %d level data handler tables" % len(found))
        at, table = found[0]
        self.handlers = list(words[at:at + count])
        self.note("level_data_handlers", module.base + at * 4)
        self.note("object_actors", table)
        # Nothing in the program checks an object number.  The table ends
        # where the next thing some code points at begins; in most releases
        # that thing sits a little further on, but Europe and China agree on
        # the number of entries.
        later = min(w for w in words if table < w < module.end)
        end = min(later, table + 2 * OBJECTS)
        self.object_actors = list(module.unpack("%dH" % ((end - table) // 2),
                                                table))
        tables = [v for v in literals_from(module, self.handlers[9], 16)
                  if module.has(v)]
        if len(tables) != 2:
            raise LevelError("door tables not found")
        actors, params = sorted(tables, reverse=True)
        size = (self.where["level_data_handlers"] - actors) // 2
        self.door_actors = list(module.unpack("%dH" % size, actors))
        self.door_params = list(module.raw(params, actors - params))[:size]
        self.note("door_actors", actors)
        self.note("door_params", params)

        # Two kinds of record always create the same actor; its number is the
        # only constant of that size at the start of their handlers.
        self.fixed = {}
        for kind in (6, 10):
            start = self.handlers[kind]
            values = literals_from(module, start, 16)
            values += [constant(module.u32(start + 4 * n)) for n in range(16)]
            values = {v for v in values if v is not None and 0xFF < v < 0x400}
            if len(values) != 1:
                raise LevelError("no actor number in handler %d" % kind)
            self.fixed[kind] = values.pop()

        # All spawning ends in two functions of the static program.
        spawn = None
        for address in range(self.handlers[0], self.handlers[0] + 200, 4):
            word = module.u32(address)
            if word >> 24 == 0xEB:
                spawn = branch_target(word, address)
        self.note("spawn_actor_at", spawn)
        create = None
        for address in range(spawn, spawn + 80, 4):
            word = self.static.u32(address)
            if word >> 24 == 0xEB:
                create = branch_target(word, address)
        self.note("create_actor", create)
        # The scenes are actors as well, but one at a time: a small function
        # notes the next one.
        words = self.static.words()
        shape = (0xE1D320B0, 0xE1500002, None, 0x11C300B0, 0x13A00001)
        found = [i for i in range(1, len(words) - 5) if all(
            want in (None, words[i + n]) for n, want in enumerate(shape))]
        if len(found) != 1:
            raise LevelError("found %d scene setters" % len(found))
        setter = self.static.base + (found[0] - 1) * 4
        self.note("set_next_scene", setter)

    def _find_actors(self):
        static = self.static
        words = static.words()
        strings = [static.base + m.start() + 1 for m in
                   re.finditer(rb"\0(?=BOOT\0)", static.data)]
        start = [i for i in range(len(words) - 2) if words[i] in strings
                 and static.text(words[i + 1]) == "DSMT"]
        if len(start) != 1:
            raise LevelError("actor name table not found")
        at, names = start[0], []
        while True:
            name = static.text(words[at + len(names)])
            if name is None or not re.fullmatch(r"[A-Z0-9_]+", name):
                raise LevelError("actor name table has no end")
            if name == "END_OF":
                break
            names.append(name)
        self.actor_names = names
        self.note("actor_names", static.base + at * 4)
        first = at - len(names)
        self.note("actor_profiles", static.base + first * 4)
        self.actor_profiles = list(words[first:at])
        if (static.base + first * 4) not in self._literal_values():
            raise LevelError("no code refers to the actor profiles")

    def _find_small_tables(self):
        static = self.static
        words = static.words()
        base = static.base
        near = self.where["level_overlays"]
        # course = table[level]
        self.courses = None
        for i in range(len(words) - 4):
            if words[i:i + 3] == (0xE59F1004, 0xE19100D0, 0xE12FFF1E):
                table = words[i + 3]
                if near - 0x1000 < table < near:
                    self.courses = list(static.unpack("%db" % LEVELS, table))
                    self.note("level_courses", table)
        if self.courses is None:
            raise LevelError("course table not found")
        # skybox: (header[0x18] >> 4) & 31, then table[n - 1]
        wanted = (0xE5900000, 0xE5900018, 0xE1A00220, 0xE200001F, 0xE12FFF1E)
        getter = [i for i in range(len(words) - 5)
                  if words[i + 1:i + 5] == wanted[1:]]
        self.skyboxes = None
        for i in getter:
            target = base + (i - 1) * 4
            for j, word in enumerate(words):
                if word >> 24 != 0xEB:
                    continue
                if branch_target(word, base + j * 4) != target:
                    continue
                for value in literals_from(static, base + j * 4, 24):
                    if near - 0x1000 < value < near and not value & 1:
                        self.skyboxes = value
        if self.skyboxes is None:
            raise LevelError("skybox table not found")
        self.note("skybox_files", self.skyboxes)
        # stage names: pairs of (string, number), 0 .. 51 in order
        self.stage_names = None
        for module in self.overlays:
            words = module.words()
            for i in range(0, len(words) - LEVELS * 2):
                if words[i + 1] == 0 and words[i + 3] == 1 and all(
                        words[i + 2 * n + 1] == n
                        and module.text(words[i + 2 * n])
                        for n in range(LEVELS)):
                    pairs, at = {}, i
                    while module.text(words[at]) and words[at + 1] < 256:
                        pairs[words[at + 1]] = module.text(words[at])
                        at += 2
                    self.stage_names = pairs
                    self.note("stage_names (overlay %d)" % module.overlay,
                              module.base + i * 4)
                    break
            if self.stage_names:
                break


# -- one level -----------------------------------------------------------

class LevelReader:
    """Walks the data of one level overlay and remembers what it touched."""

    def __init__(self, program, number):
        self.program, self.number = program, number
        self.module = program.overlays[program.level_overlays[number]]
        self.header = program.level_headers[number]
        self.used = []
        self.warnings = []

    def take(self, fmt, address):
        size = struct.calcsize("<" + fmt)
        self.used.append((address, address + size))
        return self.module.unpack(fmt, address)

    def object_actor(self, number):
        table = self.program.object_actors
        if number >= len(table):
            self.warnings.append("object id %d is out of range" % number)
            return None, None
        return table[number], self.program.actor_names[table[number]]

    def read(self):
        program = self.program
        (surfaces, common, model, collision, tiles, palette, areas, count,
         flags, scale, rest) = self.take("IIHHHHIBBhI", self.header)
        paths = [program.file_path(n) if n else None
                 for n in (model, collision, tiles, palette)]
        stage_dir = paths[0].split(":")[-1].rsplit("/", 1)[0]
        skybox = rest >> 4 & 31
        out = collections.OrderedDict()
        out["level"] = self.number
        out["overlay"] = self.module.overlay
        out["stage_directory"] = stage_dir
        out["stage_name"] = (program.stage_names or {}).get(self.number)
        out["course"] = program.courses[self.number]
        out["header"] = {
            "address": self.header,
            "model": {"id": model, "path": paths[0]},
            "collision": {"id": collision, "path": paths[1]},
            "minimap_tiles": {"id": tiles, "path": paths[2]},
            "minimap_palette": {"id": palette, "path": paths[3]},
            "flag_01": flags & 1,
            "unknown_15_high": flags >> 1,
            "minimap_scale": scale,
            "unknown_18_low": rest & 15,
            "skybox": skybox,
            "skybox_model": self.skybox_path(skybox),
            "unknown_18_high": rest >> 9,
        }
        picks = program.group_picks[self.number]
        out["overlay_sets"] = {
            "picks": picks,
            "overlays": [program.groups[s][p] if p else None
                         for s, p in enumerate(picks)],
            "always": [BOSS_OVERLAY] * (self.number in BOSS_LEVELS)
            + list(COMMON_OVERLAYS),
        }
        out["surfaces"] = self.read_surfaces(surfaces)
        for kind in KINDS:
            out[kind] = []
        out["minimap_heights"] = []
        out["path_nodes_count_byte"] = None
        self.lists = []
        self.read_list(common, None, out)
        out["areas"] = []
        for index in range(count):
            pointer, animation, minimap, b9, ba, bb = self.take(
                "IIbBBB", areas + 12 * index)
            out["areas"].append(collections.OrderedDict([
                ("area", index), ("minimap", minimap), ("unknown_09", b9),
                ("unknown_0a", ba), ("unknown_0b", bb),
                ("texture_animation",
                 self.read_animation(animation) if animation else None)]))
            if pointer:
                self.read_list(pointer, index, out)
        self.finish_paths(out)
        out["lists"] = self.lists
        out["warnings"] = self.warnings
        return out

    def skybox_path(self, skybox):
        if not skybox:
            return None
        number = self.program.static.unpack(
            "H", self.program.skyboxes + 2 * (skybox - 1))[0]
        return self.program.file_path(number)

    def read_surfaces(self, address):
        magic, size, count = self.take("4sHH", address)
        if magic != SURFACE_MAGIC or size != 8:
            raise LevelError("level %d: bad surface table" % self.number)
        end = address + 8 + 8 * count
        while (self.module.has(end, 8)
               and self.module.raw(end, 8) == b"\xff" * 8):
            self.used.append((end, end + 8))        # filler to 32 bytes
            end += 8
        return [surface(*self.take("II", address + 8 + 8 * i))
                for i in range(count)]

    def read_animation(self, address):
        (frames, scales, angles, moves, count, _pad, tracks) = self.take(
            "IIIIHHI", address)
        out = {"frames": frames, "tracks": []}
        limits = [0, 0, 0]
        for index in range(count):
            at = tracks + 28 * index
            slot, two, name = self.take("HHI", at)
            pairs = self.take("10H", at + 8)
            text = self.module.text(name)
            if text is None:
                raise LevelError("level %d: animation without material"
                                 % self.number)
            self.used.append((name, name + len(text) + 1))
            track = collections.OrderedDict([
                ("material", text), ("unknown_00", slot), ("unknown_02", two)])
            for n, (label, source, table, fmt) in enumerate((
                    ("scale_s", 0, scales, "i"), ("scale_t", 0, scales, "i"),
                    ("rotation", 1, angles, "h"), ("move_s", 2, moves, "i"),
                    ("move_t", 2, moves, "i"))):
                fixed, first = pairs[2 * n], pairs[2 * n + 1]
                amount = 1 if fixed == 1 else max(frames, 1)
                limits[source] = max(limits[source], first + amount)
                step = struct.calcsize(fmt)
                track[label] = list(self.take("%d%s" % (amount, fmt),
                                              table + first * step))
            out["tracks"].append(track)
        return out

    def read_list(self, address, area, out):
        count, _pad, entries = self.take("HHI", address)
        for index in range(count):
            at = entries + 8 * index
            kind, amount, spare, pointer = self.take("BBHI", at)
            layer, kind = kind >> 5, kind & 31
            if kind >= len(KINDS):
                raise LevelError("level %d: record kind %d" %
                                 (self.number, kind))
            self.lists.append({"kind": KINDS[kind], "count": amount,
                               "layer": layer, "area": area,
                               "address": pointer})
            if spare:
                self.warnings.append("record with spare bytes 0x%x" % spare)
            if kind == 2:
                out["path_nodes"].append({"address": pointer, "layer": layer,
                                          "count_byte": amount})
                continue
            if kind == 13:
                out["unknown_13"].append({"address": pointer, "layer": layer,
                                          "count_byte": amount})
                continue
            if kind == 14:
                amount = 1
            read = getattr(self, "read_" + KINDS[kind])
            for n in range(amount):
                record = read(pointer + SIZES[kind] * n, n)
                is_height = record.pop("_height", False)
                where = "minimap_heights" if is_height else KINDS[kind]
                full = collections.OrderedDict(
                    [("layer", layer), ("area", area)])
                if kind in (4, 7, 11, 12, 3, 8):
                    full["index"] = n
                full.update(record)
                out[where].append(full)

    def read_objects(self, at, _index):
        number, x, y, z, rx, ry, rz, param = self.take("H6hH", at)
        actor, name = self.object_actor(number)
        return collections.OrderedDict([
            ("object", number), ("actor", actor), ("name", name),
            ("position", [x, y, z]), ("rotation", [rx, ry, rz]),
            ("param", param)])

    def read_entrances(self, at, index):
        number, x, y, z, rx, ry, rz, bits = self.take("H6hH", at)
        _actor, name = self.object_actor(number)
        view = bits >> 3 & 15
        return collections.OrderedDict([
            ("entrance", index), ("object", number), ("name", name),
            ("position", [x, y, z]), ("rotation", [rx, ry, rz]),
            ("start_area", bits & 7), ("view", None if view == 15 else view),
            ("arrival", bits >> 7 & 15), ("unknown_0e_high", bits >> 11)])

    def read_paths(self, at, _index):
        first, count, three, four, five = self.take("HBBBB", at)
        return collections.OrderedDict([
            ("first_node", first), ("node_count", count),
            ("unknown_03", three), ("unknown_04", four),
            ("unknown_05_low", five & 127), ("unknown_05_flag", five >> 7)])

    def read_views(self, at, _index):
        mode, one, x, y, z, rx, ry, rz = self.take("BB6h", at)
        return collections.OrderedDict([
            ("mode", mode), ("unknown_01", one), ("position", [x, y, z]),
            ("rotation", [rx, ry, rz])])

    def read_simple_objects(self, at, _index):
        bits, x, y, z = self.take("H3h", at)
        number, param = bits & 0x1FF, bits >> 9
        if number == MAP_HEIGHT_ID:
            tile = param & 15
            return collections.OrderedDict([
                ("_height", True), ("above_y", y),
                ("minimap", -1 if tile == 15 else tile),
                ("position", [x, y, z])])
        actor, name = self.object_actor(number)
        return collections.OrderedDict([
            ("object", number), ("actor", actor), ("name", name),
            ("position", [x, y, z]), ("param", param)])

    def read_teleporters(self, at, _index):
        x, y, z, param = self.take("3hH", at)
        return collections.OrderedDict([
            ("position", [x, y, z]), ("radius", ((param & 15) + 1) * 64),
            ("height", ((param >> 4 & 15) + 1) * 64),
            ("teleport_point", param >> 12),
            ("unknown_param_8", param >> 8 & 15)])

    def read_teleport_points(self, at, _index):
        x, y, z, bits = self.take("3hH", at)
        return collections.OrderedDict([
            ("position", [x, y, z]), ("target_area", bits & 15),
            ("angle", (bits >> 4 & 15) << 12), ("unknown_06_high", bits >> 8)])

    def read_fog(self, at, _index):
        on, red, green, blue, near, far = self.take("4B2H", at)
        return collections.OrderedDict([
            ("enabled", on), ("color", [red, green, blue]),
            ("density_near", near), ("density_far", far)])

    def read_doors(self, at, _index):
        x, y, z, angle, param, kind = self.take("4hHH", at)
        actors = self.program.door_actors
        if (kind & 31) >= len(actors):
            raise LevelError("level %d: door kind %d" % (self.number, kind))
        actor = actors[kind & 31]
        return collections.OrderedDict([
            ("kind", kind & 31), ("actor", actor),
            ("name", self.program.actor_names[actor]),
            ("actor_param", self.program.door_params[kind & 31]),
            ("position", [x, y, z]), ("angle", angle),
            ("area_a", param >> 8 & 15), ("area_b", param >> 12),
            ("param_low", param & 255), ("unknown_0a_high", kind >> 5)])

    def read_exits(self, at, _index):
        x, y, z, rx, ry, level, entrance, back, size = self.take("5h4B", at)
        return collections.OrderedDict([
            ("position", [x, y, z]), ("rotation", [rx, ry]),
            ("to_level", level), ("to_entrance", entrance),
            ("return_entrance", None if back == 255 else back),
            ("width", ((size & 15) + 1) * 100),
            ("height", ((size >> 4) + 1) * 100)])

    def read_minimap_tilemaps(self, at, _index):
        number = self.take("H", at)[0]
        return {"id": number,
                "path": self.program.file_path(number) if number else None}

    def read_minimap_scales(self, at, _index):
        return {"value": self.take("h", at)[0]}

    def read_scripts(self, at, _index):
        word = self.take("I", at)[0]
        return {"by_star": [word >> 4 * n & 15 for n in range(8)]}

    def finish_paths(self, out):
        """The program never looks at the node count; take what paths use."""
        ends = [p["first_node"] + p["node_count"] for p in out["paths"]]
        for nodes in out["path_nodes"]:
            count = max([nodes["count_byte"]] + ends)
            nodes["nodes"] = [list(self.take("3h", nodes["address"] + 6 * n))
                              for n in range(count)]
        out["path_nodes_count_byte"] = [n["count_byte"]
                                        for n in out["path_nodes"]]

    def gaps(self):
        """Stretches of the overlay no structure covers: (start, end)."""
        found, at = [], self.module.base
        for start, end in sorted(self.used):
            if start > at:
                found.append((at, start))
            at = max(at, end)
        if at < self.module.end:
            found.append((at, self.module.end))
        return found


def surface(first, second):
    """Take the two words of a surface record apart."""
    return collections.OrderedDict([
        ("sound", first & 31), ("flag_05", first >> 5 & 1),
        ("view", None if first >> 6 & 63 == 63 else first >> 6 & 63),
        ("slope_class", first >> 12 & 7), ("camera_mode", first >> 15 & 15),
        ("behavior", first >> 19 & 31), ("flag_24", first >> 24 & 1),
        ("flag_25", first >> 25 & 1), ("flag_26", first >> 26 & 1),
        ("unknown_27", first >> 27),
        ("path", None if second & 255 == 255 else second & 255),
        ("unknown_40", second >> 8)])


def surface_tables(program):
    """{collision file path: (level number, surface records)}"""
    found = {}
    for number in range(LEVELS):
        reader = LevelReader(program, number)
        words = reader.take("IIHH", reader.header)
        path = program.file_path(words[3])
        found.setdefault(path, []).append(
            (number, reader.read_surfaces(words[0])))
    return found


# -- actors --------------------------------------------------------------

def find_profile(program, number):
    """(module, profile address) of an actor.  Several overlays share an
    address; the right one holds a profile that repeats the actor number."""
    pointer = program.actor_profiles[number]
    found = []
    for module in program.modules:
        if not module.has(pointer, 8):
            continue
        create, order, _draw = module.unpack("IHH", pointer)
        if order != number or create & 3:
            continue
        for part in (module, program.static):
            if part.has(create, 4) and part.u32(create) >> 16 in STARTS:
                found.append(module)
                break
    return found


def class_chain(program, module, vtable):
    """Class names from the type information in front of a vtable."""
    def look(address):
        for part in (module, program.static, program.overlays[2]):
            if part.has(address, 12):
                return part
        # Another overlay of the same set; many share an address, so only a
        # single one with a class name there will do.
        parts = [p for p in program.overlays if p.has(address, 12)
                 and re.match(r"N?\d+[A-Za-z_]", p.text(p.u32(address + 4))
                              or "")]
        return parts[0] if len(parts) == 1 else None

    chain, part = [], look(vtable - 4)
    info = part.u32(vtable - 4) if part else 0
    while info and len(chain) < 12:
        part = look(info)
        if part is None:
            break
        name_at = part.u32(info + 4)
        for source in (part, module, program.static):
            name = source.text(name_at)
            if name and re.match(r"N?\d+[A-Za-z_]", name):
                break
        else:
            break
        plain = re.match(r"\d+(.*)", name)
        chain.append(plain.group(1) if plain else name)
        # A class with a base has a third word; the base's own record starts
        # with the same kind of pointer.
        base = part.u32(info + 8)
        info = base if look(base) else 0
        if base < 0x2000000:
            break
    return chain


def constructor_vtables(program, module, address, depth=0):
    """What a create function stores to offset 0 of the new object, in order.

    `address` is a create function (depth 0: the object is what the first call
    returns) or a constructor (the object is its first argument).
    """
    part = module if module.has(address, 4) else program.static
    if not part.has(address, 4):
        return []
    known, stored, holders = {}, [], {0} if depth else set()
    allocated = bool(depth)
    for at in range(address, min(address + 1200, part.end - 3), 4):
        word = part.u32(at)
        if word & 0xFFFFFFFF == 0xE12FFF1E:
            break
        if word >> 24 & 15 == 11 and word >> 28 != 15:
            if not allocated:
                allocated, holders = True, {0}
                continue
            if 0 in holders and depth < 3:
                stored += constructor_vtables(
                    program, module, branch_target(word, at), depth + 1)
                holders.add(0)      # constructors return their object
            else:
                holders.discard(0)
            known = {r: v for r, v in known.items() if 3 < r < 12}
            continue
        value = load_literal(part, at)
        if value is not None:
            known[word >> 12 & 15] = value
            holders.discard(word >> 12 & 15)
        elif word & 0x0FF00FFF == 0x05800000:        # str rD, [rN]
            if (word >> 16 & 15) in holders and (word >> 12 & 15) in known:
                stored.append(known[word >> 12 & 15])
        elif word & 0x0FEF0FF0 == 0x01A00000:        # mov(s) rD, rM
            target, source = word >> 12 & 15, word & 15
            known.pop(target, None)
            holders.discard(target)
            if source in holders:
                holders.add(target)
        else:
            register = written_register(word)
            known.pop(register, None)
            holders.discard(register)
    return stored


def read_actors(program):
    actors, problems = [], []
    for number, name in enumerate(program.actor_names):
        entry = collections.OrderedDict([("actor", number), ("name", name)])
        found = find_profile(program, number)
        entry["profile"] = program.actor_profiles[number]
        if len(found) != 1:
            problems.append("actor %d (%s): %d profiles" %
                            (number, name, len(found)))
            actors.append(entry)
            continue
        module = found[0]
        create, order, draw = module.unpack("IHH", entry["profile"])
        entry["overlay"] = module.overlay
        entry["create"] = create
        entry["update_order"], entry["draw_order"] = order, draw
        chain = []
        for vtable in reversed(constructor_vtables(program, module, create)):
            chain = class_chain(program, module, vtable)
            if chain:
                entry["vtable"] = vtable
                break
        entry["class"] = chain[0] if chain else None
        entry["bases"] = chain[1:]
        if "dActor_c" in chain and module.has(entry["profile"], 28):
            words = module.unpack("5I", entry["profile"] + 8)
            entry["flags"] = words[0]
            entry["unknown_0c"], entry["unknown_10"] = words[1:3]
            entry["unknown_14"], entry["unknown_18"] = words[3:5]
        actors.append(entry)
    return actors, problems


# -- who spawns what -----------------------------------------------------

def constant(word):
    """The value of a MOV/MVN immediate, or None."""
    if word & 0x0FEF0000 not in (0x03A00000, 0x03E00000):
        return None
    turn = (word >> 8 & 15) * 2
    value = word & 255
    value = (value >> turn | value << 32 - turn) & 0xFFFFFFFF
    return value ^ 0xFFFFFFFF if word >> 22 & 1 else value


def written_register(word):
    """The register a data or load instruction writes, or None."""
    kind = word >> 25 & 7
    if kind in (0, 1):
        if word & 0x0FC000F0 == 0x00000090:       # multiply
            return word >> 16 & 15
        if word & 0x0FFFFFF0 in (0x012FFF10, 0x012FFF30):
            return None
        if kind == 0 and word & 0x90 == 0x90:      # halfword transfers
            return word >> 12 & 15 if word >> 20 & 1 else None
        if 8 <= (word >> 21 & 15) <= 11:           # compares
            return None
        return word >> 12 & 15
    if kind in (2, 3):
        return word >> 12 & 15 if word >> 20 & 1 else None
    return None


# Stands for "whatever the caller passed as argument n".
Argument = collections.namedtuple("Argument", "number")
ARGUMENTS = [Argument(n) for n in range(4)]


def call_sites(module, targets):
    """[(address, function, values or None, table or None)] of all calls to
    the functions in `targets` = {address: number of the argument to watch}.

    A straight walk through each function with the constants its registers and
    stack slots can hold.  A conditional write adds a value, any other write
    replaces it.  Values are numbers, or an Argument of the function the call
    is in.  `table` is set if the value comes from a halfword of a table at a
    constant address.
    """
    sites = []
    known, slots, tables, function = {}, {}, {}, module.base
    for i, word in enumerate(module.words()):
        address = module.base + i * 4
        if word & 0xFFFF4000 == 0xE92D4000:
            known = {n: {a} for n, a in enumerate(ARGUMENTS)}
            slots, tables, function = {}, {}, address
        condition = word >> 28
        if condition == 15:
            continue
        jump = word & 0x0FFFFFF0 in (0x012FFF10, 0x012FFF30)
        if word >> 24 & 15 == 11 or jump:
            if jump:                                 # bx, blx rN
                goals = known.get(word & 15) or ()
            else:
                goals = {branch_target(word, address)}
            watch = next((targets[g] for g in goals if g in targets), None)
            if condition != 14 and jump and watch is None:
                continue                             # early return
            if watch is not None:
                sites.append((address, function, known.get(watch),
                              tables.get(watch)))
            for register in (0, 1, 2, 3, 12):
                known.pop(register, None)
                tables.pop(register, None)
            continue
        target = word >> 12 & 15
        if word & 0x0FFF0000 == 0x058D0000:          # str rD, [sp, #n]
            slots[word & 0xFFF] = known.get(target)
            continue
        register = written_register(word)
        if register is None:
            continue
        table = None
        value = constant(word)
        if value is not None:
            values = {value}
        elif word & 0x0F7F0000 == 0x051F0000:
            value = load_literal(module, address)
            values = {value} if value is not None else None
        elif word & 0x0FFF0FF0 == 0x01A00000:
            values = known.get(word & 15)
            table = tables.get(word & 15)
        elif word & 0x0FFF0000 == 0x059D0000:        # ldr rD, [sp, #n]
            values = slots.get(word & 0xFFF)
        else:
            values = None
            if word & 0x0FF00FF0 == 0x019000B0:      # ldrh rD, [rN, rM]
                bases = known.get(word >> 16 & 15) or ()
                table = next((v for v in bases
                              if v not in ARGUMENTS and v >= 0x2000000), None)
        if condition != 14 and values is not None:
            values = values | (known.get(register) or set())
        for state, new in ((known, values), (tables, table)):
            if new is None:
                state.pop(register, None)
            else:
                state[register] = new
    return sites


def read_spawns(program):
    """Actor numbers given as constants to the functions that create actors
    or pick the next scene, also by way of functions that pass one on."""
    targets = {program.where[name]: 0 for name in (
        "spawn_actor_at", "create_actor", "set_next_scene")}
    todo = dict(targets)
    limit = len(program.actor_names)
    by_actor, unclear = collections.defaultdict(list), []
    while todo:
        more = {}
        for module in program.modules:
            for address, function, values, table in call_sites(module, todo):
                place = {"overlay": module.overlay, "address": address}
                if table:
                    place["table"] = table
                values = values or set()
                passed = {v for v in values if isinstance(v, Argument)}
                for value in passed:
                    if function not in targets:
                        more[function] = value.number
                numbers = {v for v in values - passed if v < limit}
                if not numbers and not passed:
                    unclear.append(place)
                for value in numbers:
                    by_actor[value].append(place)
        targets.update(more)
        todo = more
    return by_actor, unclear


def number_loads(program, numbers):
    """{number: [places]} where code loads exactly one of `numbers` into a
    register: hints for a reader, since the number may mean anything."""
    found = collections.defaultdict(list)
    for module in program.modules:
        if module.overlay in program.level_overlays:
            continue
        for i, word in enumerate(module.words()):
            value = constant(word)
            if value is None:
                value = load_literal(module, module.base + i * 4)
            if value in numbers:
                found[value].append({"overlay": module.overlay,
                                     "address": module.base + i * 4})
    return found


def read_minigames(program, places):
    """Scene numbers in the table of 52 byte records the minigame scene picks
    from; empty for a release without minigames."""
    for place in places:
        if "table" not in place or place["overlay"] is None:
            continue
        module = program.overlays[place["overlay"]]
        found, at = [], place["table"]
        while module.has(at, 52):
            number = module.unpack("H", at)[0]
            if (number >= len(program.actor_names) or not
                    program.actor_names[number].startswith("MG_")):
                break
            found.append(number)
            at += 52
        if found:
            return found
    return []


# -- the whole ROM -------------------------------------------------------

def level_records(level):
    """(group, object id or None, actor number, record) of everything a
    level creates."""
    for group in ("objects", "simple_objects"):
        for record in level[group]:
            yield group, record["object"], record["actor"], record
    for record in level["entrances"]:
        yield "entrances", record["object"], None, record
    for record in level["doors"]:
        yield "doors", None, record["actor"], record


def overview(program, levels, actors):
    objects = collections.defaultdict(collections.Counter)
    placed = collections.defaultdict(collections.Counter)
    for level in levels:
        for group, number, actor, _record in level_records(level):
            if number is not None:
                objects[number][level["level"]] += 1
                actor = program.object_actors[number]
            placed[actor][level["level"]] += 1
        for kind, group in ((6, "teleporters"), (10, "exits")):
            if level[group]:
                actor = program.fixed[kind]
                placed[actor][level["level"]] += len(level[group])
    spawns, unclear = read_spawns(program)
    names = program.actor_names
    minigames = read_minigames(program, unclear)
    for number in minigames:
        spawns[number].append({"minigame_table": True})

    # Exits: which entrances of which level does something lead to?
    wanted = collections.defaultdict(set)
    for level in levels:
        for leave in level["exits"]:
            wanted[leave["to_level"]].add(leave["to_entrance"])
            if leave["return_entrance"] is not None:
                wanted[level["level"]].add(leave["return_entrance"])
    out = collections.OrderedDict()
    out["objects"] = [
        {"object": n, "actor": a, "name": names[a],
         "placed": sum(objects[n].values()), "levels": sorted(objects[n])}
        for n, a in enumerate(program.object_actors)]
    out["objects_never_placed"] = [
        {"object": n, "actor": a, "name": names[a],
         "other_objects_with_this_actor":
             [m for m, b in enumerate(program.object_actors)
              if b == a and m != n]}
        for n, a in enumerate(program.object_actors) if not objects[n]]
    out["actors_not_in_object_table"] = [
        {"actor": n, "name": name} for n, name in enumerate(names)
        if n not in program.object_actors]
    quiet = []
    for entry in actors:
        number = entry["actor"]
        if placed[number] or spawns.get(number):
            continue
        quiet.append(collections.OrderedDict([
            ("actor", number), ("name", entry["name"]),
            ("class", entry.get("class")), ("overlay", entry.get("overlay")),
            ("objects", [m for m, b in enumerate(program.object_actors)
                         if b == number])]))
    # Small numbers are everywhere, so leave out the main scenes.
    loads = number_loads(program, {e["actor"] for e in quiet
                                   if e["actor"] > 8})
    for entry in quiet:
        entry["number_loaded_at"] = loads[entry["actor"]]
    out["actors_never_placed_nor_spawned_by_constant"] = quiet
    out["spawn_calls_with_unknown_actor"] = unclear
    out["minigame_table"] = [{"actor": n, "name": names[n]}
                             for n in minigames]
    out["actor_spawns"] = [
        {"actor": n, "name": names[n], "calls": spawns[n]}
        for n in sorted(spawns)]
    rows = []
    for level in levels:
        layers = collections.Counter(e["layer"] for e in level["entrances"])
        indices = {e["entrance"] for e in level["entrances"]}
        reached = wanted[level["level"]]
        rows.append(collections.OrderedDict([
            ("level", level["level"]), ("stage", level["stage_directory"]),
            ("name", level["stage_name"]),
            ("objects", sum(1 for _ in level_records(level))),
            ("entrances", len(indices)), ("entrance_layers", dict(layers)),
            ("exits_lead_here", sorted(reached)),
            ("entrances_no_exit_leads_to", sorted(indices - reached)),
            ("exits_to_missing_entrances", sorted(reached - indices))]))
    out["levels"] = rows
    # Does a level load the overlay every actor in it needs?
    homes = {a["actor"]: a.get("overlay") for a in actors}
    missing = []
    for level in levels:
        loaded = set(level["overlay_sets"]["overlays"]) | set(
            level["overlay_sets"]["always"]) | {level["overlay"], None, 2}
        lost = collections.Counter()
        for _group, number, actor, _record in level_records(level):
            if actor is None:
                actor = program.object_actors[number]
            if homes[actor] not in loaded:
                lost[actor] += 1
        missing += [{"level": level["level"], "actor": a, "name": names[a],
                     "overlay": homes[a], "count": n}
                    for a, n in sorted(lost.items())]
    out["placed_without_their_overlay"] = missing
    return out


_program = None


def _open(rom_path):
    global _program
    with open(rom_path, "rb") as f:
        _program = Program(ndsrom.Rom(f.read()))


def _one_level(number):
    try:
        reader = LevelReader(_program, number)
        level = reader.read()
        gaps = []
        for start, end in reader.gaps():
            data = reader.module.raw(start, end - start)
            if any(data):
                gaps.append({"start": start, "size": end - start})
        return number, level, gaps, None
    except (LevelError, struct.error, IndexError, KeyError) as error:
        return number, None, None, str(error) or repr(error)


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=1, ensure_ascii=False)
        f.write("\n")


def file_stem(level):
    return "%02d_%s" % (level["level"],
                        level["stage_directory"].rsplit("/", 1)[-1])


def extract(rom_path, out=None, only=None, jobs=None):
    """Write everything; returns (done, failures, short description)."""
    with open(rom_path, "rb") as f:
        data = f.read()
    release = releases.identify(data) or "unknown"
    out = out or os.path.join("build", "assets", release, "levels")
    os.makedirs(out, exist_ok=True)
    failures = []
    _open(rom_path)
    program = _program
    with multiprocessing.Pool(jobs or os.cpu_count(), _open,
                              (rom_path,)) as pool:
        results = pool.map(_one_level, range(LEVELS))
    levels, coverage, done = [], [], 0
    for number, level, gaps, error in results:
        if error:
            failures.append("level %d: %s" % (number, error))
            continue
        levels.append(level)
        coverage.append({"level": number, "stage": level["stage_directory"],
                         "gaps": gaps})
        if only and only not in file_stem(level):
            continue
        write_json(os.path.join(out, file_stem(level) + ".json"), level)
        done += 1
    actors, problems = read_actors(program)
    failures += problems
    write_json(os.path.join(out, "actors.json"), actors)
    write_json(os.path.join(out, "tables.json"), collections.OrderedDict([
        ("addresses", {k: "0x%x" % v for k, v in program.where.items()}),
        ("objects", [{"object": n, "actor": a, "name": program.actor_names[a]}
                     for n, a in enumerate(program.object_actors)]),
        ("doors", [{"kind": n, "actor": a, "name": program.actor_names[a],
                    "param": p} for n, (a, p) in enumerate(
                        zip(program.door_actors, program.door_params))]),
        ("stage_names", program.stage_names),
        ("level_courses", program.courses),
        ("overlay_sets", program.groups),
        ("files", program.paths),
        ("archives", [{"first": a, "last": b, "path": p, "files": len(n)}
                      for a, b, p, n in program.archives])]))
    if not failures:
        write_json(os.path.join(out, "overview.json"),
                   overview(program, levels, actors))
    write_json(os.path.join(out, "coverage.json"), coverage)
    return done, failures, "%s: %d levels, %d actors, %d object ids" % (
        release, len(levels), len(actors), len(program.object_actors))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Extract level data and actor tables from a ROM.")
    parser.add_argument("rom")
    parser.add_argument("--out", help="output directory")
    parser.add_argument("--only", help="write only levels with this in "
                        "their file name")
    parser.add_argument("--jobs", type=int)
    args = parser.parse_args(argv)
    try:
        done, failures, text = extract(args.rom, args.out, args.only,
                                       args.jobs)
    except (LevelError, ndsrom.RomError, OSError) as error:
        print("failed: %s" % error, file=sys.stderr)
        return 1
    print(text)
    for failure in failures:
        print("failed: " + failure, file=sys.stderr)
    print("levels: %d done, %d failed" % (done, len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
