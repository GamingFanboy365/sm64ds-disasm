"""Class recovery, on a made-up program."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import analyze  # noqa: E402
import rtti  # noqa: E402

BASE = 0x2004000


def program():
    """Two classes, the second derived from the first and overriding slot 1."""
    data = bytearray(0x200)

    def put(at, *words):
        struct.pack_into("<%dI" % len(words), data, at, *words)

    for at in range(0, 0x20, 8):            # four functions that return
        put(at, 0xE3A00001, 0xE12FFF1E)
    put(0x40, 0, 0, BASE, BASE + 8)         # tables of the describing classes
    put(0x50, 0, 0, BASE, BASE + 8)
    data[0x80:0x87] = b"5aaa_c\0"
    data[0x88:0x8f] = b"5bbb_c\0"
    root, child = 0xA0, 0xB0
    put(root, BASE + 0x48, BASE + 0x80)
    put(child, BASE + 0x58, BASE + 0x88, BASE + root)
    put(0xC0, 0, BASE + root, BASE, BASE + 8)
    put(0xD8, 0, BASE + child, BASE, BASE + 0x10)
    return bytes(data)


class Rtti(unittest.TestCase):
    def test_names(self):
        self.assertEqual(rtti.readable("5aaa_c"), "aaa_c")
        self.assertEqual(rtti.readable("N5aaa_c3bbbE"), "aaa_c__bbb")
        self.assertIsNone(rtti.readable("9aaa_c"))
        self.assertIsNone(rtti.readable("5aaa_cxx"))

    def test_classes(self):
        module = analyze.Module("main", BASE, program())
        release = analyze.Release([module])
        for at in range(0, 0x20, 8):
            module.add(BASE + at, False)
        found = {c.name: c for c in rtti.find(release).values()}
        self.assertEqual(sorted(found), ["aaa_c", "bbb_c"])
        self.assertEqual([c.name for c in rtti.chain(release, {
            ("main", c.info): c for c in found.values()}, found["bbb_c"])],
            ["bbb_c", "aaa_c"])
        names = rtti.names(release, given={("aaa_c", 4): "go"})
        self.assertEqual(names["main", BASE + 8], "aaa_c__go")
        self.assertEqual(names["main", BASE + 0x10], "bbb_c__go")
        self.assertEqual(names["main", BASE], "aaa_c__v00")
        self.assertEqual(names["main", BASE + 0xD8], "vtable_bbb_c")

    def test_profile_of_another_overlay(self):
        """An address in the profile table may be the middle of a virtual
        table in an overlay that shares the addresses."""
        words = [0xE3A00001, 0xE12FFF1E, BASE, 0x00400030, BASE, BASE, BASE]
        module = analyze.Module("main", BASE, struct.pack("<7I", *words))
        release = analyze.Release([module])
        self.assertTrue(rtti.is_profile(release, module, BASE + 8))
        self.assertFalse(rtti.is_profile(release, module, BASE + 16))
        self.assertFalse(rtti.is_profile(release, module, BASE + 0x100))

    def test_stub(self):
        """ldr ip, =-0x50; add r0, r0, ip; b BASE + 0x10"""
        words = [0xE59FC004, 0xE080000C, 0xEA000000, 0xFFFFFFB0,
                 0xE12FFF1E]
        words[2] = 0xEA000000 | ((0x10 - 8 - 8) // 4 & 0xFFFFFF)
        module = analyze.Module("main", BASE, struct.pack("<5I", *words))
        release = analyze.Release([module])
        module.add(BASE + 0x10, False)
        module.add(BASE, False)
        names = {("main", BASE): "a_c__v04_at_50",
                 ("main", BASE + 0x10): "a_c__dtorFree"}
        rtti.name_stubs(release, names)
        self.assertEqual(names["main", BASE], "a_c__dtorFree_at_50")


if __name__ == "__main__":
    unittest.main()
