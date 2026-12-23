#!/usr/bin/env python3
"""Turn the particle archives of a ROM into JSON and PNG.

usage: particles.py ROM [--out DIR]

An archive holds the settings of numbered effects (smoke, stars, splashes) and
the textures they use. One is a file; the one with the effects of the levels
lies inside the main program. For each:

  NAME/effects.json    all settings of every effect, in words
  NAME/textures/*.png  the textures
  NAME/sheet.png       all textures side by side, in the order of their numbers;
                       those the game mirrors are complete here

The format is described in docs/formats-particles.md.
"""

import argparse
import json
import os
import struct
import sys

import graphics2d
import lz77
import models
import ndsrom
import png
import releases

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAGIC = b" APS"
SHAPES = ("point", "sphere", "circle", "evenly round a circle",
          "inside a sphere", "inside a circle")
DRAWING = ("facing the camera", "stretched along its way", "free in space")
AXES = ("first axis", "second axis", "third axis", "direction of the effect")
MOVES = ((24, "acceleration", 8), (25, "shaking", 8), (26, "attraction", 16),
         (27, "turning", 4), (28, "plane", 8), (29, "pulling", 16))


class FormatError(ValueError):
    pass


def bits(value, first, count=1):
    return value >> first & (1 << count) - 1


def pick(names, number):
    return names[number] if number < len(names) else number


def fixed(value):
    """Lengths and factors have 12 bits behind the point."""
    return round(value / 4096, 5)


def rgb(value):
    return "#%02x%02x%02x" % png.rgb555(value)


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, form):
        size = struct.calcsize("<" + form)
        if self.at + size > len(self.data):
            raise FormatError("the archive ends too early")
        values = struct.unpack_from("<" + form, self.data, self.at)
        self.at += size
        return values


