"""Tests of the 2D graphics tool on made-up tiles, screens and archives."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))

import graphics2d as g     # noqa: E402


def tile4(rows):
    """32 bytes from eight strings of eight hexadecimal digits."""
    return b"".join(bytes(int(row[i + 1] + row[i], 16)
                          for i in range(0, 8, 2)) for row in rows)


CORNER = ["12000000"] + ["00000000"] * 7
FULL = ["11111111"] * 8


def record(x, y, shape, size, tile, row=0, last=False, more=0):
    return struct.pack("<4H", (y & 0xFF) | shape << 14,
                       (x & 0x1FF) | size << 14 | more, tile | row << 12,
                       0xFFFF if last else 0)


def narc(files):
    names = b"".join(bytes([len(n)]) + n.encode() for n, _ in files) + b"\0"
    names = struct.pack("<IHH", 8, 0, 1) + names
    names += b"\xff" * (-len(names) % 4)
    table, image = b"", b""
    for _, data in files:
        table += struct.pack("<2I", len(image), len(image) + len(data))
        image += data + b"\0" * (-len(data) % 4)
    blocks = b""
    for magic, body in ((b"BTAF", struct.pack("<I", len(files)) + table),
                        (b"BTNF", names), (b"GMIF", image)):
        blocks += magic + struct.pack("<I", len(body) + 8) + body
    return struct.pack("<4s2HI2H", b"NARC", 0xFFFE, 0x100, 16 + len(blocks),
                       16, 3) + blocks


def authored(kind, sections):
    body = b"".join(name + struct.pack("<I", len(data) + 8) + data
                    for name, data in sections)
    return kind + b"\xff\xfe" + struct.pack("<HIHH", 0x100, len(body) + 16,
                                            16, len(sections)) + body


class Basics(unittest.TestCase):
    def test_tiles(self):
        four, = g.tiles(tile4(CORNER), 4)
        self.assertEqual(four[:3], b"\1\2\0")
        self.assertEqual(len(g.tiles(bytes(128), 8)), 2)
        self.assertEqual(len(g.tiles(bytes(128), 4)), 4)

    def test_flip(self):
        tile, = g.tiles(tile4(CORNER), 4)
        self.assertEqual(g.flip(tile, True, False)[6:8], b"\2\1")
        self.assertEqual(g.flip(tile, False, True)[56:58], b"\1\2")
        self.assertEqual(g.flip(tile, True, True)[62:], b"\2\1")

    def test_unpack(self):
        stored = bytes(range(64))
        self.assertEqual(g.unpack(stored), stored)
        stream = struct.pack("<I", 0x10 | 32 << 8)
        for i in range(0, 32, 8):
            stream += b"\0" + bytes(range(i, i + 8))
        self.assertEqual(g.unpack(stream), bytes(range(32)))
        self.assertEqual(g.unpack(b"LZ77" + stream), bytes(range(32)))
        self.assertEqual(g.expand(b"\0\0" + stream, 2),
                         (bytes(range(32)), len(stream) + 2))

    def test_narc(self):
        files = [("one.bin", b"abc"), ("two.bin", b"defgh")]
        self.assertEqual(g.narc_files(narc(files)), files)
        with self.assertRaises(g.FormatError):
            g.narc_files(b"XXXX" + bytes(40))


class Screens(unittest.TestCase):
    def test_compose(self):
        tiles = g.tiles(tile4(CORNER) + tile4(FULL), 4)
        image, rows, missing = g.compose(
            [0x2000, 0x3401, 0x0400, 0x0009], 2, 2, tiles, 4)
        self.assertEqual((image.width, image.height, missing), (16, 16, 1))
        self.assertEqual(image.pixels[:9], bytes([33, 34] + [0] * 6 + [49]))
        self.assertEqual(image.pixels[8 * 16 + 6:8 * 16 + 8], b"\2\1")
        self.assertEqual(rows, {0: 2, 1: 3})

    def test_first_tile_number(self):
        tiles = g.tiles(tile4(FULL), 4)
        image, _, missing = g.compose([512, 0], 2, 1, tiles, 4, first=512)
        self.assertEqual((image.pixels[0], missing), (1, 1))

    def test_layouts(self):
        entries = struct.pack("<4096H", *range(4096))
        shown, width, height = g.screen_layout(entries)
        self.assertEqual((width, height), (64, 64))
        self.assertEqual((shown[31], shown[32], shown[64]), (31, 1024, 32))
        self.assertEqual(shown[32 * 64], 2048)
        self.assertEqual(g.screen_layout(bytes(512))[1:], (16, 16))
        shown, width, height = g.side_by_side(range(2048))
        self.assertEqual((width, height, shown[32]), (64, 32, 1024))
        with self.assertRaises(g.FormatError):
            g.screen_layout(bytes(100))


class Sprites(unittest.TestCase):
    def test_list(self):
        data = record(-8, -16, 0, 1, 5, 3) + record(
            0, 0, 1, 0, 7, more=0x1000, last=True) + bytes(8)
        first, second = g.read_parts(data, 0)
        self.assertEqual(first[:6], (-8, -16, 16, 16, 5, 3))
        self.assertEqual(second[2:7], (16, 8, 7, 0, True))
        self.assertIsNone(g.read_parts(record(0, 0, 3, 0, 0, last=True), 0))
        self.assertIsNone(g.read_parts(record(0, 0, 0, 0, 0), 0))

    def test_drawing(self):
        tiles = [None] * 1024
        for number, value in ((0, 1), (1, 2), (32, 3), (33, 4)):
            tiles[number] = bytes([value]) * 64
        parts = g.read_parts(record(-8, -8, 0, 1, 0, 1, True), 0)
        image, used, missing = g.draw_parts(parts, tiles)
        self.assertEqual((image.width, image.height, missing), (16, 16, 0))
        self.assertEqual([image.pixels[i] for i in (0, 8, 128, 136)],
                         [17, 18, 19, 20])
        self.assertEqual(used, {0: 1, 1: 1, 32: 1, 33: 1})
        parts = g.read_parts(record(0, 0, 0, 1, 0, 0, True, 0x1000), 0)
        self.assertEqual(g.draw_parts(parts, tiles)[0].pixels[0], 2)


class Names(unittest.TestCase):
    def test_split(self):
        for path, expected in (
                ("data/2D_cad/d_2d_thing_ncg.bin", ("ncg", "thing", "")),
                ("MG/d_2d_mg_thing_G_nsc.bin", ("nsc", "mg_thing", "G")),
                ("a/ENG/d_2d_thing_U_ncl.bin", ("ncl", "thing", "E")),
                ("a/d_2d_thing_FGIS_nsc.bin", ("nsc", "thing", "FGIS")),
                ("a/readme.txt", ("", "readme.txt", ""))):
            self.assertEqual(g.split_name(path), expected)

    def test_table(self):
        self.assertEqual(
            g.parse_table("a b\n  : = x@5 : =@3\nc : a : a : pair"),
            {"a": [[("a", 0), ("x", 5)], [("a", 3)]],
             "b": [[("b", 0), ("x", 5)], [("b", 3)]],
             "c": [[("a", 0)], [("a", 0)], [("pair", 0)]]})

    def test_stock(self):
        stock = g.Stock({"d_2d_a_ncg.bin": tile4(FULL),
                         "d_2d_a_F_ncg.bin": tile4(CORNER),
                         "d_2d_a_ncl.bin": struct.pack("<2H", 0, 0x1F)})
        self.assertEqual(stock.find("ncg", "a", "F"), "d_2d_a_F_ncg.bin")
        self.assertEqual(stock.find("ncg", "a", "G"), "d_2d_a_ncg.bin")
        self.assertEqual(stock.languages("ncg", "a"), {"", "F"})
        self.assertEqual(stock.colours([("a", 2)], "")[33], (255, 0, 0))
        table = stock.tile_set([("a", 7)], "", 4)
        self.assertIsNone(table[6])
        self.assertEqual(table[7], b"\1" * 64)
        with self.assertRaises(g.FormatError):
            stock.tile_set([("b", 0)], "", 4)


class Authored(unittest.TestCase):
    def test_tiles(self):
        data = authored(b"NCCG", [
            (b"CHAR", struct.pack("<3I", 2, 1, 0) + bytes(64)),
            (b"ATTR", struct.pack("<2I", 2, 1) + b"\3\4")])
        kind, sections = g.authoring_file(b"--" + data, 2)
        self.assertEqual(kind, "NCCG")
        width, height, bits, tiles, rows = g.authored_tiles(sections)
        self.assertEqual((width, height, bits, len(tiles), rows),
                         (2, 1, 4, 2, b"\3\4"))

    def test_cells(self):
        part = struct.pack("<hh8xBBxBI", -16, 4, 1, 2, 9, 77)
        data = authored(b"NCOB", [
            (b"CELL", struct.pack("<2I", 2, 1) + part + bytes(4)),
            (b"LINK", b"C:\\x\\thing.ncg\0\0")])
        _, sections = g.authoring_file(data)
        cells = g.authored_cells(sections)
        self.assertEqual([len(cell) for cell in cells], [1, 0])
        self.assertEqual(cells[0][0][:6], (-16, 4, 32, 16, 77, 9))
        self.assertEqual(g.link_name(sections), "thing")

    def test_wrong_size(self):
        data = bytearray(authored(b"NCCL", [(b"PALT", bytes(8))]))
        data[8] += 4
        with self.assertRaises(g.FormatError):
            g.authoring_file(bytes(data))


class Jobs(unittest.TestCase):
    """The jobs as the command runs them, writing real files."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        g.OUT, g.TILE_ROWS = folder.name, {}
        self.addCleanup(setattr, g, "STOCK", None)

    def test_minimap(self):
        entries = struct.pack("<256H", *([1] * 255 + [9]))
        g.STOCK = g.Stock({"data/m_icg.bin": bytes(64) + b"\5" * 64,
                           "data/m_icl.bin": bytes(512),
                           "data/m_00_isc.bin": entries})
        result, = g.do_minimap("data/m_00_isc.bin")
        self.assertEqual(result["entries without tiles"], 1)
        self.assertTrue(os.path.getsize(os.path.join(g.OUT, result["file"])))
        g.STOCK = g.Stock({"data/m_00_isc.bin": entries})
        with self.assertRaises(g.FormatError):
            g.do_minimap("data/m_00_isc.bin")

    def test_screen_without_rule(self):
        g.STOCK = g.Stock({"d_2d_unheard_of_nsc.bin": bytes(2048)})
        name, results, error = g._run(
            ("x", g.do_screen, ("d_2d_unheard_of_nsc.bin",)))
        self.assertEqual((name, results), ("x", []))
        self.assertIn("no rule", error)

    def test_screen(self):
        g.STOCK = g.Stock({
            "MG/d_2d_mg_bg_card2_nsc.bin": bytes(2048),
            "MG/d_2d_mg_bg_card2_ncg.bin": tile4(FULL),
            "MG/d_2d_mg_bg_card2_ncl.bin": bytes(32)})
        result, = g.do_screen("MG/d_2d_mg_bg_card2_nsc.bin")
        self.assertEqual(result["from"][1:], [
            "MG/d_2d_mg_bg_card2_ncg.bin@0", "MG/d_2d_mg_bg_card2_ncl.bin@5"])
        self.assertNotIn("entries without tiles", result)

    def test_banner(self):
        banner = bytearray(0x840)
        for i in range(6):
            text = ("title %d" % i).encode("utf-16le")
            banner[0x240 + 256 * i:0x240 + 256 * i + len(text)] = text
        g.os.makedirs(os.path.join(g.OUT, "banner"))
        g.do_banner(bytes(banner), 1)
        with open(os.path.join(g.OUT, "banner", "titles.json")) as f:
            self.assertEqual(g.json.load(f)["titles"]["Spanish"], "title 5")


if __name__ == "__main__":
    unittest.main()
