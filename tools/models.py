#!/usr/bin/env python3
"""Extract the 3D files of a cartridge image: models, their textures,
skeletal animations and texture pattern animations.

    python3 tools/models.py ROM [--out DIR] [--only SUBSTRING]
                                [--preview-size N] [--no-preview]

Every .bmd becomes a folder with an OBJ/MTL pair, textures as PNG, model.json
(bones, materials) and preview.png; every .bca and .btp becomes a .json file.
Files inside .narc archives are treated the same way. The formats are
described in docs/formats-3d.md.
"""

import argparse
import json
import math
import multiprocessing
import os
import re
import struct
import sys
import time

import lz77
import ndsrom
import png
import releases
import render

NONE = 0xFFFFFFFF


class FormatError(ValueError):
    pass


class PaletteError(FormatError):
    """A pixel asks for a colour behind the end of its palette."""


def unpack(form, data, at, what="data"):
    size = struct.calcsize("<" + form)
    if at < 0 or at + size > len(data):
        raise FormatError("%s at 0x%x lies outside the file" % (what, at))
    return struct.unpack_from("<" + form, data, at)


def need(condition, text, *args):
    if not condition:
        raise FormatError(text % args)


def name_at(data, at):
    need(0 < at < len(data), "name at 0x%x lies outside the file", at)
    end = data.find(b"\0", at)
    return data[at:end if end >= 0 else len(data)].decode("shift_jis")


# -- archives ---------------------------------------------------------------

def archive(data):
    """[(path, contents)] of a NARC archive."""
    data = lz77.load(data)
    need(data[:4] == b"NARC", "not an archive")
    at, parts = unpack("H", data, 12)[0], {}
    for _ in range(unpack("H", data, 14)[0]):
        kind, size = unpack("4sI", data, at)
        need(size >= 8, "bad archive section")
        parts[kind] = at + 8
        at += size
    need({b"BTAF", b"BTNF", b"GMIF"} <= set(parts), "archive lacks a section")
    fat, names, image = parts[b"BTAF"], parts[b"BTNF"], parts[b"GMIF"]
    count, found = unpack("I", data, fat)[0], []

    def walk(directory, prefix):
        sub, number, _ = unpack("IHH", data, names + 8 * (directory & 0xFFF))
        pos = names + sub
        while data[pos]:
            length = data[pos] & 0x7F
            path = prefix + data[pos + 1:pos + 1 + length].decode("shift_jis")
            folder = data[pos] & 0x80
            pos += 1 + length
            if folder:
                walk(unpack("H", data, pos)[0], path + "/")
                pos += 2
            else:
                need(number < count, "archive file number out of range")
                start, end = unpack("2I", data, fat + 4 + 8 * number)
                need(start <= end <= len(data) - image, "bad archive entry")
                found.append((path, data[image + start:image + end]))
                number += 1

    walk(0xF000, "")
    return found


# -- textures ---------------------------------------------------------------

FORMATS = {1: "a3i5", 2: "palette4", 3: "palette16", 4: "palette256",
           5: "compressed4x4", 6: "a5i3", 7: "direct"}
BITS = {1: 8, 2: 2, 3: 4, 4: 8, 5: 2, 6: 8, 7: 16}


