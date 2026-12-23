#!/usr/bin/env python3
"""Extract the 2D graphics: tile sets, palettes, screens, sprites, fonts.

    python3 tools/graphics2d.py ROM [--out DIR] [--only SUBSTRING]

The formats are described in docs/formats-2d.md. Which palette and which
tiles belong to a screen is not stored in the files; the tables below record
what the loading code does with each of them.
"""

import argparse
import bisect
import collections
import json
import multiprocessing
import os
import re
import struct
import sys
import traceback
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lz77         # noqa: E402
import ndsrom       # noqa: E402
import png          # noqa: E402
import releases     # noqa: E402


class FormatError(ValueError):
    pass


# -- containers -------------------------------------------------------------

def unpack(data):
    """Plain contents of a graphics file: with the LZ77 magic, a bare
    BIOS-format stream, or stored as is."""
    if lz77.is_packed(data):
        return lz77.load(data)
    if len(data) > 4 and data[0] == 0x10:
        size = struct.unpack_from("<I", data)[0] >> 8
        if size and size % 32 == 0:
            try:
                return lz77.expand_stream(data)
            except (lz77.Lz77Error, IndexError):
                pass
    return bytes(data)


def narc_files(data):
    """[(path, contents)] of an archive, in file order."""
    if data[:4] != b"NARC":
        raise FormatError("not an archive")
    at, blocks = struct.unpack_from("<H", data, 12)[0], {}
    for _ in range(struct.unpack_from("<H", data, 14)[0]):
        magic, size = struct.unpack_from("<4sI", data, at)
        blocks[magic] = at + 8
        at += size
    table, names, image = blocks[b"BTAF"], blocks[b"BTNF"], blocks[b"GMIF"]
    count = struct.unpack_from("<I", data, table)[0]
    spans = [struct.unpack_from("<2I", data, table + 4 + 8 * i)
             for i in range(count)]
    found = {}

    def walk(directory, prefix):
        sub, first, _ = struct.unpack_from(
            "<IHH", data, names + (directory & 0xFFF) * 8)
        at = names + sub
        while data[at]:
            kind, length = data[at] & 0x80, data[at] & 0x7F
            name = data[at + 1:at + 1 + length].decode("shift_jis")
            at += 1 + length
            if kind:
                child = struct.unpack_from("<H", data, at)[0]
                at += 2
                walk(child, prefix + name + "/")
            else:
                found[first] = prefix + name
                first += 1

    walk(0xF000, "")
    return [(found.get(i, "file%04d" % i), data[image + a:image + b])
            for i, (a, b) in enumerate(spans)]


def all_files(rom):
    """Yield (path, contents) of every file, looking into archives."""
    for index, path in sorted(rom.names().items()):
        data = rom.file(index)
        if path.endswith(".narc"):
            for name, inner in narc_files(lz77.load(data)):
                yield path[:-5] + "/" + name, inner
        else:
            yield path, data


# -- images -----------------------------------------------------------------

