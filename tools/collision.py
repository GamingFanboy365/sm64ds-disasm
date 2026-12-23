#!/usr/bin/env python3
"""Turn the collision files (.kcl) of a ROM into OBJ, JSON and PNG.

usage: collision.py ROM [--out DIR] [--only SUBSTRING]

For every collision file, in the file system and in the archives:

  NAME.obj / .mtl  the triangles in world units, one group per surface number
  NAME.json        header, surface numbers in use, search tree statistics
  NAME.png         map seen from above: hue = surface number, light = height
                   and slope, dark lines = walls

The meaning of a surface number comes from a table next to the code or level
that uses the file.  For the levels tools/levels.py finds that table and its
fields are added to the JSON.  The format is described in
docs/formats-collision.md.
"""

import argparse
import collections
import colorsys
import json
import math
import multiprocessing
import os
import struct
import sys

import levels
import lz77
import ndsrom
import png
import releases

HEADER = struct.Struct("<4I i3i 3I 3I")
HEADER_SIZE = 0x38
LEAF = 0x80000000
UNIT = 64.0          # vertices count 1/64 of a world unit
NORMAL = 1024.0      # normals count 1/1024
LENGTH = 65536.0     # their product, the unit of a prism's length
SNAP_SHARE = 0.01    # corners this share of a triangle's size apart, but
SNAP_MIN = 0.5       # at least and
SNAP_MAX = 16.0      # at most so many world units, are one: see PointPool
MAP_SIZE = 640

Header = collections.namedtuple("Header", (
    "vertices", "normals", "prisms", "tree", "thickness",
    "origin", "masks", "shifts"))
Prism = collections.namedtuple("Prism", (
    "length", "vertex", "face", "edge_a", "edge_b", "edge_c", "surface"))