def colours(raw):
    return [png.rgb555(v) for v in struct.unpack("<%dH" % (len(raw) // 2),
                                                 raw[:len(raw) & ~1])]


def _mix(a, b, wa, wb, shift):
    return tuple((x * wa + y * wb) >> shift for x, y in zip(a, b))


def decode_indexed(kind, width, height, data):
    """Palette indexes of a texture in one of the formats 1-4 and 6, and the
    opacity (0-255) of every pixel for formats 1 and 6, else None."""
    count = width * height
    data = data[:count * BITS[kind] // 8]
    if kind == 2:
        return bytes([b >> s & 3 for b in data for s in (0, 2, 4, 6)]), None
    if kind == 3:
        return bytes([v for b in data for v in (b & 15, b >> 4)]), None
    if kind == 4:
        return bytes(data), None
    if kind == 1:
        levels = [((a * 4 + a // 2) * 255 + 15) // 31 for a in range(8)]
        return (bytes([b & 31 for b in data]),
                bytes([levels[b >> 5] for b in data]))
    return (bytes([b & 7 for b in data]),
            bytes([((b >> 3) * 255 + 15) // 31 for b in data]))


def decode_blocks(width, height, data, palette):
    """RGBA tuples of a 4x4-compressed texture. The data holds one word of
    2-bit pixels per block, then one halfword of palette information per
    block."""
    blocks = width * height // 16
    pixels = struct.unpack("<%dI" % blocks, data[:4 * blocks])
    infos = struct.unpack("<%dH" % blocks, data[4 * blocks:6 * blocks])
    out = [None] * (width * height)
    across, clear, cache = width // 4, (0, 0, 0, 0), {}
    for block, (bits, info) in enumerate(zip(pixels, infos)):
        choice = cache.get(info)
        if choice is None:
            base, mode = (info & 0x3FFF) * 2, info >> 14
            wanted = (3, 2, 4, 2)[mode]
            if base + wanted > len(palette):
                # The third colour of mode 0 may be missing if nobody uses it.
                if mode or base + 2 > len(palette) or any(
                        bits >> i & 3 == 2 for i in range(0, 32, 2)):
                    raise PaletteError("block %d reads colour %d of %d" % (
                        block, base + wanted - 1, len(palette)))
                have = palette[base:] + [(0, 0, 0)]
            else:
                have = palette[base:base + wanted]
            a, b = have[0], have[1]
            if mode == 0:
                row = [a, b, have[2], None]
            elif mode == 1:
                row = [a, b, _mix(a, b, 1, 1, 1), None]
            elif mode == 2:
                row = list(have)
            else:
                row = [a, b, _mix(a, b, 5, 3, 3), _mix(a, b, 3, 5, 3)]
            choice = [c + (255,) if c else clear for c in row]
            if base + wanted <= len(palette):
                cache[info] = choice
        at = (block // across) * 4 * width + (block % across) * 4
        for y in range(4):
            out[at:at + 4] = (choice[bits & 3], choice[bits >> 2 & 3],
                              choice[bits >> 4 & 3], choice[bits >> 6 & 3])
            bits >>= 8
            at += width
    return out


class Image:
    """A decoded texture: `rgba` tuples, plus `indexes` and `palette` if every
    pixel is just a palette entry (then `clear` tells if entry 0 is
    transparent)."""

    def __init__(self, width, height, rgba, indexes=None, palette=None,
                 clear=False):
        self.width, self.height, self.rgba = width, height, rgba
        self.indexes, self.palette, self.clear = indexes, palette, clear

    def png(self):
        if self.indexes is not None:
            return png.encode(self.width, self.height, self.indexes,
                              self.palette, [0] if self.clear else None)
        return png.encode(self.width, self.height,
                          b"".join(map(bytes, self.rgba)))

    def unfolded(self, mirror_s, mirror_t):
        """The picture followed by its mirror image, for programs that can
        only repeat a texture."""
        width, height, rows = self.width, self.height, []
        for y in range(height):
            row = self.rgba[y * width:(y + 1) * width]
            rows.append(row + row[::-1] if mirror_s else row)
        if mirror_t:
            rows += rows[::-1]
        return Image(len(rows[0]), len(rows), [p for row in rows for p in row])


def decode_texture(kind, width, height, data, palette, clear=False):
    """data: everything the texture owns; palette: (r, g, b) tuples."""
    need(kind in BITS, "texture format %d is unknown", kind)
    size = width * height * BITS[kind] // 8
    need(len(data) >= size + (size // 2 if kind == 5 else 0),
         "texture data is too short")
    if kind == 7:
        values = struct.unpack("<%dH" % (width * height), data[:size])
        return Image(width, height, [png.rgb555(v) + (255 if v >> 15 else 0,)
                                     for v in values])
    if kind == 5:
        return Image(width, height, decode_blocks(width, height, data, palette))
    indexes, alpha = decode_indexed(kind, width, height, data)
    top = max(indexes)
    if top >= len(palette):
        raise PaletteError("a pixel uses colour %d of %d" % (top, len(palette)))
    if alpha is not None:
        return Image(width, height, [palette[i] + (a,)
                                     for i, a in zip(indexes, alpha)])
    table = [c + (255,) for c in palette[:256]]
    if clear:
        table[0] = table[0][:3] + (0,)
    return Image(width, height, [table[i] for i in indexes], indexes,
                 [c[:3] for c in table], clear)


# -- models -----------------------------------------------------------------

class Texture:
    def __init__(self, data, at):
        name, self.start, self.size, w, h, self.bits = unpack(
            "IIIHHI", data, at, "texture")
        self.name = name_at(data, name)
        self.kind = self.bits >> 26 & 7
        self.width, self.height = 8 << (self.bits >> 20 & 7), \
            8 << (self.bits >> 23 & 7)
        need((w, h) == (self.width, self.height),
             "texture %s states two different sizes", self.name)
        need(self.kind in BITS, "texture %s has format %d", self.name, self.kind)
        need(self.size == w * h * BITS[self.kind] // 8,
             "texture %s has an odd size", self.name)
        self.clear = bool(self.bits >> 29 & 1)
        total = self.size * 3 // 2 if self.kind == 5 else self.size
        need(self.start + total <= len(data), "texture %s is cut off", self.name)
        self.data = data[self.start:self.start + total]
        self.total = total

    def decode(self, palette):
        return decode_texture(self.kind, self.width, self.height, self.data,
                              palette, self.clear)


class Palette:
    def __init__(self, data, at):
        name, start, size, self.unknown = unpack("4I", data, at, "palette")
        self.name, self.start, self.size = name_at(data, name), start, size
        need(start + size <= len(data), "palette %s is cut off", self.name)
        self.colours = colours(data[start:start + size])


# Materials whose diffuse colour in the file is never seen, because the program
# sets another one before it draws. The Goomba: material animation at
# ov084:02125dfc, frame 0.
REPAINTED = {"kuribo_all": 0x7FFF}


class Material:
    def __init__(self, data, at):
        (name, self.texture, self.palette, sx, sy, rotation, _, tx, ty,
         self.texture_bits, self.polygon_bits, self.diffuse_ambient,
         self.specular_emission) = unpack("I2i2iHH2i4I", data, at, "material")
        self.name = name_at(data, name)
        self.diffuse_in_file = png.rgb555(self.diffuse_ambient)
        if self.name in REPAINTED:
            self.diffuse_ambient = (self.diffuse_ambient & ~0x7FFF
                                    | REPAINTED[self.name])
        self.scale = sx / 4096, sy / 4096
        self.rotation = rotation
        self.shift = tx / 4096, ty / 4096

    repeat = property(lambda self: (self.texture_bits >> 16 & 1,
                                    self.texture_bits >> 17 & 1))
    flip = property(lambda self: (self.texture_bits >> 18 & 1,
                                  self.texture_bits >> 19 & 1))
    mapping = property(lambda self: self.texture_bits >> 30)
    alpha = property(lambda self: self.polygon_bits >> 16 & 31)
    lights = property(lambda self: self.polygon_bits & 15)
    show_back = property(lambda self: self.polygon_bits >> 6 & 1)
    show_front = property(lambda self: self.polygon_bits >> 7 & 1)
    diffuse = property(lambda self: png.rgb555(self.diffuse_ambient))
    diffuse_is_vertex_colour = property(lambda self: self.diffuse_ambient >> 15 & 1)
    ambient = property(lambda self: png.rgb555(self.diffuse_ambient >> 16))
    specular = property(lambda self: png.rgb555(self.specular_emission))
    emission = property(lambda self: png.rgb555(self.specular_emission >> 16))

    def wrap(self):
        return tuple("clamp" if not r else "mirror" if f else "repeat"
                     for r, f in zip(self.repeat, self.flip))


class Bone:
    def __init__(self, data, index, at):
        (number, name, self.parent, self.child, self.sibling, pad, sx, sy, sz,
         rx, ry, rz, pad2, tx, ty, tz, pairs, materials, lists, self.flags
         ) = unpack("II4h3i3HH3iIIII", data, at, "bone")
        need(number == index, "bone %d calls itself %d", index, number)
        self.name = name_at(data, name)
        self.scale = sx / 4096, sy / 4096, sz / 4096
        self.rotation = rx, ry, rz
        self.position = tx / 4096, ty / 4096, tz / 4096
        self.pairs = list(zip(unpack("%dB" % pairs, data, materials, "pairs"),
                              unpack("%dB" % pairs, data, lists, "pairs"))) \
            if pairs else []


IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)


def local_matrix(scale, rotation, position):
    """Scale, then turn around x, y, z, then move. Four rows of three; points
    are row vectors in front of the matrix. A full turn is 4096."""
    (sx, cx), (sy, cy), (sz, cz) = (
        (math.sin(a * math.pi / 2048), math.cos(a * math.pi / 2048))
        for a in rotation)
    a, b, c = scale
    return (a * cy * cz, a * cy * sz, -a * sy,
            b * (sx * sy * cz - cx * sz), b * (sx * sy * sz + cx * cz),
            b * sx * cy,
            c * (cx * sy * cz + sx * sz), c * (cx * sy * sz - sx * cz),
            c * cx * cy) + tuple(position)


def multiply(m, n):
    """First m, then n."""
    out = []
    for row in range(4):
        x, y, z = m[3 * row:3 * row + 3]
        for column in range(3):
            v = x * n[column] + y * n[3 + column] + z * n[6 + column]
            out.append(v + n[9 + column] if row == 3 else v)
    return tuple(out)


# Geometry engine commands: number of parameter words.
PARAMETERS = {0x00: 0, 0x10: 1, 0x11: 0, 0x12: 1, 0x13: 1, 0x14: 1, 0x15: 0,
              0x16: 16, 0x17: 12, 0x18: 16, 0x19: 12, 0x1A: 9, 0x1B: 3,
              0x1C: 3, 0x20: 1, 0x21: 1, 0x22: 1, 0x23: 2, 0x24: 1, 0x25: 1,
              0x26: 1, 0x27: 1, 0x28: 1, 0x29: 1, 0x2A: 1, 0x2B: 1, 0x30: 1,
              0x31: 1, 0x32: 1, 0x33: 1, 0x34: 32, 0x40: 1, 0x41: 0, 0x50: 1,
              0x60: 1, 0x70: 3, 0x71: 2, 0x72: 1}


def commands(data):
    """(command, parameter words) of a packed geometry command list: four
    command bytes in a word, then the parameters of those four."""
    need(len(data) % 4 == 0, "command list is no whole number of words")
    words, at = struct.unpack("<%dI" % (len(data) // 4), data), 0
    while at < len(words):
        four = words[at]
        at += 1
        for shift in (0, 8, 16, 24):
            command = four >> shift & 0xFF
            count = PARAMETERS.get(command)
            need(count is not None, "unknown geometry command 0x%02x", command)
            need(at + count <= len(words), "command list is cut off")
            yield command, words[at:at + count]
            at += count


def signed(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


class Vertex:
    """position, texel coordinate, colour (if a command set one) or normal;
    `tint` replaces the material's (diffuse, ambient) if the display list
    changes them; `matrix` is the index of the bone the vertex hangs on."""

    __slots__ = ("position", "texel", "colour", "normal", "tint", "matrix")

    def __init__(self, position, texel, colour, normal, tint, matrix):
        self.position, self.texel, self.colour = position, texel, colour
        self.normal, self.tint, self.matrix = normal, tint, matrix


def run(data, bones, scale):
    """Execute a display list. bones: matrix slot -> (bone index, matrix), or
    None for an unused slot. Returns faces, lists of 3 or 4 vertices that run
    counter-clockwise as seen from the front."""
    faces, strip, kind, count = [], [], None, 0
    x = y = z = 0
    texel, colour, normal, tint = (0.0, 0.0), None, None, None
    bone, matrix = next((b for b in bones if b), (0, IDENTITY))
    factor = scale / 4096
    for command, words in commands(data):
        if command == 0:
            continue
        if command == 0x20:
            colour, normal = png.rgb555(words[0]), None
        elif command == 0x21:
            v = [signed(words[0] >> s, 10) / 512 for s in (0, 10, 20)]
            normal = tuple(v[0] * matrix[i] + v[1] * matrix[3 + i]
                           + v[2] * matrix[6 + i] for i in range(3))
            colour = None
        elif command == 0x22:
            texel = (signed(words[0], 16) / 16, signed(words[0] >> 16, 16) / 16)
        elif 0x23 <= command <= 0x28:
            w = words[0]
            if command == 0x23:
                x, y, z = signed(w, 16), signed(w >> 16, 16), signed(words[1], 16)
            elif command == 0x24:
                x, y, z = (signed(w >> s, 10) << 6 for s in (0, 10, 20))
            elif command == 0x25:
                x, y = signed(w, 16), signed(w >> 16, 16)
            elif command == 0x26:
                x, z = signed(w, 16), signed(w >> 16, 16)
            elif command == 0x27:
                y, z = signed(w, 16), signed(w >> 16, 16)
            else:
                x, y, z = (signed(v + signed(w >> s, 10), 16)
                           for v, s in ((x, 0), (y, 10), (z, 20)))
            need(kind is not None, "vertex outside a primitive")
            m, px, py, pz = matrix, x * factor, y * factor, z * factor
            strip.append(Vertex(
                (px * m[0] + py * m[3] + pz * m[6] + m[9],
                 px * m[1] + py * m[4] + pz * m[7] + m[10],
                 px * m[2] + py * m[5] + pz * m[8] + m[11]),
                texel, colour, normal, tint, bone))
            count += 1
            if kind == 0 and len(strip) == 3 or kind == 1 and len(strip) == 4:
                faces.append(strip)
                strip = []
            elif kind == 2 and count >= 3:
                a, b, c = strip[-3:]
                faces.append([a, b, c] if count & 1 else [b, a, c])
            elif kind == 3 and count >= 4 and not count & 1:
                a, b, c, d = strip[-4:]
                faces.append([a, b, d, c])
        elif command == 0x14:
            slot = words[0] & 31
            need(slot < len(bones) and bones[slot],
                 "display list uses matrix %d, which is not set", slot)
            bone, matrix = bones[slot]
        elif command == 0x30:
            tint = png.rgb555(words[0]), png.rgb555(words[0] >> 16)
            if words[0] >> 15 & 1:
                colour, normal = tint[0], None
        elif command == 0x40:
            need(kind is None or not strip or kind >= 2,
                 "primitive ends in the middle of a face")
            kind, strip, count = words[0] & 3, [], 0
        elif command == 0x41:
            need(not strip or kind >= 2, "primitive ends in the middle of a face")
            kind, strip = None, []
        else:
            raise FormatError("display list uses command 0x%02x" % command)
    return faces


class Model:
    def __init__(self, data, pairs=()):
        """pairs: (texture name, palette name) known from .btp files."""
        self.pairs, self.notes = set(pairs), []
        (scale, bones, bone_at, lists, list_at, textures, texture_at, palettes,
         palette_at, materials, material_at, table_at, blended, blend_at,
         self.resident) = unpack("15I", data, 0, "header")
        need(scale < 16 and 0 < bones < 1024, "not a model header")
        need(blended == 0, "model has %d blended matrices, which no known file "
             "uses", blended)
        self.scale = 1 << scale
        self.bones = [Bone(data, i, bone_at + 64 * i) for i in range(bones)]
        self.textures = [Texture(data, texture_at + 20 * i)
                         for i in range(textures)]
        self.palettes = [Palette(data, palette_at + 16 * i)
                         for i in range(palettes)]
        self.materials = [Material(data, material_at + 48 * i)
                          for i in range(materials)]
        self.lists = []
        for i in range(lists):
            _one, at = unpack("2I", data, list_at + 8 * i, "display list")
            need(_one == 1, "display list %d has %d parts", i, _one)
            slots, slot_at, size, start = unpack("4I", data, at, "display list")
            need(start + size <= len(data), "display list %d is cut off", i)
            ids = unpack("%dB" % slots, data, slot_at, "matrix list")
            table = [None if n == 0xFF else
                     unpack("H", data, table_at + 2 * n, "matrix table")[0]
                     for n in ids]
            for n in table:
                need(n is None or n < bones, "display list %d wants bone %s",
                     i, n)
            self.lists.append((table, data[start:start + size]))
        for m in self.materials:
            need(m.texture < textures and m.palette < palettes,
                 "material %s refers to a missing texture", m.name)
        self._place()

    def _place(self):
        """World matrices of the rest pose."""
        self.world, seen = [None] * len(self.bones), set()
        for i, bone in enumerate(self.bones):
            need(0 <= i + bone.parent <= i, "bone %s comes before its parent",
                 bone.name)
            matrix = local_matrix(bone.scale, bone.rotation, bone.position)
            if bone.parent:
                matrix = multiply(matrix, self.world[i + bone.parent])
            self.world[i] = matrix
        # The game follows the child and sibling links; all must be reached.
        stack = [0]
        while stack:
            i = stack.pop()
            need(0 <= i < len(self.bones) and i not in seen, "bad bone links")
            seen.add(i)
            bone = self.bones[i]
            if bone.child:
                need(self.bones[i + bone.child].parent == -bone.child,
                     "bone %s disagrees with its child", bone.name)
                stack.append(i + bone.child)
            if bone.sibling:
                stack.append(i + bone.sibling)
        self.unlinked = [b.name for i, b in enumerate(self.bones)
                         if i not in seen]

    def facing(self, index, camera):
        """Matrix of a bone that always turns its front to the camera; its
        own turn within the picture stays, its scale does not count."""
        m = self.world[index]
        x, y, _ = camera.view(m[3:6])           # the bone's y axis on screen
        if math.hypot(x, y) <= 1 / 32:
            y, x, _ = camera.view(m[0:3])
            x = -x
        size = math.hypot(x, y) or 1.0
        x, y = x / size, y / size
        r, u = camera.right, camera.up
        return (tuple(y * a - x * b for a, b in zip(r, u))
                + tuple(x * a + y * b for a, b in zip(r, u))
                + camera.towards + tuple(m[9:12]))

    def draws(self, camera=None):
        """[(bone, material index, faces)] in drawing order. With a camera,
        the parts that face the camera are turned to it."""
        out = []
        for bone in self.bones:
            for material, number in bone.pairs:
                need(material < len(self.materials) and number < len(self.lists),
                     "bone %s draws something that is not there", bone.name)
                slots, data = self.lists[number]
                turn = camera is not None and bone.flags & 1
                out.append((bone, material, run(data, [
                    None if n is None else
                    (n, self.facing(n, camera) if turn else self.world[n])
                    for n in slots], self.scale)))
        return out

    def palettes_of(self, texture):
        """Indexes of the palettes a texture is shown with (-1: it has none)
        and how they were found."""
        used = sorted({m.palette for m in self.materials
                       if m.texture == texture})
        if used:
            return used, "material"
        t = self.textures[texture]
        if t.kind == 7:
            return [-1], "format"
        named = {p.name: i for i, p in enumerate(self.palettes)}
        used = sorted(i for name, i in named.items() if (t.name, name)
                      in self.pairs)
        if used:
            return used, "animation"
        for name in (t.name, t.name + "_pl"):
            if name in named:
                return [named[name]], "name"
        fits = []
        for i, palette in enumerate(self.palettes):
            try:
                t.decode(palette.colours)
                fits.append(i)
            except PaletteError:
                pass
        return fits, "guess"

    def image(self, texture, palette):
        """Decode a texture. The game puts each palette into video memory
        right below the one before it, so a pixel that asks for a colour
        behind the end of its palette gets one of the previous palettes."""
        t = self.textures[texture]
        if palette < 0:
            return t.decode([])
        try:
            return t.decode(self.palettes[palette].colours)
        except PaletteError as error:
            self.notes.append("texture %s with palette %s: %s" % (
                t.name, self.palettes[palette].name, error))
        memory = []
        for p in self.palettes[palette::-1]:
            if len(p.colours) > 4:              # tiny ones live elsewhere
                memory += p.colours + [(0, 0, 0)] * (-len(p.colours) % 8)
        return t.decode(memory + [(0, 0, 0)] * 0x8000)


# -- texture coordinates and colours ----------------------------------------

def texture_transform(material, texture):
    """Function from a vertex and its normal to a texel coordinate."""
    width, height = texture.width, texture.height
    if material.mapping == 1:
        # Same matrix as the game builds: scale, turn about the middle, move.
        (ss, st), (ts, tt) = material.scale, material.shift
        angle = material.rotation * math.pi / 2048
        sin, cos = math.sin(angle), math.cos(angle)
        a, b = ss * cos, -st * sin * height / width
        c, d = ss * sin * width / height, st * cos
        e = width * ((ss - ss * sin - ss * cos) / 2 - ss * ts)
        f = height * ((st * sin - st * cos - st) / 2 + 1 + st * tt)
        return lambda texel, normal: (texel[0] * a + texel[1] * c + e,
                                      texel[0] * b + texel[1] * d + f)
    if material.mapping == 2:
        # Reflection map: the normal, as seen by the camera, picks the texel.
        s, t = material.shift
        return lambda texel, normal: (
            s + (normal[0] if normal else 0) * width / 2,
            t - (normal[1] if normal else 0) * height / 2)
    return lambda texel, normal: texel


LIGHT = (0.15, 0.55, 0.82)       # right, up and towards the viewer


def shade(material, vertex, camera):
    """(r, g, b) of a vertex. The light is ours, not the game's: it shines
    over the shoulder of the viewer."""
    if vertex.colour is not None:
        return vertex.colour
    if vertex.normal is None:
        return material.diffuse if material.diffuse_is_vertex_colour \
            else (255, 255, 255)
    if not material.lights:
        return material.emission
    n = camera.view(vertex.normal)
    size = math.sqrt(sum(v * v for v in n)) or 1.0
    diffuse, ambient = vertex.tint or (material.diffuse, material.ambient)
    k = max(0.0, sum(a * b for a, b in zip(n, LIGHT)) / size)
    return tuple(min(255, int(e + a + d * k)) for e, a, d in
                 zip(material.emission, ambient, diffuse))


# -- output -----------------------------------------------------------------

def safe(name):
    return re.sub(r"[^0-9A-Za-z._-]", "_", name) or "unnamed"


def unique(names):
    """File names for a list of names, told apart where they collide."""
    taken, out = set(), []
    for name in names:
        base = safe(name)
        pick, n = base, 1
        while pick.lower() in taken:
            n += 1
            pick = "%s_%d" % (base, n)
        taken.add(pick.lower())
        out.append(pick)
    return out


def number(value):
    text = "%.5f" % value
    return text.rstrip("0").rstrip(".") if "." in text else text


def write_bytes(path, data):
    with open(path, "wb") as f:
        f.write(data)


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json_text(value) + "\n")


def json_text(value, indent=0):
    """JSON with lists of plain values kept on one line."""
    pad = "  " * (indent + 1)
    flat = json.dumps(value, ensure_ascii=False)
    if len(flat) < 90 and flat.count("{") < 2 and "[" not in flat:
        return flat
    if isinstance(value, dict) and value:
        return "{\n%s\n%s}" % (",\n".join(
            pad + json.dumps(k, ensure_ascii=False) + ": "
            + json_text(v, indent + 1) for k, v in value.items()), pad[2:])
    if isinstance(value, (list, tuple)) and any(
            isinstance(v, (dict, list, tuple)) for v in value):
        return "[\n%s\n%s]" % (",\n".join(
            pad + json_text(v, indent + 1) for v in value), pad[2:])
    return flat


def describe(model):
    texture = [t.name for t in model.textures]
    palette = [p.name for p in model.palettes]
    choice = [model.palettes_of(i) for i in range(len(texture))]
    return {
        "scale": model.scale,
        "bones": [{
            "name": b.name,
            "parent": i + b.parent if b.parent else None,
            "scale": b.scale,
            "rotation": [a & 0xFFF for a in b.rotation],
            "position": b.position,
            "flags": b.flags,
            "faces_camera": bool(b.flags & 1),
            "draws": [{"material": model.materials[m].name, "display_list": d}
                      for m, d in b.pairs],
        } for i, b in enumerate(model.bones)],
        "materials": [{
            "name": m.name,
            "texture": texture[m.texture] if m.texture >= 0 else None,
            "palette": palette[m.palette] if m.palette >= 0 else None,
            "texture_mapping": ("none", "coordinate", "normal", "vertex"
                                )[m.mapping],
            "texture_scale": m.scale, "texture_rotation": m.rotation,
            "texture_shift": m.shift,
            "wrap": m.wrap(), "alpha": m.alpha, "lights": m.lights,
            "polygon_bits": m.polygon_bits,
            "show_front": bool(m.show_front), "show_back": bool(m.show_back),
            "diffuse": m.diffuse, "diffuse_in_file": m.diffuse_in_file,
            "ambient": m.ambient,
            "specular": m.specular, "emission": m.emission,
            "diffuse_is_vertex_colour": bool(m.diffuse_is_vertex_colour),
        } for m in model.materials],
        "textures": [{
            "name": t.name, "format": FORMATS[t.kind], "width": t.width,
            "height": t.height, "entry_0_is_clear": t.clear,
            "palettes": [palette[p] for p in choice[i][0] if p >= 0],
            "palettes_known_from": choice[i][1],
        } for i, t in enumerate(model.textures)],
        "palettes": [{"name": p.name, "colours": len(p.colours)}
                     for p in model.palettes],
        "notes": model.notes,
    }


def export_model(data, folder, stem, preview=0, pairs=()):
    """Write everything about a model to `folder`."""
    model = Model(data, pairs)
    os.makedirs(folder, exist_ok=True)
    images, files = {}, {}
    names = unique(t.name for t in model.textures)
    for i, texture in enumerate(model.textures):
        choice, _ = model.palettes_of(i)
        need(choice, "no palette fits texture %s", texture.name)
        for p in choice:
            images[i, p] = image = model.image(i, p)
            files[i, p] = "textures/%s.png" % (
                names[i] if len(choice) == 1 else
                names[i] + "." + safe(model.palettes[p].name))
            path = os.path.join(folder, files[i, p])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_bytes(path, image.png())
    draws = model.draws()
    _write_mtl(model, folder, stem, images, files)
    _write_obj(model, draws, folder, stem)
    write_json(os.path.join(folder, "model.json"), describe(model))
    if preview:
        camera, triangles = look(model, draws, images)
        write_bytes(os.path.join(folder, "preview.png"),
                    render.picture(triangles, preview, camera))
    return model


NECK = "face_1"


def heads_for(path, paths):
    """The four playable characters come as a body without a head and several
    heads, so that caps can come and go. Paths of the heads for a body."""
    match = re.fullmatch(r"(.*/)?(\w+)_model\.bmd", path)
    if not match:
        return []
    start = (match.group(1) or "") + match.group(2) + "_head"
    return sorted(p for p in paths if p.startswith(start) and p.endswith(".bmd"))


def dress(model, usual):
    """Give the materials the textures an animation would start with."""
    textures = {t.name: i for i, t in enumerate(model.textures)}
    palettes = {p.name: i for i, p in enumerate(model.palettes)}
    for m in model.materials:
        if m.texture >= 0:
            texture, palette = usual.get(
                (m.name, model.textures[m.texture].name), (None, None))
            if texture in textures and palette in palettes:
                m.texture, m.palette = textures[texture], palettes[palette]


def assembled(body, head, preview):
    """Picture of a body with a head on its neck bone, None without one."""
    necks = [i for i, b in enumerate(body.bones) if b.name == NECK and not b.pairs]
    if not necks:
        return None
    head.world = [multiply(m, body.world[necks[0]]) for m in head.world]
    triangles = []
    for model in (body, head):
        images = {}
        for m in model.materials:
            if m.texture >= 0:
                images[m.texture, m.palette] = model.image(m.texture, m.palette)
        triangles += scene(model, model.draws(CAMERAS[0]), images, CAMERAS[0])
    return render.picture(triangles, preview, CAMERAS[0])


def _write_mtl(model, folder, stem, images, files):
    lines = ["# materials of %s" % stem]
    names = unique(m.name for m in model.materials)
    for name, m in zip(names, model.materials):
        lines += ["", "newmtl " + name,
                  "Ka %s %s %s" % tuple(number(c / 255) for c in m.ambient),
                  "Kd %s %s %s" % tuple(number(c / 255) for c in m.diffuse),
                  "Ks %s %s %s" % tuple(number(c / 255) for c in m.specular),
                  "Ke %s %s %s" % tuple(number(c / 255) for c in m.emission),
                  "d " + number((m.alpha or 31) / 31)]
        if m.texture < 0:
            continue
        key, wrap = (m.texture, m.palette), m.wrap()
        path = files[key]
        flips = [w == "mirror" for w in wrap]
        if any(flips):
            # MTL cannot mirror: point at an unfolded copy of the texture.
            path = path[:-4] + ".mirror_%s.png" % (
                "s" * flips[0] + "t" * flips[1])
            if path not in files.values():
                files[key + tuple(flips)] = path
                write_bytes(os.path.join(folder, path),
                            images[key].unfolded(*flips).png())
        if "clamp" in wrap and wrap != ("clamp", "clamp"):
            lines.append("# clamps in %s only, which MTL cannot say"
                         % "st"[wrap.index("clamp")])
        option = "-clamp on " if wrap == ("clamp", "clamp") else ""
        lines.append("map_Kd %s%s" % (option, path))
        if any(p[3] < 255 for p in images[key].rgba):
            lines.append("map_d %s-imfchan m %s" % (option, path))
    with open(os.path.join(folder, stem + ".mtl"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _write_obj(model, draws, folder, stem):
    lines = ["# %s, rest pose" % stem, "mtllib %s.mtl" % stem]
    points, texels, normals = {}, {}, {}
    names = unique(m.name for m in model.materials)

    def index(table, kind, key):
        if key not in table:
            table[key] = len(table) + 1
            lines.append(kind + " " + key)
        return table[key]

    for turn, (bone, number_, faces) in enumerate(draws):
        material = model.materials[number_]
        texture = model.textures[material.texture] \
            if material.texture >= 0 else None
        if texture:
            change = texture_transform(material, texture)
            wrap = material.wrap()
            across = texture.width * (2 if wrap[0] == "mirror" else 1)
            down = texture.height * (2 if wrap[1] == "mirror" else 1)
        body = ["g %s.%d" % (safe(bone.name), turn), "usemtl " + names[number_]]
        for face in faces:
            corners = []
            for v in face:
                p = " ".join(map(number, v.position))
                if v.colour is not None:
                    p += " " + " ".join(number(c / 255) for c in v.colour)
                text = str(index(points, "v", p))
                if texture:
                    s, t = change(v.texel, v.normal)
                    text += "/%d" % index(texels, "vt", "%s %s" % (
                        number(s / across), number(1 - t / down)))
                if v.normal is not None:
                    text += ("/" if texture else "//") + str(index(
                        normals, "vn", " ".join(map(number, v.normal))))
                corners.append(text)
            body.append("f " + " ".join(corners))
        lines += body
    with open(os.path.join(folder, stem + ".obj"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


CAMERAS = [render.Camera(yaw, 25) for yaw in (30, -60, 120, 210)]


def look(model, draws, images):
    """(camera, triangles) of the usual view, or of a view from another side
    if the model hardly shows anything there: some have no back."""
    turning = any(b.flags & 1 for b in model.bones)
    views = []
    for camera in CAMERAS:
        triangles = scene(model, model.draws(camera) if turning else draws,
                          images, camera)
        area = render.visible_area(triangles, camera)
        if not views:
            usual, first = (camera, triangles), area
        views.append((area, len(views), camera, triangles))
        if turning:
            break
    best = max(views, key=lambda v: (v[0], -v[1]))
    return usual if first * 4 >= best[0] else best[2:]


def scene(model, draws, images, camera):
    """The triangles of a model, ready for the rasterizer."""
    surfaces, out = {}, []
    for bone, index, faces in draws:
        material = model.materials[index]
        texture = model.textures[material.texture] \
            if material.texture >= 0 else None
        if index not in surfaces:
            alpha = (material.alpha or 31) * 255 // 31
            args = dict(alpha=alpha, front=bool(material.show_front),
                        back=bool(material.show_back))
            if texture:
                image = images[material.texture, material.palette]
                args.update(width=texture.width, height=texture.height,
                            texels=image.rgba, wrap_s=material.wrap()[0],
                            wrap_t=material.wrap()[1],
                            blend=texture.kind in (1, 6))
            surfaces[index] = render.Surface(**args)
        surface = surfaces[index]
        change = texture_transform(material, texture) if texture else None
        for face in faces:
            corners = []
            for v in face:
                texel = (0.0, 0.0)
                if texture:
                    normal = camera.view(v.normal) if v.normal else None
                    texel = change(v.texel, normal)
                corners.append((v.position, texel, shade(material, v, camera)))
            out.append((surface, corners[:3]))
            if len(corners) == 4:
                out.append((surface, [corners[0], corners[2], corners[3]]))
    return out


# -- skeletal animation -----------------------------------------------------

def keys_needed(frames, shift):
    """How many keys a moving value has that is stored every 1 << shift
    frames: one per step up to the last full step, then one per frame."""
    if not shift:
        return frames
    last = (frames - 1) >> shift
    return last + (frames - 1 - (last << shift)) + 1


def sample(curve, frame, frames, angle=False):
    """Value of a curve at a frame, by the rule of the game."""
    keys, shift = curve["keys"], curve["shift"]
    if not curve["moves"]:
        return keys[0]
    last = (frames - 1) >> shift << shift
    if frame >= last:
        return keys[(frame >> shift) + frame - last]
    a, b = keys[frame >> shift], keys[(frame >> shift) + 1]
    step = 1 << shift
    if angle and abs(b - a) >= 2048:         # go the short way round
        if b > a:
            a += 4096
        else:
            b += 4096
    k = frame % step
    value = (a * (step - k) + b * k) / step
    return value % 4096 if angle else value


def parse_bca(data):
    bones, frames, unknown, *starts, table = unpack("HHIIIII", data, 0, "header")
    need(bones and frames, "animation without bones or frames")
    need(24 <= starts[0] <= starts[1] <= starts[2] <= len(data)
         and table + 36 * bones <= len(data), "bad animation header")
    out = []
    for bone in range(bones):
        record, still = {}, True
        for part, label in enumerate(("scale", "rotation", "position")):
            record[label] = {}
            for axis in range(3):
                shift, moves, first = unpack(
                    "BBH", data, table + 36 * bone + 12 * part + 4 * axis)
                need(shift < 3 and moves < 2, "bad animation curve")
                still = still and (part > 0 or not moves and not first)
                count = keys_needed(frames, shift) if moves else 1
                if part == 1:
                    keys = [v & 0xFFF for v in unpack(
                        "%dH" % count, data, starts[1] + 2 * first, "keys")]
                else:
                    keys = [v / 4096 for v in unpack(
                        "%di" % count, data, starts[part] + 4 * first, "keys")]
                record[label]["xyz"[axis]] = {
                    "moves": bool(moves), "shift": shift, "keys": keys}
        if still and any(c["keys"] != [1.0] for c in record["scale"].values()):
            # The game takes three first entries for "no scale" (0x020435E0).
            record["scale_ignored"] = True
        out.append(record)
    return {"frames": frames, "unknown_4": unknown, "bones": out}


# -- texture pattern animation ----------------------------------------------

def parse_btp(data):
    (frames, textures, texture_at, palettes, _, palette_at, starts, texture_ids,
     palette_ids, tracks, _, track_at) = unpack(
         "HHIHHIIIIHHI", data, 0, "header")
    names = []
    for count, at in ((textures, texture_at), (palettes, palette_at)):
        names.append([name_at(data, unpack("HHI", data, at + 8 * i)[2])
                      for i in range(count)])
    need(frames and tracks, "pattern animation without frames or materials")
    out = []
    for i in range(tracks):
        _, _, name, count, first = unpack("HHIHH", data, track_at + 12 * i)
        need(count, "pattern track without keys")
        keys = []
        for j in range(first, first + count):
            start = unpack("H", data, starts + 2 * j)[0]
            texture = unpack("H", data, texture_ids + 2 * j)[0]
            palette = unpack("H", data, palette_ids + 2 * j)[0] \
                if palettes else 0xFFFF
            need(texture < textures, "pattern key without a texture")
            need(palette < palettes or palette == 0xFFFF,
                 "pattern key without a palette")
            keys.append({"frame": start, "texture": names[0][texture],
                         "palette": None if palette == 0xFFFF
                         else names[1][palette]})
        need(keys[0]["frame"] == 0 and all(
            a["frame"] < b["frame"] for a, b in zip(keys, keys[1:])),
            "pattern keys are out of order")
        out.append({"material": name_at(data, name), "keys": keys})
    return {"frames": frames, "textures": names[0], "palettes": names[1],
            "materials": out}


# -- the whole cartridge ----------------------------------------------------

KINDS = "bmd", "bca", "btp"


def listing(rom):
    """[(kind, path, file id, number inside the archive or None)] and the
    archives that could not be read."""
    out, broken = [], []
    for index, path in sorted(rom.names().items()):
        kind = path.rsplit(".", 1)[-1].lower()
        if kind in KINDS:
            out.append((kind, path, index, None))
        elif kind == "narc":
            try:
                members = archive(rom.file(index))
            except (ValueError, IndexError) as error:
                broken.append((kind, path, str(error)))
                continue
            for number_, (name, _) in enumerate(members):
                kind = name.rsplit(".", 1)[-1].lower()
                if kind in KINDS:
                    out.append((kind, path + "/" + name, index, number_))
    return out, broken


def pattern_pairs(jobs, read):
    """(texture name, palette name) of every pattern animation."""
    pairs = set()
    for kind, _, index, member in jobs:
        if kind != "btp":
            continue
        try:
            for track in parse_btp(read(index, member))["materials"]:
                pairs |= {(k["texture"], k["palette"]) for k in track["keys"]}
        except (ValueError, IndexError, struct.error):
            pass                        # reported when the file is converted
    return pairs


def usual_textures(tracks):
    """{(material, texture): (texture, palette)} for textures that pattern
    animations only ever change to: what they start from instead. Luigi's
    capped head is stored with the see-through texture, for one."""
    out, first = {}, set()
    for track in tracks:
        name, keys = track["material"], track["keys"]
        if keys:
            first.add((name, keys[0]["texture"]))
            for key in keys[1:]:
                out.setdefault((name, key["texture"]),
                               (keys[0]["texture"], keys[0]["palette"]))
    return {key: start for key, start in out.items() if key not in first}


class Worker:
    """Per-process state; set up once, then called for every job."""

    rom = options = None
    archives = {}
    tracks = None                       # of all pattern animations
    places = {}                         # path of a model -> file id, member

    @classmethod
    def start(cls, path, options):
        with open(path, "rb") as f:
            cls.rom = ndsrom.Rom(f.read())
        cls.options, cls.archives, cls.tracks = options, {}, None
        cls.places = {name: (index, member) for kind, name, index, member
                      in listing(cls.rom)[0] if kind == "bmd"}

    @classmethod
    def read(cls, index, member):
        data = cls.rom.file(index)
        if member is not None:
            if index not in cls.archives:
                cls.archives[index] = archive(data)
            data = cls.archives[index][member][1]
        return lz77.load(data)

    @classmethod
    def usual(cls):
        if cls.tracks is None:
            cls.tracks = []
            for kind, _, index, member in listing(cls.rom)[0]:
                if kind == "btp":
                    try:
                        cls.tracks += parse_btp(cls.read(index, member))["materials"]
                    except (ValueError, IndexError, struct.error):
                        pass            # reported when the file is converted
        return usual_textures(cls.tracks)

    @classmethod
    def run(cls, job):
        kind, path, index, member = job
        try:
            notes = cls.convert(kind, path, cls.read(index, member))
        except Exception as error:      # reported in the summary, never lost
            return kind, path, "%s: %s" % (type(error).__name__, error), []
        return kind, path, None, notes

    @classmethod
    def convert(cls, kind, path, data):
        out, preview, pairs = cls.options
        target = os.path.join(out, *map(safe, path.split("/")))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if kind == "bmd":
            stem = os.path.splitext(os.path.basename(target))[0]
            folder = os.path.splitext(target)[0]
            model = export_model(data, folder, stem, preview, pairs)
            for head in heads_for(path, cls.places) if preview else ():
                top = Model(cls.read(*cls.places[head]), pairs)
                dress(top, cls.usual())
                image = assembled(model, top, preview)
                if image:
                    name = os.path.splitext(os.path.basename(head))[0]
                    write_bytes(os.path.join(folder, "with_%s.png" % safe(name)),
                                image)
            return model.notes
        parse = parse_bca if kind == "bca" else parse_btp
        write_json(target + ".json", parse(data))
        return []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("rom")
    parser.add_argument("--out", help="default: build/assets/<release>/models")
    parser.add_argument("--only", default="", metavar="SUBSTRING",
                        help="only files whose path contains this")
    parser.add_argument("--preview-size", type=int, default=256, metavar="N")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    options = parser.parse_args(argv)
    if not 1 <= options.preview_size <= 4096:
        parser.error("preview size must be between 1 and 4096")
    began = time.time()
    try:
        with open(options.rom, "rb") as f:
            data = f.read()
        rom = ndsrom.Rom(data)
    except (OSError, ValueError, struct.error) as error:
        print("cannot read %s: %s" % (options.rom, error), file=sys.stderr)
        return 2
    release = releases.identify(data) or "unknown"
    out = options.out or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "build", "assets", release, "models")
    jobs, failed = listing(rom)
    Worker.rom, Worker.archives = rom, {}
    pairs = pattern_pairs(jobs, Worker.read)
    jobs = [job for job in jobs if options.only in job[1]]
    failed = [(k, p, e) for k, p, e in failed if options.only in p]
    if not jobs and not failed:
        print("no model or animation file matches", file=sys.stderr)
        return 2
    # Large files first, so that no process is left alone with one at the end.
    jobs.sort(key=lambda job: (job[0] != "bmd", -len(rom.file(job[2]))))
    start = options.rom, (
        out, 0 if options.no_preview else options.preview_size, pairs)
    done = dict.fromkeys(KINDS, 0)
    if options.jobs > 1 and len(jobs) > 1:
        with multiprocessing.Pool(options.jobs, Worker.start, start) as pool:
            results = list(pool.imap_unordered(Worker.run, jobs, 1))
    else:
        Worker.start(*start)
        results = [Worker.run(job) for job in jobs]
    for kind, path, error, notes in sorted(results, key=lambda r: r[1]):
        if error:
            failed.append((kind, path, error))
        else:
            done[kind] += 1
        for note in notes:
            print("note: %s: %s" % (path, note))
    for kind, path, error in sorted(failed, key=lambda f: f[1]):
        print("FAILED %s: %s" % (path, error), file=sys.stderr)
    print("%s: %s, %d failed, in %.0f s, written to %s" % (
        release, ", ".join("%d .%s" % (done[k], k) for k in KINDS),
        len(failed), time.time() - began, out))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