def palette(data):
    """List of (r, g, b) from hardware colours."""
    return [png.rgb555(v) for v in
            struct.unpack("<%dH" % (len(data) // 2), data[:len(data) & ~1])]


def tiles(data, bits):
    """List of tiles, each 64 bytes of colour numbers."""
    if bits == 8:
        return [data[i:i + 64] for i in range(0, len(data) - 63, 64)]
    out = []
    for i in range(0, len(data) - 31, 32):
        tile = bytearray(64)
        chunk = data[i:i + 32]
        tile[0::2] = bytes(b & 15 for b in chunk)
        tile[1::2] = bytes(b >> 4 for b in chunk)
        out.append(bytes(tile))
    return out


FLIP_X = [y * 8 + 7 - x for y in range(8) for x in range(8)]


def flip(tile, horizontal, vertical):
    if horizontal:
        tile = bytes(tile[i] for i in FLIP_X)
    if vertical:
        tile = b"".join(tile[i:i + 8] for i in range(56, -8, -8))
    return tile


class Canvas:
    """An indexed image; colour number 0 stays transparent."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.pixels = bytearray(width * height)

    def put(self, x, y, tile, base=0, opaque=False):
        """Draw an 8x8 tile, adding `base` to its non-zero colour numbers."""
        for row in range(8):
            if not 0 <= y + row < self.height:
                continue
            at = (y + row) * self.width
            for column in range(8):
                value = tile[row * 8 + column]
                if (value or opaque) and 0 <= x + column < self.width:
                    self.pixels[at + x + column] = (base + value) & 0xFF

    def put_plain(self, x, y, lines):
        """Copy eight ready rows of 8 pixels; the tile must lie inside."""
        at = y * self.width + x
        for line in lines:
            self.pixels[at:at + 8] = line
            at += self.width

    def save(self, path, colours):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        table = (list(colours) + [(255, 0, 255)] * 256)[:256]
        png.write(path, self.width, self.height, bytes(self.pixels), table, [0])


def swatch(colours, path, cell=8):
    """A palette as 16 squares per row."""
    rows = max(1, (len(colours) + 15) // 16)
    image = Canvas(16 * cell, rows * cell)
    for i in range(min(len(colours), 256)):
        x, y = i % 16 * cell, i // 16 * cell
        for line in range(cell):
            at = (y + line) * image.width + x
            image.pixels[at:at + cell] = bytes([i]) * cell
    os.makedirs(os.path.dirname(path), exist_ok=True)
    png.write(path, image.width, image.height, bytes(image.pixels),
              (colours + [(0, 0, 0)] * 256)[:256])


def compose(entries, width, height, tile_list, bits, first=0):
    """Draw a screen of 16-bit entries that is width x height tiles.
    Returns (canvas, palette rows seen per tile, entries without a tile)."""
    image, rows, missing, ready = Canvas(width * 8, height * 8), {}, 0, {}
    for i, entry in enumerate(entries[:width * height]):
        number = (entry & 0x3FF) - first
        if not 0 <= number < len(tile_list):
            missing += 1
            continue
        row = entry >> 12 if bits == 4 else 0
        rows.setdefault(number, row)
        if entry not in ready:
            tile = flip(tile_list[number], entry & 0x400, entry & 0x800)
            tile = bytes(value and value + row * 16 for value in tile)
            ready[entry] = [tile[k:k + 8] for k in range(0, 64, 8)]
        image.put_plain(i % width * 8, i // width * 8, ready[entry])
    return image, rows, missing


def screen_layout(data):
    """(entries in reading order, width, height) of a screen file.

    256 entries are a 16 x 16 map, everything longer is made of 32 x 32
    blocks as the hardware lays them out: two of them below each other, four
    as a square. Two blocks can also be meant side by side or be two separate
    screens; the table SCREENS below tells."""
    entries = struct.unpack("<%dH" % (len(data) // 2), data[:len(data) & ~1])
    if len(entries) == 256:
        return entries, 16, 16
    if len(entries) in (1024, 2048):
        return entries, 32, len(entries) // 32
    if len(entries) == 4096:
        out = []
        for half in (0, 2048):
            for y in range(32):
                out += entries[half + y * 32:half + y * 32 + 32]
                out += entries[half + 1024 + y * 32:half + 1024 + y * 32 + 32]
        return out, 64, 64
    raise FormatError("screen with %d entries" % len(entries))


def side_by_side(entries):
    """Two 32 x 32 blocks next to each other."""
    out = []
    for y in range(32):
        out += entries[y * 32:y * 32 + 32]
        out += entries[1024 + y * 32:1024 + y * 32 + 32]
    return out, 64, 32


def sheet(tile_list, width, rows=None, row=0):
    """All tiles in reading order. rows: palette row per tile number."""
    image = Canvas(width * 8, (len(tile_list) + width - 1) // width * 8)
    for i, tile in enumerate(tile_list):
        base = (rows.get(i, row) if rows else row) * 16
        image.put_plain(i % width * 8, i // width * 8,
                        [bytes(v and v + base for v in tile[k:k + 8])
                         for k in range(0, 64, 8)])
    return image


# -- sprites ----------------------------------------------------------------

SIZES = (((8, 8), (16, 16), (32, 32), (64, 64)),        # square
         ((16, 8), (32, 8), (32, 16), (64, 32)),        # wide
         ((8, 16), (8, 32), (16, 32), (32, 64)))        # tall

Part = collections.namedtuple("Part", "x y width height tile row flip_x "
                                      "flip_y eight")


def read_parts(data, at):
    """The sprite list at data[at]: records of three hardware attribute words
    and a marker, 0xFFFF in the last one. None if it is not one."""
    parts = []
    while at + 8 <= len(data) and len(parts) < 128:
        first, second, third, marker = struct.unpack_from("<4H", data, at)
        if (first >> 14 == 3 or first >> 8 & 3 == 2 or first >> 10 & 3 == 3
                or marker not in (0, 0xFFFF)):
            return None
        width, height = SIZES[first >> 14][second >> 14]
        y, x = first & 0xFF, second & 0x1FF
        turned = first & 0x100      # rotated or scaled: the flips mean else
        parts.append(Part(x - 512 if x >= 256 else x,
                          y - 256 if y >= 128 else y, width, height,
                          third & 0x3FF, third >> 12,
                          bool(second & 0x1000) and not turned,
                          bool(second & 0x2000) and not turned,
                          bool(first & 0x2000)))
        at += 8
        if marker:
            return parts
    return None


def draw_parts(parts, tile_list, bits=4):
    """(canvas, tile numbers used -> palette row). Tiles are numbered as in
    the two-dimensional mapping, 32 to a row of video memory."""
    left = min(p.x for p in parts)
    top = min(p.y for p in parts)
    image = Canvas(max(p.x + p.width for p in parts) - left,
                   max(p.y + p.height for p in parts) - top)
    used, missing = {}, 0
    for p in reversed(parts):       # the first one is in front
        step = 2 if bits == 8 else 1
        for y in range(0, p.height, 8):
            for x in range(0, p.width, 8):
                number = p.tile + y // 8 * 32 + x // 8 * step
                if bits == 8:
                    number //= 2
                if number >= len(tile_list) or tile_list[number] is None:
                    missing += 1
                    continue
                used.setdefault(number, p.row)
                image.put(
                    p.x - left + (p.width - 8 - x if p.flip_x else x),
                    p.y - top + (p.height - 8 - y if p.flip_y else y),
                    flip(tile_list[number], p.flip_x, p.flip_y),
                    0 if bits == 8 else p.row * 16)
    return image, used, missing


# Sprite lists are part of the programs. Which tiles a list means follows from
# the code around it, so the next functions read a little of that code.

NAME_MODULE = 0         # overlay with the table of file names


class Module:
    def __init__(self, name, base, data, bss=0, starters=()):
        self.name, self.base, self.data = name, base, data
        self.end = base + len(data) + bss       # with the cleared memory
        self.starters = starters                # static initialisers
        self.words = struct.unpack("<%dI" % (len(data) // 4),
                                   data[:len(data) & ~3])

    def __contains__(self, address):
        return self.base <= address < self.base + len(self.data)

    def text(self, address):
        end = self.data.find(b"\0", address - self.base)
        return self.data[address - self.base:end]


def modules(rom):
    out = {"arm9": Module("arm9", rom.arm9_ram, rom.arm9_expanded())}
    for overlay in rom.overlays:
        name = "ov%03d" % overlay.index
        module = Module(name, overlay.ram, overlay.expanded(), overlay.bss)
        first, last = ((at - overlay.ram) // 4
                       for at in (overlay.init_start, overlay.init_end))
        module.starters = [word for word in module.words[first:last] if word]
        out[name] = module
    return out


def file_table(parts):
    """File names by the number the program uses: the longest run of
    pointers into its own module."""
    module = parts["ov%03d" % NAME_MODULE]
    best = start = 0, 0
    first = None
    for i, word in enumerate(module.words + (0,)):
        inside = word in module
        if inside and first is None:
            first = i
        elif not inside and first is not None:
            if i - first > best[1] - best[0]:
                best = first, i
            first = None
    return [module.text(module.words[i]).decode("latin-1")
            for i in range(*best)]


def rotate(word):
    """The constant in a data processing instruction."""
    turn = (word >> 8 & 15) * 2
    return ((word & 255) >> turn | (word & 255) << 32 - turn) & 0xFFFFFFFF


def first_argument(module, index):
    """Constant in r0 at the call in word `index`, or None."""
    plus = 0
    for at in range(index - 1, max(index - 7, 0), -1):
        word = module.words[at]
        if word >> 24 == 0xEB:
            return None
        if word >> 12 & 15:
            continue
        if word & 0xFFF00000 == 0xE3A00000:
            return rotate(word) + plus
        if word & 0xFFFF0000 == 0xE59F0000:
            pool = at + 2 + (word & 0xFFF) // 4
            return module.words[pool] + plus if pool < len(
                module.words) else None
        if word & 0xFFFFF000 == 0xE2800000:
            plus += rotate(word)
        elif word >> 28 == 14 and (word >> 25 & 7 < 2 or word >> 20 & 1):
            return None
    return None


def loads(module, table):
    """[(address, file name)] of the calls that load a graphics file named by
    a constant, either its number or its path."""
    found, hits, calls = [], collections.Counter(), collections.Counter()
    names = collections.defaultdict(set)
    for i, word in enumerate(module.words):
        if word >> 24 != 0xEB:
            continue
        value = first_argument(module, i)
        if value is None:
            continue
        target = (i + 2 + ((word & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4
        name, by_path = "", value in module
        if value < len(table):
            name = table[value]
        elif by_path:
            name = module.text(value).decode("latin-1")
        calls[target] += 1
        if name.endswith(("_ncg.bin", "_ncl.bin", "_nsc.bin")):
            hits[target] += 1
            names[target].add(name)
            found.append((module.base + i * 4, name, target, by_path))
    # A small constant can be many things. The loaders are the functions that
    # get many different ones, hardly any of them not a graphics file.
    return [(address, name) for address, name, target, by_path in found
            if by_path
            or len(names[target]) >= 15 and hits[target] * 10 >= calls[target] * 9]


def sprite_lists(module, parts):
    """{address: ([Part], [addresses that point to it])}"""
    pointers = collections.defaultdict(list)
    for other in parts:
        for i, word in enumerate(other.words):
            if not word & 3 and word in module:
                pointers[word].append((other.name, other.base + i * 4))
    out = {}
    for address, uses in sorted(pointers.items()):
        found = read_parts(module.data, address - module.base)
        if found and any(p.x or p.y or p.tile for p in found):
            out[address] = found, uses
    # A pointer into the middle of a list is a coincidence.
    covered, end = [], 0
    for address, (found, _) in out.items():
        if address < end:
            covered.append(address)
        end = max(end, address + len(found) * 8)
    for address in covered:
        del out[address]
    return out


RETURN = 0xE12FFF1E         # bx lr


def function_end(module, address):
    """Address of the next function behind the code at `address`: the first
    push, or stack allocation, that follows a return and its constants."""
    at, back = (address - module.base) // 4, False
    while at < len(module.words):
        word = module.words[at]
        if back and word >> 16 in (0xE92D, 0xE24D):
            break
        back = back or word == RETURN
        at += 1
    return module.base + at * 4


def sheet_owners(module, table):
    """Which sprite tile sets each address of the mini-game overlay belongs to.

    Every mini-game ends with the function that loads its graphics, so code
    belongs to the first such function behind it. Data belongs to the code
    that points to it, directly, through other tables, or through a copy a
    static initialiser makes. A function that is called by name belongs to its
    callers, since some are shared by games far away. Returns a function:
    address -> set of names."""
    games = []                          # [last address, {tile set}]
    for address, path in loads(module, table):
        kind, name, _ = split_name(path)
        if name.startswith("mg_bg_smart_ball"):
            names = {"mg_smart_ball_lay00", "mg_smart_ball_lay01"}
        elif (kind == "nsc" or not name.startswith("mg_") or name.startswith(
                ("mg_bg_", "mg_option", "mg_common", "mg_result", "mg_menu"))):
            continue
        else:
            names = {name}
        if name in ("mg_teresa", "mg_teresa_ten"):      # used together
            names = {"mg_teresa", "mg_teresa_ten"}
        end = function_end(module, address)
        if games and games[-1][0] == end:
            games[-1][1].update(names)
        else:
            games.append([end, set(names)])
    if not games:
        return lambda address: set()
    code = games[-1][0]
    start = min(module.starters, default=module.end)
    pointers = collections.defaultdict(list)
    for i, word in enumerate(module.words):
        if code <= word < module.end:
            pointers[word].append(module.base + i * 4)
    last_start = max(module.starters, default=0)

    calls = collections.defaultdict(list)       # function: places of its calls
    for i, word in enumerate(module.words):
        if word >> 24 == 0xEB:
            here = module.base + i * 4
            away = (word & 0xFFFFFF) - (word >> 23 & 1) * 0x1000000
            if module.base <= here + 8 + away * 4 < code:
                calls[here + 8 + away * 4].append(here)
    called = sorted(calls)

    def games_of(place, seen):
        """The games whose code gets to this place of the program."""
        nearest = bisect.bisect_right(called, place) - 1
        if nearest >= 0:
            top = called[nearest]
            if place < function_end(module, top):
                if top in seen:
                    return set()
                seen.add(top)
                return set().union(*(games_of(user, seen)
                                     for user in calls[top] if user < code))
        return next(names for end, names in games if place < end)

    def owners(address, seen):
        found = set()
        if address in seen or len(seen) > 200:
            return found
        seen.add(address)
        for user in pointers.get(address, ()):
            if user < code:
                found |= games_of(user, set())
            elif start <= user <= last_start + 0x400:
                # A static initialiser: go on with the copy it makes. Its
                # constants are pairs of source and target.
                word = module.words[(user - module.base) // 4 + 1]
                if module.base + len(module.data) <= word < module.end:
                    found |= owners(word, seen)
            else:
                top = user              # an entry of a table: find its start
                while top >= code and top not in pointers \
                        and user - top < 0x400:
                    top -= 4
                found |= owners(top, seen)
        return found

    return lambda address: owners(address, set())


def seam(parts, edges):
    """How unlikely a sprite is: the share of the outline with drawn pixels
    (pictures rarely touch it), plus half the share of empty tiles."""
    def covered(x, y, own):
        return any(q is not own and q.x <= x < q.x + q.width
                   and q.y <= y < q.y + q.height for q in parts)

    drawn = seen = empty = count = 0
    for p in parts:
        for y in range(0, p.height, 8):
            for x in range(0, p.width, 8):
                count += 1
                number = p.tile + y // 8 * 32 + x // 8
                sides = edges[number] if number < len(edges) else None
                if not sides or not sides[4]:
                    empty += 1
                    continue
                top, bottom, left, right, _ = sides
                at_x = p.x + (p.width - 8 - x if p.flip_x else x)
                at_y = p.y + (p.height - 8 - y if p.flip_y else y)
                if p.flip_x:
                    left, right = right, left
                if p.flip_y:
                    top, bottom = bottom, top
                for value, outer, px, py in (
                        (top, at_y == p.y, at_x + 4, at_y - 1),
                        (bottom, at_y == p.y + p.height - 8,
                         at_x + 4, at_y + 8),
                        (left, at_x == p.x, at_x - 1, at_y + 4),
                        (right, at_x == p.x + p.width - 8,
                         at_x + 8, at_y + 4)):
                    if outer and not covered(px, py, p):
                        drawn += value
                        seen += 8
    return drawn / max(seen, 1) + empty / count * (1.5 if empty == count
                                                   else .75)


def tile_edges(tile_list):
    """What seam() needs to know about each tile: drawn pixels on the four
    sides and whether there is a picture. The artists marked free space with
    copies of one tile; those count as no picture."""
    copies = collections.Counter(t for t in tile_list if t)
    return [t and (sum(map(bool, t[:8])), sum(map(bool, t[56:])),
                   sum(map(bool, t[::8])), sum(map(bool, t[7::8])),
                   any(t) and (copies[t] < 12 or len(set(t)) == 1))
            for t in tile_list]


# -- what belongs together ---------------------------------------------------

# screen names : tile sets : palettes [: layout]
# "tiles@N" are loaded to tile number N, "palette@N" to 16-colour row N, as
# the loading code does; "=" is the name of the screen itself. An 8-bit tile
# set uses the palette as one table. Layouts: "pair" two blocks side by side,
# "two" two separate screens.
SCREENS = """
mg_bg_amida_face_up mg_bg_amida_face_down mg_bg_amida1 mg_bg_curling1
  mg_bg_curling2 mg_bg_hana_sagase1 mg_bg_hana_sagase2 mg_bg_luigi1
  mg_bg_pachinko_up mg_bg_pachinko_down mg_bg_slot_down mg_bg_slot_face
  mg_bg_sound2 mg_bg_teresa2 mg_bg_flower_up mg_bg_flower_down : = : =@3
mg_bg_amida2_1 mg_bg_amida2_2 : mg_bg_amida2 : mg_bg_amida2@3
mg_bg_bomroom_up mg_bg_bomroom_down elevator blue_shadow light_up
  : mg_bg_bomroom@512 : mg_bg_bomroom@12
mg_bg_wrecking_crew_up mg_bg_wrecking_crew_down
  : mg_bg_wrecking_crew@512 : mg_bg_wrecking_crew@15
mg_bg_cup2_1 mg_bg_cup2_2 : mg_bg_cup@512 : mg_bg_cup@3
mg_bg_curling1_left mg_bg_curling1_right : mg_bg_curling1 : mg_bg_curling1@3
mg_bg_jokyu_curling1 mg_bg_jokyu_curling1_mato mg_bg_jokyu_curling2
  : mg_bg_jokyu_curling : mg_bg_jokyu_curling@3
mg_bg_3d_esp : =@512 : =@15
mg_bg_luigi2 mg_bg_luigi2_black : mg_bg_luigi2@512 : mg_bg_luigi2@15
koopa_ship_up : mg_bg_koopa_ship_up : mg_bg_pachinko_up@3
hei_top_down : mg_bg_pachinko_down : mg_bg_pachinko_down@3
mg_bg_pazzle_panel_up mg_bg_pazzle_panel_down yosifinx_normal yosifinx_bikkuri
  : mg_bg_pazzle_panel@512 : mg_bg_pazzle_panel@13
mg_bg_roulette yaku : mg_bg_roulette : mg_bg_roulette@13
mg_bg_card2 : = : =@5
mg_bg_pause : = : =@1
mg_bg_option : mg_option : mg_option@0
mg_bg_slot_face02 mg_bg_slot_face_nuki mg_bg_slot_face_down
  : mg_bg_slot_face : mg_bg_slot_face@3
mg_bg_slot_up mg_bg_slot_score_up
  : mg_bg_slot_up mg_bg_slot_grade@960 : mg_bg_slot_up@3
grade badwizer : mg_bg_slot_grade@960 : mg_bg_slot_down@3
mg_bg_smart_ball_lay00_1_frame : = : mg_bg_smart_ball_lay00_1@3
mg_bg_smart_ball_lay00_2_frame : = : mg_bg_smart_ball_lay00_2@3
mg_bg_smart_ball_lay01_1_frame : = : mg_bg_smart_ball_lay01_1@3
mg_bg_smart_ball_lay01_2_frame : = : mg_bg_smart_ball_lay01_2@3
mg_bg_smart_ball_lay00_1 mg_bg_smart_ball_lay00_2 mg_bg_smart_ball_lay01_1
  mg_bg_smart_ball_lay01_2 : = : =@3
mg_bg_smart_ball_lay00_1_00 : mg_bg_smart_ball_lay00_1
  : mg_bg_smart_ball_lay00_1@3
mg_bg_smart_ball_lay00_2_00 : mg_bg_smart_ball_lay00_2
  : mg_bg_smart_ball_lay00_2@3
mg_bg_smart_ball_lay01_1_00 : mg_bg_smart_ball_lay01_1
  : mg_bg_smart_ball_lay01_1@3
mg_bg_smart_ball_lay01_2_00 : mg_bg_smart_ball_lay01_2
  : mg_bg_smart_ball_lay01_2@3
mg_bg_result : = : mg_result
mg_bg_teresa1_on mg_bg_teresa1_off : mg_bg_teresa1 : mg_bg_teresa1@3
mg_bg_trampoline mg_bg_trampoline_hard : =@512 : =@13
mg_bg_yuka : mg_bg_yukidama@512 : mg_bg_yukidama@8
mg_bg_menu_1 : mg_bg_menu1 : =
mg_bg_menu2_l_mario mg_bg_menu2_l_luigi mg_bg_menu2_l_wario
  mg_bg_menu2_l_yoshi : mg_bg_menu2 : mg_bg_menu_2
mg_bg_menu2_r_mario mg_bg_menu2_r_luigi mg_bg_menu2_r_wario
  mg_bg_menu2_r_yoshi : mg_bg_menu2 : mg_bg_menu_2 : pair
player_select_koopa_BG scenario_player_select_course_number_BG game_over_BG
  : = : =
upr_touch_to_select : game_over_BG : game_over_BG
framework_gameover framework_initialize framework_no_save framework_option
  framework_page framework_save framework_select framework_select_pause
  btm_framework_play_mode_select btm_game_over_BG
  battle_btm_framework_play_mode_select battle_framework_course_select
  battle_framework_gamestart battle_framework_linking_error
  battle_framework_option battle_framework_waiting
  battle_framework_waiting_middle : touch_select_4bit : touch_select_4bit
touch_area_modeAB touch_area_modeC
  : touch_select_4bit : touch_select_4bit : two
upr_play_modeA_select upr_play_modeB_select upr_play_modeC_select
  : upr_play_mode_select : upr_play_mode_select
op_bg_cl01 op_bg_cl02 : op_bg_cl01 : op_bg_cl
battle_course_player_select_results_BG battle_btm_results_wins
  battle_btm_results_loses battle_player_select_BG1 battle_player_select_BG2
  : touch_select_4bit battle_course_player_select_results_BG2@384
    battle_course_player_select_results_BG@768
  : touch_select_4bit battle_course_player_select_results_BG@7
battle_upr_2vs_winner battle_upr_2vs_winner_translucent battle_upr_3vs_winner
  battle_upr_3vs_winner_translucent battle_upr_4vs_winner
  battle_upr_4vs_winner_translucent
  : battle_upr_results_BG : battle_upr_results_BG
staff_roll_cake_dark1 : staff_roll_cake_4bit : staff_roll_cake_4bit
staff_roll_cake_bright staff_roll_cake_dark2
  : staff_roll_cake_8bit : staff_roll_cake_8bit
boot_logo boot_notice : boot_logo : boot_logo@14
download_failed wireless_failed : wireless : wireless
"""

# Tile sets that no screen or sprite list settles: palettes, as above.
# Every other one goes with the palette of its own name.
SHEETS = """
mg_common msg_* ov004_buttons : mg_common
mg_teresa_ten : mg_teresa
mg_smart_ball_lay00 mg_smart_ball_lay01 : mg_smart_ball
mg_option : mg_option
ed_star : staff_roll_cake_doll
battle_upr_course_player_selsect : battle_upr_course_player_select
battle_btm_results : battle_btm_results
battle_cmn_icon : battle_cmn_icon
mario_3Dfont mario_3Dfont_16_16 : mario_3Dfont
"""

# Screens nothing loads, and for which no tile set in the image makes sense.
LEFT_OVER = re.compile(r"^(nintendo_logo|mg_bg_smart_ball_lay\d+_\d_00)$")

EIGHT_BIT = re.compile(r"_8bit$|^ed_star$")
REGIONS = re.compile(r"(_US_PAL|_PAL|_EUR|_EU|_U|_P)$")
FOLDERS = {"ENG": "E", "FRA": "F", "GER": "G", "ITA": "I", "SPA": "S"}
GRAPHICS = re.compile(r"_(ncg|ncl|nsc|icg|icl|isc)\.bin$")


def split_name(path):
    """(kind, name without decoration, languages) of a graphics file."""
    base = path.split("/")[-1]
    match = GRAPHICS.search(base)
    if not match:
        return "", base, ""
    name = base[:match.start()]
    if name.startswith("d_2d_"):
        name = name[5:]
    language = "".join(v for k, v in FOLDERS.items() if "/%s/" % k in path)
    found = re.search(r"_([EFGIS]|FGIS)$", name)
    if found:
        name, language = name[:found.start()], found[1]
    return match[1], REGIONS.sub("", name), language


def parse_table(text):
    """{name: [fields]} of the tables above; a field is [(name, number)]."""
    out = {}
    entries = re.split(r"\n(?=\S)", text.strip())
    for entry in entries:
        fields = [part.split() for part in entry.split(":")]
        for name in fields[0]:
            row = []
            for field in fields[1:]:
                row.append([(name if n == "=" else n, int(at or 0))
                            for n, _, at in (f.partition("@")
                                             for f in field)])
            out[name] = row
    return out


SCREENS = parse_table(SCREENS)
SHEETS = parse_table(SHEETS)


class Stock:
    """All 2D files of a release, unpacked, and how to find them."""

    def __init__(self, files):
        self.files = files                          # {path: contents}
        self.index = collections.defaultdict(dict)  # (kind, name): language
        for path in sorted(files):
            kind, name, languages = split_name(path)
            for language in languages or [""]:
                # Several releases have a copy under data/ of a file that is
                # also in an archive; the first one stands for both.
                self.index[kind, name].setdefault(language, path)

    def find(self, kind, name, language=""):
        choice = self.index.get((kind, name), {})
        for key in (language, "", "E"):
            if key in choice:
                return choice[key]
        return next(iter(choice.values()), None)

    def languages(self, kind, name):
        return set(self.index.get((kind, name), {}))

    def colours(self, palettes, language, used=None):
        """256 colours from [(palette name, row)]."""
        table = [(0, 0, 0)] * 256
        for name, row in palettes:
            path = self.find("ncl", name, language)
            if path is None:
                raise FormatError("no palette " + name)
            part = palette(self.files[path])[:256 - row * 16]
            table[row * 16:row * 16 + len(part)] = part
            if used is not None:
                used.append("%s@%d" % (path, row))
        return table[:256]

    def tile_set(self, sets, language, bits, used=None):
        """1024 tiles, None where nothing is loaded."""
        table = [None] * 1024
        for name, first in sets:
            path = self.find("ncg", name, language)
            if path is None:
                raise FormatError("no tiles " + name)
            part = tiles(self.files[path], bits)[:1024 - first]
            table[first:first + len(part)] = part
            if used is not None:
                used.append("%s@%d" % (path, first))
        return table


def bit_depth(name):
    return 8 if EIGHT_BIT.search(name) else 4


# -- jobs ------------------------------------------------------------------

STOCK = None            # shared with the worker processes
OUT = ""
TILE_ROWS = {}          # {tile set path: ({tile: palette row}, palettes)}


def target(path, tail=""):
    """Output file for an input path: without data/ and .bin."""
    stem = re.sub(r"\.bin$", "", re.sub(r"^data/", "", path))
    return stem + tail + ".png"


def do_palette(path):
    name = "palettes/" + target(path)
    swatch(palette(STOCK.files[path]), os.path.join(OUT, name))
    return [{"file": name, "from": [path]}]


def do_screen(path):
    """One picture per language the screen or its tiles exist in."""
    _, name, own = split_name(path)
    if LEFT_OVER.match(name):
        entries, width, height = screen_layout(STOCK.files[path])
        result = {"file": "screens/" + target(path)[:-4] + ".txt",
                  "from": [path], "note": "its tiles are not in the image"}
        full = os.path.join(OUT, result["file"])
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            for y in range(height):
                f.write(" ".join("%04x" % e for e in entries[
                    y * width:(y + 1) * width]) + "\n")
        return [result]
    if name not in SCREENS:
        raise FormatError("no rule for the tiles of this screen")
    sets, palettes, *layout = SCREENS[name]
    layout = layout[0][0][0] if layout else ""
    others = set().union(*(STOCK.languages("ncg", n) for n, _ in sets))
    if own:
        wanted = [k for k in own if k in others] or [own]
    else:
        wanted = [k for k in others if not k
                  or STOCK.index["nsc", name].get(k, path) == path]
    data = STOCK.files[path]
    bits = bit_depth(sets[0][0])
    if layout == "two":
        pictures = [(screen_layout(data[i:i + 2048]), "_%d" % (i // 2048))
                    for i in range(0, len(data), 2048)]
    elif layout == "pair":
        pictures = [(side_by_side(struct.unpack("<2048H", data)), "")]
    else:
        pictures = [(screen_layout(data), "")]
    results = []
    for language in sorted(wanted):
        used = []
        table = STOCK.tile_set(sets, language, bits, used)
        colours = STOCK.colours(palettes, language, used)
        for (entries, width, height), tail in pictures:
            image, rows, _ = compose(entries, width, height,
                                     [t or bytes(64) for t in table], bits)
            # The last 8 of 32 rows are below the edge of the display.
            shown = entries[:width * 24] if height == 32 else entries
            absent = sum(table[e & 0x3FF] is None for e in shown)
            if language and language != own:
                tail += "_" + language
            result = {"file": "screens/" + target(path, tail),
                      "from": [path] + used}
            if absent:
                result["entries without tiles"] = absent
            if absent == len(shown):
                raise FormatError("none of the tiles is there")
            image.save(os.path.join(OUT, result["file"]), colours)
            results.append(result)
    return results


def screen_rows(stock):
    """TILE_ROWS as far as the screens tell it."""
    out = {}
    for (kind, name), choice in stock.index.items():
        if kind != "nsc" or name not in SCREENS:
            continue
        sets, palettes = SCREENS[name][:2]
        for path in set(choice.values()):
            data = stock.files[path]
            entries = struct.unpack("<%dH" % (len(data) // 2), data)
            for set_name, first in sets:
                for source in stock.index["ncg", set_name].values():
                    count = len(stock.files[source]) // 32
                    rows, _ = out.setdefault(source, ({}, palettes))
                    for entry in entries:
                        number = (entry & 0x3FF) - first
                        if 0 <= number < count:
                            rows.setdefault(number, entry >> 12)
    return out


def sheet_palettes(name):
    if name in SHEETS:
        return SHEETS[name][0]
    if name.startswith("msg_"):
        return SHEETS["msg_*"][0]
    return [(name, 0)]


def do_tiles(path):
    kind, name, language = split_name(path)
    data = STOCK.files[path]
    if kind == "icg":
        colours = path.replace("_icg.bin", "_icl.bin")
        colours = palette(STOCK.files[colours]) if colours in STOCK.files \
            else [(i, i, i) for i in range(256)]
        result = {"file": "tiles/" + target(path), "from": [path]}
        sheet(tiles(data, 8), 32).save(os.path.join(OUT, result["file"]),
                                       colours)
        return [result]
    bits = bit_depth(name)
    rows, palettes = TILE_ROWS.get(path, ({}, None))
    used = [path]
    colours = STOCK.colours(palettes or sheet_palettes(name), language, used)
    known = collections.Counter(rows.values())
    usual = known.most_common(1)[0][0] if known else 0
    if bits == 8:
        rows, usual = {}, 0
    parts = tiles(data, bits)
    results = [{"file": "tiles/" + target(path), "from": used, "bits": bits}]
    if len(parts) * 32 != len(data) * 8 // bits:
        results[0]["bytes left over"] = len(data) % (bits * 8)
    sheet(parts, 32, rows, usual).save(
        os.path.join(OUT, results[0]["file"]), colours)
    if name.startswith("thum_"):
        # The picture on a mini-game's button: the left 6 x 9 tiles. The
        # palette has a second row for the selected button.
        for row, tail in ((0, "_picture"), (1, "_picture_selected")):
            image = Canvas(48, 72)
            for i, tile in enumerate(parts):
                if i % 32 < 6:
                    image.put(i % 32 * 8, i // 32 * 8, tile, row * 16)
            results.append({"file": "tiles/" + target(path, tail),
                            "from": used})
            image.save(os.path.join(OUT, results[-1]["file"]), colours)
    return results


def do_minimap(path):
    """Map screens use the tiles and palette of their stage: 8 bits."""
    stem = re.sub(r"(_\d+)?_isc\.bin$", "", path)
    source, colours = stem + "_icg.bin", stem + "_icl.bin"
    for needed in (source, colours):
        if needed not in STOCK.files:
            raise FormatError("needs " + needed)
    entries, width, height = screen_layout(STOCK.files[path])
    image, _, missing = compose(entries, width, height,
                                tiles(STOCK.files[source], 8), 8)
    result = {"file": "minimaps/" + target(path),
              "from": [path, source, colours]}
    if missing:
        result["entries without tiles"] = missing
    image.save(os.path.join(OUT, result["file"]),
               palette(STOCK.files[colours]))
    return [result]


# -- sprites of the programs -------------------------------------------------

# What the loading code puts into the video memory of the sprites:
# setup: tile sets : palettes, as in SCREENS.
SETUPS = """
hud_upper : cmn_icon upr_icon@256 : cmn_icon upr_icon@9
hud_lower : cmn_icon btm_icon@256 : cmn_icon btm_icon@9
battle_upper : battle_cmn_icon battle_upr_icon@256
  : battle_cmn_icon battle_upr_icon@9
battle_lower : battle_cmn_icon battle_btm_icon@256
  : battle_cmn_icon battle_btm_icon@9
player_select : scenario_player_select : scenario_player_select
battle_course_select_lower : battle_btm_course_player_select@64
  : battle_btm_course_player_select
battle_course_select_upper : battle_upr_course_player_select
  : battle_upr_course_player_select
battle_results_upper : battle_upr_results : battle_upr_results
battle_results_lower : battle_btm_results : battle_btm_results
credits : staff_roll_cake_doll : staff_roll_cake_doll
credits_end : staff_roll_end : staff_roll_end
clouds : op_obj_cl : op_obj_cl
game_over : game_over : game_over
loading : loading : loading
signal : signal : signal
common : ov004_buttons@256 mg_common@512 : mg_common mg_common@8
menu : mg_menu_touch : mg_menu_touch
"""
SETUPS = parse_table(SETUPS)

# The setups each program can have. Where there are several, the outline of
# the sprite decides.
PROGRAM_SETUPS = {
    "arm9": ["hud_upper", "hud_lower", "battle_upper", "battle_lower",
             "loading", "signal"],
    "ov001": ["hud_lower", "hud_upper", "player_select"],
    "ov002": ["hud_upper", "hud_lower", "battle_upper", "battle_lower",
              "player_select", "battle_course_select_lower",
              "battle_course_select_upper", "battle_results_upper",
              "battle_results_lower", "credits", "credits_end", "clouds"],
    "ov003": ["game_over"],
    "ov004": ["common"],
    "ov005": ["menu"],
}


def find_sprites(stock, parts, table, language=""):
    """[(program, sheet name, tile sets, palettes, [(address, list, how)])].
    `language` is the one whose tiles the outlines are compared with."""
    groups = collections.defaultdict(list)
    setup = {}
    for program, names in PROGRAM_SETUPS.items():
        edges = {}
        for name in names:
            sets, palettes = SETUPS[name]
            if all(stock.find("ncg", n) for n, _ in sets):
                edges[name] = tile_edges(stock.tile_set(sets, language, 4))
        if program not in parts or not edges:
            continue
        for address, (found, _) in sprite_lists(parts[program],
                                                parts.values()).items():
            name = min(edges, key=lambda n: seam(found, edges[n]))
            setup[program, name] = SETUPS[name]
            groups[program, name].append(
                (address, found, "outline" if len(edges) > 1 else "code"))
    games = parts.get("ov006")
    if games and stock.find("ncg", "mg_common"):
        names = sorted({n for k, n in stock.index if k == "ncg"
                        and n.startswith("mg_") and not n.startswith(
                            ("mg_bg_", "mg_option", "mg_common", "mg_menu"))})
        edges, common = {}, tiles(
            stock.files[stock.find("ncg", "mg_common", language)], 4)
        for name in names:
            own = tiles(stock.files[stock.find("ncg", name, language)], 4)[:512]
            edges[name] = tile_edges(own + [None] * (512 - len(own)) + common)
        owners = sheet_owners(games, table)
        for address, (found, _) in sprite_lists(games,
                                                parts.values()).items():
            if all(p.tile >= 512 for p in found):
                choice, how = ["mg_common"], "tile numbers"
            else:
                choice = sorted(owners(address) & set(names))
                how = "code" if len(choice) == 1 else \
                    "code and outline" if choice else "outline"
            name = min(choice or names,
                       key=lambda n: seam(found, edges.get(n, [])))
            sets = [(name, 0)] if name != "mg_common" else []
            key = "ov006", name
            setup[key] = (sets + [("mg_common", 512)],
                          (sheet_palettes(name) if sets else [])
                          + [("mg_common", 8)])
            groups[key].append((address, found, how))
    return [(*key, *setup[key], items) for key, items in groups.items()]


def do_sprites(program, name, sets, palettes, items, first=""):
    """Every sprite alone in the language `first`, and for each language an
    overview of all of them."""
    languages = set().union(*(STOCK.languages("ncg", n) for n, _ in sets))
    results = []
    for language in sorted(languages, key=lambda k: (k != first, k != "", k != "E", k)):
        used = []
        table = STOCK.tile_set(sets, language, 4, used)
        colours = STOCK.colours(palettes, language, used)
        x = y = line = 0
        placed = []
        for address, parts, how in items:
            image, _, missing = draw_parts(parts, table)
            if not any(image.pixels):
                continue
            if x + image.width > 512 and x:
                x, y, line = 0, y + line + 4, 0
            placed.append((x, y, image, address, how, missing))
            x += image.width + 4
            line = max(line, image.height)
        if not placed:
            break
        overview = Canvas(max(p[0] + p[2].width for p in placed),
                          max(p[1] + p[2].height for p in placed))
        entries = []
        for x, y, image, address, how, missing in placed:
            for row in range(image.height):
                at = (y + row) * overview.width + x
                overview.pixels[at:at + image.width] = \
                    image.pixels[row * image.width:(row + 1) * image.width]
            entries.append({"address": "0x%x" % address, "x": x, "y": y,
                            "assigned by": how})
            if missing:
                entries[-1]["tiles missing"] = missing
            if not results:
                image.save(os.path.join(OUT, "sprites", program, name,
                                        "%07x.png" % address), colours)
        result = {"file": "sprites/%s_%s%s.png" % (
            program, name, "_" + language if language else ""),
            "from": used, "sprites": entries}
        if len(placed) < len(items):
            result["empty lists"] = len(items) - len(placed)
        overview.save(os.path.join(OUT, result["file"]), colours)
        results.append(result)
    return results or [{"program": program, "sheet": name,
                        "empty lists": len(items)}]


# -- graphics inside the programs --------------------------------------------

# Data of ARM9 without a name of its own; found by the one picture that is
# the same everywhere, the wireless signal icon (0x540 bytes unpacked).
SIGNAL_SIZE = 0x540
# CRC-32 of the palette of the pause screen in overlay 4, that of the option
# screen is behind it.
PAUSE_COLOURS = 0x28627E65
LANGUAGES = ("E", "F", "G", "I", "S")


def packed_streams(module, smallest=0x200):
    """[(offset, contents, offset behind it)] of the packed graphics in a
    program."""
    out, at, data = [], 0, module.data
    while at + 4 < len(data):
        if data[at] == 0x10:
            size = struct.unpack_from("<I", data, at)[0] >> 8
            if smallest <= size <= 0x10000 and size % 32 == 0:
                try:
                    plain, end = expand(data, at)
                except (lz77.Lz77Error, IndexError):
                    plain = b""
                if len(set(plain)) > 2 and end - at < size:
                    out.append((at, plain, end))
                    at = end + 3 & ~3
                    continue
        at += 4
    return out


def expand(data, at):
    """(contents, offset behind it) of the packed stream at data[at]."""
    plain = lz77.expand_stream(data, at)
    pos, done = at + 4, 0
    while done < len(plain):
        flags = data[pos]
        pos += 1
        for bit in (0x80, 0x40, 0x20, 0x10, 8, 4, 2, 1):
            if done >= len(plain):
                break
            if flags & bit:
                done += (data[pos] >> 4) + 3
                pos += 2
            else:
                done += 1
                pos += 1
    return plain, pos


def program_files(parts, files):
    """{invented path: contents} of the graphics in ARM9 and overlay 4."""
    out = {}
    arm9 = parts["arm9"]
    streams = packed_streams(arm9)
    anchor = [i for i, (_, plain, _) in enumerate(streams)
              if len(plain) == SIGNAL_SIZE]
    if len(anchor) != 1 or anchor[0] < 3:
        raise FormatError("the graphics in ARM9 are not where they should be")
    where = anchor[0]
    first, packed = streams[where][0], streams[where][2]
    behind = packed + 3 & ~3

    def raw(at, size):
        return arm9.data[at:at + size]

    notice, logo, picture = streams[where - 3:where]
    out["arm9/boot_logo_ncl.bin"] = raw(notice[0] - 0x90, 0x40)
    out["arm9/boot_notice_nsc.bin"] = notice[1]
    out["arm9/boot_logo_nsc.bin"] = logo[1]
    out["arm9/boot_logo_ncg.bin"] = picture[1]
    out["arm9/wireless_ncl.bin"] = raw(first - 0x60, 0x40)
    out["arm9/loading_ncl.bin"] = raw(first - 0x20, 0x20)
    out["arm9/signal_ncg.bin"] = streams[where][1]
    out["arm9/signal_ncl.bin"] = raw(behind, 0x20)
    rest = streams[where + 1:]
    count = len(rest) // 4
    if len(rest) % 4 or count not in (1, 5):
        raise FormatError("%d packed graphics behind the signal icon"
                          % len(rest))
    for i, (_, plain, _) in enumerate(rest):
        name = ("wireless%s_ncg", "wireless_failed%s_nsc", "loading%s_ncg",
                "download_failed%s_nsc")[i // count]
        tail = "_" + LANGUAGES[i % count] if count > 1 else ""
        out["arm9/" + name % tail + ".bin"] = plain

    games = parts.get("ov004")
    if games and any("MG/" in path for path in files):
        at = next((i for i in range(0, len(games.data) - 0x120, 4)
                   if zlib.crc32(games.data[i:i + 0xA0]) == PAUSE_COLOURS),
                  None)
        if at is None:
            raise FormatError("no palette for the mini-game options")
        out["ov004/ov004_pause_ncl.bin"] = games.data[at:at + 0xA0]
        out["ov004/mg_option_ncl.bin"] = games.data[at + 0xA0:at + 0x120]
        streams = packed_streams(games)
        buttons = [s for s in streams if len(s[1]) == 0x2000]
        for i, (_, plain, _) in enumerate(buttons):
            tail = "_" + LANGUAGES[i] if len(buttons) > 1 else ""
            out["ov004/ov004_buttons%s_ncg.bin" % tail] = plain
        for at, plain, _ in streams:
            if len(plain) in (0x800, 0x1000):
                out["ov004/msg_%07x_ncg.bin" % (games.base + at)] = plain
    return out


# Files of the authoring tool that were linked into the program whole.
AUTHORING = re.compile(rb"NC(CG|CL|SC|OB)\xff\xfe")


def authoring_file(data, at=0):
    """(kind, {section: contents}) of such a file."""
    if not AUTHORING.match(data, at):
        raise FormatError("not a file of the authoring tool")
    size, header, count = struct.unpack_from("<IHH", data, at + 8)
    pos, sections = at + header, {}
    for _ in range(count):
        name, length = struct.unpack_from("<4sI", data, pos)
        sections[name.decode("ascii")] = data[pos + 8:pos + length]
        pos += length
    if pos - at != size:
        raise FormatError("sections do not add up to the file")
    return data[at:at + 4].decode("ascii"), sections


def authored_tiles(sections):
    """(width, height, bits, tiles, palette row per tile)"""
    width, height, deep = struct.unpack_from("<3I", sections["CHAR"])
    bits = 8 if deep else 4
    parts = tiles(sections["CHAR"][12:], bits)
    if len(parts) != width * height:
        raise FormatError("tile set of the wrong size")
    return width, height, bits, parts, sections["ATTR"][8:]


def authored_cells(sections):
    """[[Part]] of a cell file."""
    data, at, cells = sections["CELL"], 4, []
    for _ in range(struct.unpack_from("<I", data)[0]):
        count, = struct.unpack_from("<I", data, at)
        at += 4
        cell = []
        for _ in range(count):
            x, y, shape, size, row, tile = struct.unpack_from(
                "<hh8xBBxBI", data, at)
            width, height = SIZES[shape][size]
            cell.append(Part(x, y, width, height, tile, row, False, False,
                             False))
            at += 20
        cells.append(cell)
    if at != len(data):
        raise FormatError("cells do not add up to their section")
    return cells


def link_name(sections):
    """File name in the LINK section, without folder and ending."""
    link = sections["LINK"].split(b"\0")[0].decode("shift_jis", "replace")
    return link.split("\\")[-1].split(".")[0]


def do_authoring(base, data):
    """The title screen and file menu: tile sets, palettes, screens and cells
    in overlay 7, and the tile sets of the other languages."""
    found = collections.defaultdict(list)
    for match in AUTHORING.finditer(data):
        kind, sections = authoring_file(data, match.start())
        found[kind].append((base + match.start(), sections))
    colours = []
    results = []

    def save(image, table, kind, address, tail=""):
        name = "authored/%s_%07x%s.png" % (kind, address, tail)
        image.save(os.path.join(OUT, name), table)
        results.append({"file": name, "address": "0x%x" % address})
        return results[-1]

    for address, sections in found["NCCL"]:
        table = palette(sections["PALT"][8:])
        colours.append(table)
        name = "authored/palette_%07x.png" % address
        swatch(table, os.path.join(OUT, name))
        results.append({"file": name, "address": "0x%x" % address})
    # In every release the program holds the same row of files: palettes for
    # the menus, four times of day of the castle, the title; tile sets for
    # the title's and the menu's sprites, the title and the castle.
    if len(colours) < 6 or len(found["NCCG"]) != 4:
        raise FormatError("unexpected set of files in overlay 7")
    sets = {}
    for (address, sections), name, tables in zip(
            found["NCCG"], ("title_demo", "file_menu", "title_demo_main",
                            "castle00"),
            (colours[:1], colours[:1], colours[5:6], colours[1:5])):
        width, _, bits, parts, rows = authored_tiles(sections)
        sets[name] = parts, bits, tables
        for i, table in enumerate(tables):
            image = sheet(parts, width, None if bits == 8 else
                          dict(enumerate(rows)))
            save(image, table, "tiles", address,
                 "_%d" % i if len(tables) > 1 else "")["name"] = name
    variants = {name: {"": sets[name][0]} for name in sets}
    for path in sorted(STOCK.files):
        match = re.search(r"DSMT/EUR/(title_demo|file_menu)_(.)_ncg\.bin$", path)
        if not match:
            continue
        _, sections = authoring_file(STOCK.files[path])
        width, _, bits, parts, rows = authored_tiles(sections)
        variants[match[1]][match[2]] = parts
        name = "authored/" + target(path)
        sheet(parts, width, dict(enumerate(rows))).save(
            os.path.join(OUT, name), colours[0])
        results.append({"file": name, "from": [path]})
    for address, sections in found["NCSC"]:
        width, height = struct.unpack_from("<2I", sections["SCRN"])
        entries = struct.unpack_from("<%dH" % (width * height),
                                     sections["SCRN"], 16)
        name, language = link_name(sections), ""
        if name.endswith("_K"):         # Korean, in the place of Spanish
            name, language = name[:-2], "S"
        if name in sets:
            parts, bits, tables = sets[name]
        elif STOCK.find("ncg", name, language):
            parts = tiles(STOCK.files[STOCK.find("ncg", name, language)], 4)
            bits, tables = 4, [STOCK.colours([(name, 0)], "")]
        else:
            raise FormatError("screen for unknown tiles " + name)
        for i, table in enumerate(tables):
            image, _, missing = compose(entries, width, height, parts, bits)
            result = save(image, table, "screen", address,
                          "_%d" % i if len(tables) > 1 else "")
            result["tiles"] = name
            if missing:
                result["entries without tiles"] = missing
    for address, sections in found["NCOB"]:
        link = link_name(sections)
        name = REGIONS.sub("", re.sub(r"_[FGIKS]$", "", link))
        if name in variants:
            choices, table = variants[name], colours[0]
        else:
            source = STOCK.find("ncg", name)
            if source is None:
                raise FormatError("cells for unknown tiles " + link)
            choices = {"": tiles(STOCK.files[source], 4)}
            table = STOCK.colours([("cmn_icon", 0), (name, 9)], "")
        for language, parts in sorted(choices.items()):
            images = [draw_parts(cell, parts) for cell in
                      authored_cells(sections) if cell]
            x, where = 0, []
            for image, _, _ in images:
                where.append(x)
                x += image.width + 4
            board = Canvas(x, max(i.height for i, _, _ in images))
            for left, (image, _, _) in zip(where, images):
                for row in range(image.height):
                    at = row * board.width + left
                    board.pixels[at:at + image.width] = image.pixels[
                        row * image.width:(row + 1) * image.width]
            result = save(board, table, "cells", address,
                          "_" + language if language else "")
            result.update({"tiles": link, "x of the cells": where})
    return results


# -- fonts and banner --------------------------------------------------------

# One bit per pixel, 32 bytes per character: two halves of 8 x 16.
WIDE_FONTS = {"ASMK": (0x20891E8, 866), "ASMC": (0x208F360, 1411)}
CONTRAST = [(48, 48, 80)] + [(60 + 13 * i,) * 3 for i in range(1, 16)]


def do_font(path):
    """Glyphs apart from each other, on a palette that shows every colour
    number: 8 x 16 or 16 x 16 pixels each, by character code."""
    parts = tiles(STOCK.files[path], 4)
    wide = 2 if "16_16" in path else 1
    across = 32 // wide
    count = len(parts) // (2 * wide)
    size = wide * 8 + 1
    image = Canvas(across * size, (count + across - 1) // across * 17)
    for i in range(count):
        for part in range(2 * wide):
            number = (i // across * 2 + part // wide) * 32 \
                + i % across * wide + part % wide
            image.put(i % across * size + part % wide * 8,
                      i // across * 17 + part // wide * 8, parts[number])
    name = "fonts/" + target(path)
    image.save(os.path.join(OUT, name), CONTRAST)
    return [{"file": name, "from": [path], "glyphs": count}]


def do_wide_font(address, data):
    count = len(data) // 32
    image = Canvas(32 * 17, (count + 31) // 32 * 17)
    for i in range(count):
        for half in range(2):
            for y in range(16):
                byte = data[i * 32 + half * 16 + y]
                at = (i // 32 * 17 + y) * image.width + i % 32 * 17 + half * 8
                image.pixels[at:at + 8] = bytes(
                    byte >> 7 - x & 1 for x in range(8))
    name = "fonts/arm9_%07x.png" % address
    image.save(os.path.join(OUT, name), [(48, 48, 80), (255, 255, 255)])
    return [{"file": name, "address": "0x%x" % address, "glyphs": count}]


DEBUG_FONT = 0x643A6B6D         # CRC-32 of its 0x2000 bytes of tiles


def debug_font(module):
    """{invented path: contents}: the raw 4-bit letters of the debug output,
    their palette (black, white, ...) and the sprite tiles behind it."""
    data, at = module.data, -1
    while True:
        at = data.find(b"\0\0\xFF\x7F", at + 1)
        if at < 0:
            raise FormatError("no debug font in ARM9")
        if at >= 0x2000 and zlib.crc32(data[at - 0x2000:at]) == DEBUG_FONT:
            return {"arm9/debug_font_ncg.bin": data[at - 0x2000:at],
                    "arm9/debug_font_ncl.bin": data[at:at + 0x200],
                    "arm9/debug_cursor_ncg.bin": data[at + 0x200:at + 0x2200],
                    "arm9/debug_cursor_ncl.bin": data[at:at + 0x200]}


def do_banner(banner, version):
    icon = tiles(banner[0x20:0x220], 4)
    image = Canvas(32, 32)
    for i, tile in enumerate(icon):
        image.put(i % 4 * 8, i // 4 * 8, tile)
    image.save(os.path.join(OUT, "banner/icon.png"),
               palette(banner[0x220:0x240]))
    names = ["Japanese", "English", "French", "German", "Italian", "Spanish",
             "Chinese", "Korean"]
    titles = {}
    for i, name in enumerate(names):
        text = banner[0x240 + i * 0x100:0x340 + i * 0x100]
        if len(text) == 0x100 and i < 5 + version:
            titles[name] = text.decode("utf-16le").split("\0")[0]
    with open(os.path.join(OUT, "banner/titles.json"), "w") as f:
        json.dump({"version": version, "titles": titles}, f, indent=1,
                  ensure_ascii=False)
    return [{"file": "banner/icon.png"}, {"file": "banner/titles.json"}]


# -- all together ------------------------------------------------------------

def _unpack(item):
    path, data = item
    return path, unpack(data)


def _run(job):
    name, function, arguments = job
    try:
        return name, function(*arguments), None
    except Exception:
        return name, [], traceback.format_exc()


def plan(rom, files, parts):
    """[(title, function, arguments)] for everything in the image."""
    jobs = []
    for path in sorted(files):
        kind, name, _ = split_name(path)
        if kind in ("ncl", "icl"):
            jobs.append((path, do_palette, (path,)))
        elif kind == "nsc":
            jobs.append((path, do_screen, (path,)))
        elif kind == "isc":
            jobs.append((path, do_minimap, (path,)))
        elif kind == "icg":
            jobs.append((path, do_tiles, (path,)))
        elif kind == "ncg" and not AUTHORING.match(files[path]):
            jobs.append((path, do_tiles, (path,)))
            if "3Dfont" in name:
                jobs.append((path + " (glyphs)", do_font, (path,)))
    title = parts["ov007"]
    jobs.append(("overlay 7", do_authoring, (title.base, title.data)))
    if rom.code in WIDE_FONTS:
        address, count = WIDE_FONTS[rom.code]
        arm9 = parts["arm9"]
        at = address - arm9.base
        jobs.append(("dialog font", do_wide_font,
                     (address, arm9.data[at:at + count * 32])))
    version, = struct.unpack_from("<H", rom.data, rom.banner_offset)
    jobs.append(("banner", do_banner, (rom.data[
        rom.banner_offset:rom.banner_offset + rom.banner_size], version)))
    return jobs


def extract(rom, out, only="", workers=None):
    """Write everything whose name contains `only`. Returns (manifest,
    {name: error})."""
    global STOCK, OUT, TILE_ROWS
    OUT = out
    os.makedirs(out, exist_ok=True)
    errors, manifest = {}, {}
    context = multiprocessing.get_context("fork")
    packed = [(p, d) for p, d in all_files(rom) if GRAPHICS.search(p)]
    with context.Pool(workers) as pool:
        files = dict(pool.map(_unpack, packed, 8))
    parts = modules(rom)
    for finder, arguments in ((program_files, (parts, files)),
                              (debug_font, (parts["arm9"],))):
        try:
            files.update(finder(*arguments))
        except Exception:
            errors[finder.__name__] = traceback.format_exc()
    STOCK = Stock(files)
    TILE_ROWS = screen_rows(STOCK)
    jobs = plan(rom, files, parts)
    # The Korean and Chinese graphics took the place of the Spanish ones.
    first = "S" if rom.code in WIDE_FONTS else ""
    sprites = find_sprites(STOCK, parts, file_table(parts), first)
    for program, name, sets, palettes, items in sprites:
        jobs.append(("sprites of %s, %s" % (program, name), do_sprites,
                     (program, name, sets, palettes, items, first)))
        # The palette row a tile is drawn with, for the sheet of all tiles.
        for _, found, _ in items:
            for part in found:
                for y in range(part.height // 8):
                    for x in range(part.width // 8):
                        number = part.tile + y * 32 + x
                        for tile_set, first in sets:
                            for path in STOCK.index["ncg", tile_set].values():
                                size = len(files[path]) // 32
                                if first <= number < first + size:
                                    TILE_ROWS.setdefault(
                                        path, ({}, palettes))[0].setdefault(
                                            number - first, part.row)
    jobs = [job for job in jobs if only in job[0]]
    with context.Pool(workers) as pool:
        for name, results, error in pool.imap_unordered(_run, jobs, 4):
            if error:
                errors[name] = error
            else:
                manifest[name] = results
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({k: manifest[k] for k in sorted(manifest)}, f, indent=1)
    return manifest, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("rom")
    parser.add_argument("--out", help="default: build/assets/<release>/2d")
    parser.add_argument("--only", default="", metavar="SUBSTRING",
                        help="only sources whose name contains this")
    parser.add_argument("--jobs", type=int, help="worker processes")
    options = parser.parse_args()
    with open(options.rom, "rb") as f:
        data = f.read()
    release = releases.identify(data)
    out = options.out or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "build", "assets", release or "unknown", "2d")
    manifest, errors = extract(ndsrom.Rom(data), out, options.only,
                               options.jobs)
    kinds = collections.Counter(
        result["file"].split("/")[0] for results in manifest.values()
        for result in results if "file" in result)
    drawn = sum(len(result.get("sprites", ())) for name, results in
                manifest.items() for result in results[:1])
    partial = sum("entries without tiles" in result or any(
        "tiles missing" in sprite for sprite in result.get("sprites", ()))
        for results in manifest.values() for result in results)
    for name, error in sorted(errors.items()):
        print("FAILED %s: %s" % (name, error.strip().splitlines()[-1]),
              file=sys.stderr)
    print("%s: %d sources done, %d failed -> %s" % (
        release or "unknown release", len(manifest), len(errors), out))
    print("  pictures: " + ", ".join(
        "%d %s" % (count, kind) for kind, count in sorted(kinds.items()))
        + "; %d sprites on them" % drawn)
    if partial:
        print("  %d pictures use tiles that no file provides "
              "(see manifest.json)" % partial)
    if not manifest:
        print("nothing matches", file=sys.stderr)
    return 1 if errors or not manifest else 0


if __name__ == "__main__":
    sys.exit(main())
