"""Tests for tools/particles.py on a made-up archive."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "tools"))

import particles  # noqa: E402


def archive():
    flags = 3 | 1 << 4 | 1 << 8 | 1 << 12 | 1 << 24 | 1 << 27
    effect = struct.pack(
        "<I2i3hH3ihH2h2H8B4B", flags, 0x2000, 0x1000, 0, 0x1000, 0, 0x7FFF,
        0x800, 0, 0x4000, 0x1000, 0, -5, 5, 0, 30, 1, 2, 3, 0, 4, 31, 0x80, 0,
        9, 0, 0, 5)
    effect += struct.pack("<3h2B2H", 0, 0x1000, 0x800, 10, 200, 1, 0)
    effect += struct.pack("<3hH", 0, -0x1000, 0, 0)
    effect += struct.pack("<2H", 0x4000, 1)
    # 8 x 8 points of 4 bits, all colour 1, two colours
    texture = struct.pack("<8I", 0, 3 | 1 << 14 | 1 << 16, 32, 64, 4, 0, 0, 68)
    texture += b"\x11" * 32 + struct.pack("<2H", 0, 0x1F)
    return particles.MAGIC + b"10_1" + struct.pack(
        "<2H5I", 1, 1, 0, len(effect), len(texture), 0x20 + len(effect),
        0) + effect + texture


class Archive(unittest.TestCase):
    def test_parse(self):
        effects, textures = particles.parse(archive())
        self.assertEqual(len(effects), 1)
        found = effects[0]
        self.assertEqual(found["starts"], "evenly round a circle")
        self.assertEqual(found["drawn"], "stretched along its way")
        self.assertEqual(found["particles each time"], 2.0)
        self.assertEqual(found["duration"], "endless")
        self.assertEqual(found["turning speed"], [-5, 5])
        self.assertEqual(found["times the texture"], [2, 2])
        self.assertEqual(found["speed kept each frame"], 1.0)
        self.assertEqual(found["scale"]["last"], 0.5)
        self.assertEqual(found["acceleration"]["by"], [0.0, -1.0, 0.0])
        self.assertEqual(found["turning"], {"angle": 0x4000, "axis": "y"})
        self.assertNotIn("children", found)
        about, image = textures[0]
        self.assertEqual((about["width"], about["height"]), (8, 8))
        self.assertEqual(about["mirrored"], [True, False])
        self.assertEqual(image.rgba[0], (255, 0, 0, 255))

    def test_broken(self):
        with self.assertRaises(particles.FormatError):
            particles.parse(archive()[:0x50])
        with self.assertRaises(particles.FormatError):
            particles.parse(b"nothing" * 9)

    def test_sheet(self):
        _, textures = particles.parse(archive())
        width, height, pixels = particles.sheet([t[1] for t in textures] * 9)
        self.assertEqual(len(pixels), width * height * 4)


if __name__ == "__main__":
    unittest.main()