def effect(reader):
    (flags, amount, radius, dx, dy, dz, colour, outward, along, size, width,
     unknown_22, turn_low, turn_high, duration, life, size_spread, life_spread,
     speed_spread, unknown_2f, interval, opacity, drag, texture, cycle,
     unknown_35, unknown_36, repeat) = reader.take("I2i3hH3ihH2h2H8B4B")
    out = {
        "flags": "%08x" % flags,
        "starts": pick(SHAPES, bits(flags, 0, 4)),
        "drawn": pick(DRAWING, bits(flags, 4, 2)),
        "circle around": pick(AXES, bits(flags, 6, 2)),
        "follows the emitter": bool(bits(flags, 15)),
        "particles each time": fixed(amount),
        "frames between": interval,
        "duration": duration or "endless",
        "life": life,
        "life spread": life_spread,
        "radius": fixed(radius),
        "direction": [fixed(dx), fixed(dy), fixed(dz)],
        "speed outwards": fixed(outward),
        "speed along the direction": fixed(along),
        "speed spread": speed_spread,
        "speed kept each frame": round((drag + 0x180) / 0x200, 4),
        "size": fixed(size),
        "size spread": size_spread,
        "width to height": fixed(width),
        "random angle": bool(bits(flags, 13)),
        "turning speed": [turn_low, turn_high] if bits(flags, 12) else None,
        "colour": rgb(colour),
        "opacity": opacity,
        "texture": texture,
        "times the texture": [1 << (repeat & 3), 1 << (repeat >> 2 & 3)],
        "frames of a cycle": cycle,
        "unknown": {"22": unknown_22, "2f": unknown_2f, "35": unknown_35,
                    "36": unknown_36, "37": repeat >> 4},
    }
    if bits(flags, 8):
        a, b, c, grown, shrinks, loop, more = reader.take("3h2B2H")
        out["scale"] = {"first": fixed(a), "middle": fixed(b), "last": fixed(c),
                        "until": grown, "from": shrinks, "cycle": loop & 1,
                        "unknown": [loop >> 1, more]}
    if bits(flags, 9):
        a, b, first, middle, last, spare, loop, more = reader.take("2H4B2H")
        out["colours"] = {"first": rgb(a), "last": rgb(b), "until": first,
                          "main": middle, "from": last,
                          "one of the three at random": loop & 1,
                          "cycle": loop >> 1 & 1, "blend": loop >> 2 & 1,
                          "unknown": [spare, loop >> 3, more]}
    if bits(flags, 10):
        levels, spread, until, start, more = reader.take("2H2BH")
        out["opacities"] = {"first": bits(levels, 0, 5),
                            "middle": bits(levels, 5, 5),
                            "last": bits(levels, 10, 5),
                            "spread": spread & 0xFF, "cycle": spread >> 8 & 1,
                            "until": until, "from": start,
                            "unknown": [levels >> 15, spread >> 9, more]}
    if bits(flags, 11):
        *numbers, how = reader.take("8BI")
        out["textures"] = {"numbers": numbers[:how & 0xFF],
                           "time of each": how >> 8 & 0xFF,
                           "one at random": how >> 16 & 1,
                           "cycle": how >> 17 & 1, "unknown": how >> 18}
    if bits(flags, 16):
        (how, speed, scale, life, share, size, colour, count, start, every,
         texture, repeat, *more) = reader.take("H2hH2BH4B4B")
        out["children"] = {
            "moved by the forces": bool(how & 1), "scaled": bool(how & 2),
            "fade": bool(how & 4),
            "angle": pick(("none", "of the parent", "and turning of the parent"),
                          bits(how, 3, 2)),
            "follow the emitter": bool(how & 0x20),
            "colour": rgb(colour) if how & 0x40 else None,
            "drawn": pick(DRAWING, bits(how, 7, 2)),
            "random speed": fixed(speed), "last scale": fixed(scale),
            "life": life, "share of the speed": round((share + 1) / 256, 4),
            "share of the size": round((size + 1) / 64, 4), "number": count,
            "after this part of the life": round((start + 1) / 256, 4),
            "frames between": every, "texture": texture,
            "times the texture": [1 << (repeat & 3), 1 << (repeat >> 2 & 3)],
            "unknown": [how >> 9, repeat >> 4] + more}
    for bit, name, length in MOVES:
        if not bits(flags, bit):
            continue
        if name == "acceleration":
            x, y, z, more = reader.take("3hH")
            out[name] = {"by": [fixed(x), fixed(y), fixed(z)], "unknown": more}
        elif name == "shaking":
            x, y, z, every = reader.take("3hH")
            out[name] = {"up to": [fixed(x), fixed(y), fixed(z)],
                         "frames between": every}
        elif name == "turning":
            angle, axis = reader.take("2H")
            out[name] = {"angle": angle, "axis": pick("xyz", axis)}
        elif name == "plane":
            height, bounce, kind = reader.take("ihH")
            out[name] = {"height": fixed(height), "bounce": fixed(bounce),
                         "then": pick(("ends", "bounces"), kind & 3),
                         "unknown": kind >> 2}
        else:
            x, y, z, strength, more = reader.take("3ihH")
            out[name] = {"to": [fixed(x), fixed(y), fixed(z)],
                         "strength": fixed(strength), "unknown": more}
    return out