class CollisionError(ValueError):
    pass


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def minus(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def length(a):
    return math.sqrt(dot(a, a))


class Collision:
    """One unpacked collision file."""

    def __init__(self, data):
        if len(data) < HEADER_SIZE:
            raise CollisionError("too short for a header")
        words = HEADER.unpack_from(data)
        self.data = data
        self.header = h = Header(*words[:5], words[5:8], words[8:11],
                                 words[11:14])
        if not (HEADER_SIZE <= h.vertices <= h.normals <= h.prisms + 16
                <= h.tree <= len(data)):
            raise CollisionError("sections out of order")
        self.vertices = list(struct.iter_unpack(
            "<3i", self._section(h.vertices, h.normals, 12)))
        self.normals = list(struct.iter_unpack(
            "<3h", self._section(h.normals, h.prisms + 16, 6)))
        # Number 0 is never used; its place overlaps the normals.
        self.prisms = [None] + [
            Prism(*p) for p in struct.iter_unpack(
                "<i6H", self._section(h.prisms + 16, h.tree, 16))]
        for number, prism in enumerate(self.prisms):
            if prism is None:
                continue
            if (prism.vertex >= len(self.vertices)
                    or max(prism[2:6]) >= len(self.normals)):
                raise CollisionError("prism %d is out of range" % number)

    def _section(self, start, end, size):
        return self.data[start:start + (end - start) // size * size]

    # -- triangles
    def corners(self, number):
        """The three corners of a prism in world units, exact as the numbers
        allow.  Corner 0 is stored.  The other two lie where the face plane,
        one side plane and the plane `length` away from corner 0 meet; None
        if they do not (a triangle too thin for the normals)."""
        prism = self.prisms[number]
        start = tuple(c / UNIT for c in self.vertices[prism.vertex])
        face, a, b, c = (tuple(v / NORMAL for v in self.normals[i])
                         for i in prism[2:6])
        height = prism.length / LENGTH
        result = [start]
        for side in (cross(a, face), cross(face, b)):
            slope = dot(side, c)
            if abs(slope) < 1e-9:
                return None
            result.append(tuple(p + s * height / slope
                                for p, s in zip(start, side)))
        return result

    def triangles(self):
        """[(prism number, corners, snap distance)], facing like the prism's
        face normal.  Fills self.degenerate with the numbers of prisms that
        enclose no area."""
        points = PointPool()
        stored = [points.add(tuple(c / UNIT for c in v))
                  for v in self.vertices]
        self.degenerate, faces, todo = [], {}, []
        for number in range(1, len(self.prisms)):
            corners = self.corners(number)
            if corners is None:
                self.degenerate.append(number)
                continue
            faces[number] = [stored[self.prisms[number].vertex], None, None]
            size = max(length(minus(corners[n], corners[0])) for n in (1, 2))
            todo += [(size, number, n, corners[n]) for n in (1, 2)]
        # Small triangles are the most exact, so they go first.
        moved = collections.Counter()
        for size, number, n, corner in sorted(todo):
            limit = min(max(size * SNAP_SHARE, SNAP_MIN), SNAP_MAX)
            near, distance = points.nearest(corner, limit, faces[number])
            if near is None:
                near = points.add(corner)
            else:
                moved[number] = max(moved[number], distance)
            faces[number][n] = near
        result = []
        for number, face in faces.items():
            a, b, c = (points.points[i] for i in face)
            if dot(cross(minus(b, a), minus(c, a)),
                   self.normals[self.prisms[number].face]) < 0:
                b, c = c, b
            result.append((number, [a, b, c], moved[number]))
        return result

    # -- search tree
    def grid(self):
        """Number of top cells along x, y, z."""
        shift = self.header.shifts[0]
        return tuple(((~mask & 0xFFFFFFFF) >> shift) + 1
                     for mask in self.header.masks)

    def word(self, address):
        if not 0 <= address <= len(self.data) - 4:
            raise CollisionError("tree leaves the file")
        return struct.unpack_from("<I", self.data, address)[0]

    def leaf(self, address):
        """The prism numbers of a leaf.  The first halfword is not read."""
        found, at = [], address + 2
        while True:
            if at + 2 > len(self.data):
                raise CollisionError("leaf list leaves the file")
            number = struct.unpack_from("<H", self.data, at)[0]
            if not number:
                return found
            if number >= len(self.prisms):
                raise CollisionError("leaf names prism %d" % number)
            found.append(number)
            at += 2

    def walk(self):
        """Yield (depth, list address) of every leaf."""
        x, y, z = self.grid()
        shift = self.header.shifts[0]
        blocks = [(self.header.tree, x * y * z, 0)]
        while blocks:
            block, count, depth = blocks.pop()
            if depth > shift:
                raise CollisionError("tree is too deep")
            for index in range(count):
                value = self.word(block + 4 * index)
                if value & LEAF:
                    yield depth, block + (value & ~LEAF)
                else:
                    blocks.append((block + value, 8, depth + 1))

    def lookup(self, point):
        """Prism numbers the tree offers at a point in world units, or None
        outside the grid; the same steps as the program."""
        h = self.header
        cell = [(int(math.floor(p * UNIT)) - o) >> 6
                for p, o in zip(point, h.origin)]
        if any(c < 0 or c & mask for c, mask in zip(cell, h.masks)):
            return None
        shift, y_shift, z_shift = h.shifts
        x, y, z = cell
        index = (z >> shift) << z_shift | (y >> shift) << y_shift | x >> shift
        block = h.tree
        while True:
            value = self.word(block + 4 * index)
            if value & LEAF:
                return self.leaf(block + (value & ~LEAF))
            block += value
            shift -= 1
            if shift < 0:
                raise CollisionError("tree is too deep")
            index = ((z >> shift & 1) << 2 | (y >> shift & 1) << 1
                     | x >> shift & 1)

    def check_tree(self, triangles):
        """Statistics, and two proofs that file and reader agree: every prism
        is in some leaf, and in the leaf at its own centre."""
        reached, lists, leaves, deepest = set(), {}, 0, 0
        for depth, address in self.walk():
            leaves += 1
            deepest = max(deepest, depth)
            if address not in lists:
                lists[address] = self.leaf(address)
                reached.update(lists[address])
        lost, outside = [], 0
        for number, corners, _moved in triangles:
            centre = [sum(c[i] for c in corners) / 3 for i in range(3)]
            offered = self.lookup(centre)
            if offered is None:
                outside += 1
            elif number not in offered:
                lost.append(number)
        sizes = [len(v) for v in lists.values()]
        return collections.OrderedDict([
            ("top_cells", list(self.grid())),
            ("top_cell_size", 1 << self.header.shifts[0]),
            ("depth", deepest), ("leaves", leaves), ("lists", len(lists)),
            ("longest_list", max(sizes, default=0)),
            ("unreachable", sorted(set(range(1, len(self.prisms))) - reached)),
            ("centre_outside_grid", outside),
            ("missing_at_own_centre", lost)])


class PointPool:
    """Points with a grid to find neighbours.

    Only the first corner of a triangle is stored.  The other two follow from
    normals with ten bits of fraction, so neighbours miss each other by up to
    a hundredth of their size.  Corners that close to a known one share it."""

    def __init__(self):
        self.points = []
        self.cells = collections.defaultdict(list)

    @staticmethod
    def cell(point):
        return tuple(int(c // SNAP_MAX) for c in point)

    def add(self, point):
        self.cells[self.cell(point)].append(len(self.points))
        self.points.append(point)
        return len(self.points) - 1

    def nearest(self, point, limit, but=()):
        """(number, distance) of the closest point nearer than `limit`."""
        best, distance = None, limit
        x, y, z = self.cell(point)
        for i in (x - 1, x, x + 1):
            for j in (y - 1, y, y + 1):
                for k in (z - 1, z, z + 1):
                    for number in self.cells.get((i, j, k), ()):
                        d = length(minus(self.points[number], point))
                        if d < distance and number not in but:
                            best, distance = number, d
        return best, distance


# -- output --------------------------------------------------------------

def surface_color(number):
    """A steady, distinct colour per surface number."""
    return colorsys.hsv_to_rgb((number * 0.381966 + 0.30) % 1.0,
                               0.55 if number % 2 else 0.75, 0.95)


def obj_text(name, collision, triangles):
    lines = ["# %s, world units" % name, "mtllib %s.mtl" % name]
    numbers, faces = {}, collections.defaultdict(list)
    for prism, corners, _moved in triangles:
        face = []
        for corner in corners:
            key = tuple(round(c, 4) for c in corner)
            if key not in numbers:
                numbers[key] = len(numbers) + 1
                lines.append("v %.6g %.6g %.6g" % key)
            face.append(numbers[key])
        faces[collision.prisms[prism].surface].append(face)
    for number in sorted(faces):
        lines.append("g surface_%02d" % number)
        lines.append("usemtl surface_%02d" % number)
        lines += ["f %d %d %d" % tuple(face) for face in faces[number]]
    return "\n".join(lines) + "\n"


def mtl_text(numbers):
    return "".join("newmtl surface_%02d\nKd %.3f %.3f %.3f\n" %
                   ((n,) + surface_color(n)) for n in sorted(numbers))


def draw_map(collision, triangles):
    """(width, height, RGB bytes) looking down the y axis, north = -z up."""
    points = [c for _n, corners, _m in triangles for c in corners]
    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]
    span = max(high[0] - low[0], high[2] - low[2], 1e-3)
    scale = (MAP_SIZE - 5) / span
    width = int((high[0] - low[0]) * scale) + 5
    height = int((high[2] - low[2]) * scale) + 5
    tall = max(high[1] - low[1], 1e-3)
    pixels = bytearray(b"\x18\x1a\x20" * (width * height))
    depth = [-1e30] * (width * height)
    walls = []
    for number, corners, _moved in triangles:
        prism = collision.prisms[number]
        up = collision.normals[prism.face][1] / NORMAL
        flat = [((c[0] - low[0]) * scale + 2, (c[2] - low[2]) * scale + 2,
                 c[1]) for c in corners]
        if up < 0.05:
            if up > -0.05:
                walls.append(flat)
            continue
        base = surface_color(prism.surface)
        fill_triangle(pixels, depth, width, height, flat, base,
                      0.45 + 0.55 * up, low[1], tall)
    for flat in walls:
        for a, b in ((0, 1), (1, 2), (2, 0)):
            draw_line(pixels, width, height, flat[a], flat[b])
    return width, height, bytes(pixels)


def fill_triangle(pixels, depth, width, height, flat, color, light, low,
                  tall):
    (x0, y0, h0), (x1, y1, h1), (x2, y2, h2) = flat
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if abs(area) < 1e-9:
        return
    # height over the map as a plane: h = h0 + gx * (x - x0) + gy * (y - y0)
    gx = ((h1 - h0) * (y2 - y0) - (h2 - h0) * (y1 - y0)) / area
    gy = ((h2 - h0) * (x1 - x0) - (h1 - h0) * (x2 - x0)) / area
    edges = ((x0, y0, x1, y1), (x1, y1, x2, y2), (x2, y2, x0, y0))
    first = max(int(math.ceil(min(y0, y1, y2) - 0.5)), 0)
    last = min(int(math.floor(max(y0, y1, y2) - 0.5)), height - 1)
    for row in range(first, last + 1):
        y = row + 0.5
        cuts = [ax + (y - ay) * (bx - ax) / (by - ay)
                for ax, ay, bx, by in edges if (ay <= y) != (by <= y)]
        if len(cuts) < 2:
            continue
        left = max(int(math.ceil(min(cuts) - 0.5)), 0)
        right = min(int(math.floor(max(cuts) - 0.5)), width - 1)
        h = h0 + gx * (left + 0.5 - x0) + gy * (y - y0)
        at = row * width + left
        for _ in range(left, right + 1):
            if h > depth[at]:
                depth[at] = h
                shade = 255 * light * (0.45 + 0.55 * (h - low) / tall)
                shade = min(max(shade, 0), 255)
                pixels[3 * at] = int(color[0] * shade)
                pixels[3 * at + 1] = int(color[1] * shade)
                pixels[3 * at + 2] = int(color[2] * shade)
            h += gx
            at += 1


def draw_line(pixels, width, height, a, b):
    steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) + 1
    for n in range(steps + 1):
        x = int(a[0] + (b[0] - a[0]) * n / steps)
        y = int(a[1] + (b[1] - a[1]) * n / steps)
        if 0 <= x < width and 0 <= y < height:
            at = 3 * (y * width + x)
            for i in range(3):
                pixels[at + i] = pixels[at + i] * 2 // 5


def describe(collision, triangles, users):
    """The JSON of one file.  `users`: [(level, surface records)]."""
    h = collision.header
    count, area = collections.Counter(), collections.Counter()
    steep = {}
    for number, corners, _moved in triangles:
        prism = collision.prisms[number]
        count[prism.surface] += 1
        area[prism.surface] += length(cross(
            minus(corners[1], corners[0]), minus(corners[2], corners[0]))) / 2
        up = collision.normals[prism.face][1] / NORMAL
        low, high = steep.get(prism.surface, (2, -2))
        steep[prism.surface] = min(low, up), max(high, up)
    surfaces = []
    for number in sorted(count):
        entry = collections.OrderedDict([
            ("surface", number), ("triangles", count[number]),
            ("area", round(area[number])),
            ("normal_y", [round(v, 3) for v in steep[number]])])
        for level, table in users:
            entry["level_%d" % level] = (table[number] if number < len(table)
                                         else None)
        surfaces.append(entry)
    points = [c for _n, corners, _m in triangles for c in corners]
    return collections.OrderedDict([
        ("thickness", h.thickness / LENGTH),
        ("origin", [c / UNIT for c in h.origin]),
        ("bounds", [[round(f(p[i] for p in points), 3) for i in range(3)]
                    for f in (min, max)] if points else None),
        ("vertices", len(collision.vertices)),
        ("normals", len(collision.normals)),
        ("triangles", len(triangles)),
        ("degenerate", collision.degenerate),
        ("largest_snap", round(max((m for _n, _c, m in triangles),
                                   default=0), 4)),
        ("used_by_levels", [level for level, _table in users]),
        ("surfaces", surfaces),
        ("tree", collision.check_tree(triangles))])


def problems_of(info):
    found = []
    if info["tree"]["unreachable"]:
        found.append("%d triangles in no leaf"
                     % len(info["tree"]["unreachable"]))
    if info["tree"]["missing_at_own_centre"]:
        found.append("%d triangles missing at their own centre"
                     % len(info["tree"]["missing_at_own_centre"]))
    for entry in info["surfaces"]:
        for level in info["used_by_levels"]:
            if entry["level_%d" % level] is None:
                found.append("level %d does not define surface %d"
                             % (level, entry["surface"]))
    return found


def convert(job):
    """Worker: (path, raw file, users, output stem) -> (path, info, error)"""
    path, raw, users, stem = job
    try:
        collision = Collision(lz77.load(raw))
        triangles = collision.triangles()
        info = collections.OrderedDict([("file", path)])
        info.update(describe(collision, triangles, users))
        name = os.path.basename(stem)
        with open(stem + ".obj", "w", encoding="ascii") as f:
            f.write(obj_text(name, collision, triangles))
        with open(stem + ".mtl", "w", encoding="ascii") as f:
            f.write(mtl_text(e["surface"] for e in info["surfaces"]))
        with open(stem + ".json", "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1)
            f.write("\n")
        if triangles:
            png.write(stem + ".png", *draw_map(collision, triangles))
        return path, info, None
    except (ValueError, struct.error, IndexError, OSError) as error:
        return path, None, str(error) or repr(error)


def collision_files(program):
    """[(path, raw data)] of all collision files, also those in archives."""
    rom, found = program.rom, []
    names = program.names
    for number, path in sorted(names.items(), key=lambda item: item[1]):
        if path.endswith(".kcl"):
            found.append((path, rom.file(number)))
        elif path.endswith(".narc"):
            data = lz77.load(rom.file(number))
            files = levels.archive_files(data)
            for index, name in sorted(levels.archive_names(data).items()):
                if name.endswith(".kcl"):
                    found.append(("%s:%s" % (path, name), files[index]))
    return found


def output_stem(out, path):
    """data/a/b.kcl -> out/a/b, x.narc:data/a/b.kcl -> out/x.narc/a/b"""
    parts = []
    for part in path.split(":"):
        part = part[5:] if part.startswith("data/") else part
        parts.append(part)
    stem = os.path.splitext(os.path.join(*parts))[0]
    return os.path.join(out, *[p for p in stem.split("/")
                               if p not in ("", ".", "..")])


def extract(rom_path, out=None, only=None, jobs=None):
    """Convert everything; returns (infos, failures)."""
    with open(rom_path, "rb") as f:
        data = f.read()
    release = releases.identify(data) or "unknown"
    out = out or os.path.join("build", "assets", release, "collision")
    program = levels.Program(ndsrom.Rom(data))
    users = levels.surface_tables(program)
    work = []
    for path, raw in collision_files(program):
        if only and only not in path:
            continue
        stem = output_stem(out, path)
        os.makedirs(os.path.dirname(stem), exist_ok=True)
        work.append((path, raw, users.get(path, []), stem))
    work.sort(key=lambda job: -len(job[1]))
    infos, failures = [], []
    with multiprocessing.Pool(jobs or os.cpu_count()) as pool:
        for path, info, error in pool.imap_unordered(convert, work):
            if error:
                failures.append("%s: %s" % (path, error))
                continue
            infos.append(info)
            failures += ["%s: %s" % (path, p) for p in problems_of(info)]
    infos.sort(key=lambda info: info["file"])
    missing = sorted(set(users) - {i["file"] for i in infos})
    if missing and not only:
        failures += ["%s: used by a level but not converted" % p
                     for p in missing if not any(p in f for f in failures)]
    if infos:
        with open(os.path.join(out, "index.json"), "w") as f:
            json.dump([collections.OrderedDict(
                (k, info[k]) for k in ("file", "triangles", "degenerate",
                                       "thickness", "used_by_levels", "largest_snap"))
                for info in infos], f, indent=1)
            f.write("\n")
    return infos, sorted(failures)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert the collision files of a ROM.")
    parser.add_argument("rom")
    parser.add_argument("--out", help="output directory")
    parser.add_argument("--only", help="only files with this in their path")
    parser.add_argument("--jobs", type=int)
    args = parser.parse_args(argv)
    try:
        infos, failures = extract(args.rom, args.out, args.only, args.jobs)
    except (levels.LevelError, ndsrom.RomError, OSError) as error:
        print("failed: %s" % error, file=sys.stderr)
        return 1
    if not infos and not failures:
        print("no collision file matches", file=sys.stderr)
        return 1
    for failure in failures:
        print("failed: " + failure, file=sys.stderr)
    packed = sum(1 for info in infos if ":" in info["file"])
    print("collision: %d done (%d in the file system, %d in archives, "
          "%d triangles), %d failed" % (
              len(infos), len(infos) - packed, packed,
              sum(info["triangles"] for info in infos), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