def texture(reader):
    """(description, models.Image)"""
    start = reader.at
    (_, how, size, palette_at, palette_size, _, _, length) = reader.take("8I")
    raw = reader.data[start:start + length]
    if length < 0x20 or len(raw) != length:
        raise FormatError("a texture has a wrong length")
    kind, width, height = bits(how, 0, 4), 8 << bits(how, 4, 4), 8 << bits(how, 8, 4)
    palette = []
    if palette_size:
        part = raw[palette_at:palette_at + palette_size]
        palette = [png.rgb555(v) for v in
                   struct.unpack("<%dH" % (len(part) // 2), part)]
    image = models.decode_texture(kind, width, height, raw[0x20:0x20 + size],
                                  palette, bool(bits(how, 16)))
    reader.at = start + length
    return {"format": kind, "width": width, "height": height,
            "repeats": [bool(bits(how, 12)), bool(bits(how, 13))],
            "mirrored": [bool(bits(how, 14)), bool(bits(how, 15))],
            "colours": len(palette)}, image


def parse(data):
    """(effects, [(description, image)]) of an archive."""
    if data[:4] != MAGIC:
        raise FormatError("not a particle archive")
    reader = Reader(data)
    reader.at = 8
    effects, textures = reader.take("2H")
    reader.at = 0x20
    found = [effect(reader) for _ in range(effects)]
    if reader.at != struct.unpack_from("<I", data, 0x18)[0]:
        raise FormatError("the effects end at %#x" % reader.at)
    return found, [texture(reader) for _ in range(textures)]


def archives(rom):
    """(name, data) of every archive: in files and in the programs."""
    for number, path in sorted(rom.names().items()):
        data = lz77.load(rom.file(number))
        if data[:4] == MAGIC:
            yield os.path.basename(path).rsplit(".", 1)[0], data
    for name, module in graphics2d.modules(rom).items():
        at = module.data.find(MAGIC)
        while at >= 0:
            if module.data[at + 4:at + 8].isascii() and len(module.data) >= at + 32:
                length, start = struct.unpack_from("<2I", module.data, at + 0x14)
                if 0x20 < start and at + start + length <= len(module.data):
                    yield ("%s_%08x" % (name, module.base + at),
                           module.data[at:at + start + length])
            at = module.data.find(MAGIC, at + 4)


def sheet(images, columns=8, cell=66):
    rows = (len(images) + columns - 1) // columns
    width, height = columns * cell, rows * cell
    pixels = bytearray(b"\x40\x40\x48\xff" * (width * height))
    for number, image in enumerate(images):
        left, top = number % columns * cell + 1, number // columns * cell + 1
        step = max(image.width, image.height) / (cell - 2)
        for y in range(int(image.height / step)):
            for x in range(int(image.width / step)):
                r, g, b, a = image.rgba[int(y * step) * image.width
                                        + int(x * step)]
                at = 4 * ((top + y) * width + left + x)
                for i, value in enumerate((r, g, b)):
                    pixels[at + i] = (value * a + pixels[at + i] * (255 - a)) // 255
    return width, height, bytes(pixels)


def extract(rom, out):
    """Returns [(name, effects, textures)]."""
    done = []
    for name, data in archives(rom):
        effects, textures = parse(data)
        folder = os.path.join(out, name)
        os.makedirs(os.path.join(folder, "textures"), exist_ok=True)
        with open(os.path.join(folder, "effects.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"effects": effects, "textures": [t for t, _ in textures]},
                      f, indent=1)
            f.write("\n")
        for number, (_, image) in enumerate(textures):
            with open(os.path.join(folder, "textures", "%03d.png" % number),
                      "wb") as f:
                f.write(image.png())
        png.write(os.path.join(folder, "sheet.png"), *sheet(
            [image.unfolded(*about["mirrored"]) for about, image in textures]))
        done.append((name, len(effects), len(textures)))
    return done


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert the particle effects of a ROM.")
    parser.add_argument("rom")
    parser.add_argument("--out", help="output directory")
    args = parser.parse_args(argv)
    try:
        with open(args.rom, "rb") as f:
            rom = ndsrom.Rom(f.read())
        out = args.out or os.path.join(
            ROOT, "build", "assets", releases.identify(rom.data), "particles")
        done = extract(rom, out)
    except (ndsrom.RomError, models.FormatError, FormatError, OSError) as error:
        print("failed: %s" % error, file=sys.stderr)
        return 1
    for name, effects, textures in done:
        print("%s: %d effects, %d textures" % (name, effects, textures))
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
