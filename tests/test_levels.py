"""Tests for tools/levels.py on made-up programs and level data."""

import os
import struct
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "tools"))

import levels  # noqa: E402

BASE = 0x2100000


def narc(files):
    """An archive with the files {name: data} in its root directory."""
    spans, body = b"", b""
    for data in files.values():
        spans += struct.pack("<2I", len(body), len(body) + len(data))
        body += data + b"\0" * (-len(data) % 4)
    names = struct.pack("<IHH", 8, 0, 1)
    for name in files:
        names += bytes([len(name)]) + name.encode()
    names += b"\0" * (4 - len(names) % 4)
    out = b""
    for kind, data in ((b"BTAF", struct.pack("<I", len(files)) + spans),
                       (b"BTNF", names), (b"GMIF", body)):
        out += kind + struct.pack("<I", len(data) + 8) + data
    return b"NARC\xfe\xff\0\1" + struct.pack("<IHH", 16 + len(out), 16,
                                             3) + out


class Image:
    """Collects data and hands out its addresses."""

    def __init__(self, reserve):
        self.data = bytearray(reserve)

    def put(self, fmt, *values):
        self.data += b"\0" * (-len(self.data) % 4)
        address = BASE + len(self.data)
        self.data += struct.pack("<" + fmt, *values)
        return address

    def records(self, *entries):
        """An object list with (kind, layer, count, address) entries."""
        packed = b"".join(struct.pack("<BBHI", kind | layer << 5, count, 0,
                                      address)
                          for kind, layer, count, address in entries)
        table = self.put("%ds" % len(packed), packed)
        return self.put("HHI", len(entries), 0, table)


def made_up_level():
    image = Image(28)
    surfaces = image.put("4sHHIIQ", b"CLPS", 8, 1,
                         3 | 2 << 6 | 4 << 19, 0xFF, 2 ** 64 - 1)
    objects = image.put("H6hHH6hH", 1, 10, 20, -30, 0, 16384, 0, 0x1234,
                        2, 0, 0, 0, 0, 0, 0, 0xFFFF)
    simple = image.put("H3hH3h", 1 | 5 << 9, 1, 2, 3,
                       0x1FF | 15 << 9, 0, 700, 0)
    start = image.put("H6hH", 0, 0, 0, 0, 0, 0, 0, 1 | 15 << 3 | 4 << 7)
    nodes = image.put("9h", *range(9))
    path = image.put("HBBBB", 1, 2, 255, 7, 0x80 | 5)
    leave = image.put("5h4B", 1, 2, 3, 4, 5, 9, 2, 255, 0x21)
    door = image.put("4hHH", 1, 2, 3, 4, 0x3200, 1)
    warp = image.put("3hH", 0, 0, 0, 0x3021)
    scales = image.put("i", 4096)
    angles = image.put("2h", 0, 100)
    moves = image.put("3i", 0, 4096, 8192)
    name = image.put("8s", b"water")
    track = image.put("2HI10H", 0xFFFF, 0, name, 1, 0, 1, 0, 0, 0, 0, 1,
                      1, 0)
    animation = image.put("4I2HI", 2, scales, angles, moves, 1, 0, track)
    common = image.records((1, 0, 1, start), (2, 0, 3, nodes),
                           (3, 0, 1, path), (10, 0, 1, leave),
                           (9, 0, 1, door), (6, 0, 1, warp))
    area = image.records((0, 3, 2, objects), (5, 0, 2, simple))
    areas = image.put("IIb3B", area, animation, -1, 1, 2, 3)
    header = struct.pack("<IIHHHHIBBhI", surfaces, common, 1, 2, 0, 0,
                         areas, 1, 1, 2000, 15)
    image.data[:len(header)] = header
    module = levels.Module("overlay 8", BASE, bytes(image.data), 8)
    program = SimpleNamespace(
        overlays={8: module}, level_overlays=[8], level_headers=[BASE],
        file_path=lambda n: [None, "data/stage/x/x.bmd",
                             "data/stage/x/x.kcl"][n],
        stage_names={0: "X"}, courses=[-1], group_picks=[[0] * 7],
        groups=[[0] * 7] * 7, object_actors=[2, 1, 0],
        actor_names=["A", "B", "PLAYER"], door_actors=[1, 0],
        door_params=[0, 6])
    return program


class Levels(unittest.TestCase):
    def setUp(self):
        self.program = made_up_level()
        self.reader = levels.LevelReader(self.program, 0)
        self.level = self.reader.read()

    def test_header(self):
        header = self.level["header"]
        self.assertEqual(self.level["stage_directory"], "data/stage/x")
        self.assertEqual(header["collision"]["path"], "data/stage/x/x.kcl")
        self.assertEqual(header["minimap_scale"], 2000)
        self.assertEqual(header["skybox"], 0)
        self.assertIsNone(header["skybox_model"])
        self.assertEqual(self.level["surfaces"][0]["behavior"], 4)
        self.assertEqual(self.level["surfaces"][0]["view"], 2)
        self.assertIsNone(self.level["surfaces"][0]["path"])

    def test_objects(self):
        first, _second = self.level["objects"]
        self.assertEqual(first["name"], "B")
        self.assertEqual(first["layer"], 3)
        self.assertEqual(first["area"], 0)
        self.assertEqual(first["position"], [10, 20, -30])
        self.assertEqual(first["param"], 0x1234)
        simple, = self.level["simple_objects"]
        self.assertEqual((simple["object"], simple["param"]), (1, 5))
        height, = self.level["minimap_heights"]
        self.assertEqual((height["above_y"], height["minimap"]), (700, -1))

    def test_places(self):
        start, = self.level["entrances"]
        self.assertEqual((start["name"], start["start_area"], start["view"],
                          start["arrival"]), ("PLAYER", 1, None, 4))
        leave, = self.level["exits"]
        self.assertEqual((leave["to_level"], leave["to_entrance"],
                          leave["return_entrance"], leave["width"],
                          leave["height"]), (9, 2, None, 200, 300))
        door, = self.level["doors"]
        self.assertEqual((door["actor"], door["actor_param"], door["area_a"],
                          door["area_b"]), (0, 6, 2, 3))
        warp, = self.level["teleporters"]
        self.assertEqual((warp["radius"], warp["height"],
                          warp["teleport_point"]), (128, 192, 3))

    def test_paths(self):
        path, = self.level["paths"]
        self.assertEqual((path["first_node"], path["node_count"],
                          path["unknown_05_flag"], path["unknown_05_low"]),
                         (1, 2, 1, 5))
        self.assertEqual(self.level["path_nodes"][0]["nodes"],
                         [[0, 1, 2], [3, 4, 5], [6, 7, 8]])

    def test_texture_animation(self):
        area, = self.level["areas"]
        track, = area["texture_animation"]["tracks"]
        self.assertEqual(track["material"], "water")
        self.assertEqual(track["scale_s"], [4096])
        self.assertEqual(track["rotation"], [0, 100])
        self.assertEqual(track["move_s"], [4096, 8192])
        self.assertEqual(track["move_t"], [0])

    def test_everything_is_covered(self):
        module = self.reader.module
        for start, end in self.reader.gaps():
            self.assertFalse(any(module.raw(start, end - start)))

    def test_bad_kind(self):
        program = made_up_level()
        module = program.overlays[8]
        data = bytearray(module.data)
        common = module.u32(BASE + 4)
        entries = module.u32(common + 4)
        data[entries - BASE] = 15
        module.data = bytes(data)
        with self.assertRaises(levels.LevelError):
            levels.LevelReader(program, 0).read()


class Archives(unittest.TestCase):
    def test_round_trip(self):
        files = {"one.bin": b"12345", "b.kcl": b"", "c": b"xyz!"}
        data = narc(files)
        self.assertEqual(levels.archive_names(data),
                         dict(enumerate(files)))
        self.assertEqual(levels.archive_files(data), list(files.values()))

    def test_not_an_archive(self):
        with self.assertRaises(levels.LevelError):
            levels.archive_names(b"nothing at all, really")


def code(*words):
    return levels.Module("code", BASE, struct.pack("<%dI" % len(words),
                                                   *words))


def call(at, target):
    return 0xEB000000 | (target - at - 8 >> 2) & 0xFFFFFF


class Code(unittest.TestCase):
    TARGET = BASE + 0x800

    def sites(self, *words):
        return levels.call_sites(code(*words), {self.TARGET: 0})

    def test_constants(self):
        self.assertEqual(levels.constant(0xE3A00F4F), 316)     # mov r0, #316
        self.assertEqual(levels.constant(0xE3E03000), 0xFFFFFFFF)
        self.assertIsNone(levels.constant(0xE1A00001))
        self.assertEqual(levels.load_literal(code(0xE59F0000, 0, 77), BASE),
                         77)

    def test_plain_call(self):
        (_at, _f, values, _t), = self.sites(
            0xE92D4010, 0xE3A00005, call(BASE + 8, self.TARGET))
        self.assertEqual(values, {5})

    def test_conditional_values_add_up(self):
        (_at, _f, values, _t), = self.sites(
            0xE92D4010, 0xE3A00005, 0x03A00006,       # moveq r0, #6
            call(BASE + 12, self.TARGET))
        self.assertEqual(values, {5, 6})

    def test_call_clobbers(self):
        (_at, _f, values, _t), = self.sites(
            0xE92D4010, 0xE3A00005, call(BASE + 8, BASE),
            call(BASE + 12, self.TARGET))
        self.assertIsNone(values)

    def test_argument_and_tail_call(self):
        (_at, function, values, _t), = self.sites(
            0xE92D4010, 0xE1A00002, call(BASE + 8, self.TARGET))
        self.assertEqual(function, BASE)
        self.assertEqual(values, {levels.Argument(2)})
        (_at, _f, values, _t), = self.sites(
            0xE59FC004, 0xE3A00009, 0xE12FFF1C, self.TARGET)
        self.assertEqual(values, {9})

    def test_stack_and_table(self):
        (_at, _f, values, _t), = self.sites(
            0xE92D4010, 0xE3A00005, 0xE58D0004, call(BASE + 12, BASE),
            0xE59D0004, call(BASE + 20, self.TARGET))
        self.assertEqual(values, {5})
        (_at, _f, values, table), = self.sites(
            0xE92D4010, 0xE59F0004, 0xE19000B1, call(BASE + 12, self.TARGET),
            0x2101234)
        self.assertEqual((values, table), (None, 0x2101234))

    def test_text(self):
        module = levels.Module("m", BASE, b"abc\0\x01x\0\0")
        self.assertEqual(module.text(BASE), "abc")
        self.assertIsNone(module.text(BASE + 4))
        self.assertIsNone(module.text(BASE + 7))
        with self.assertRaises(levels.LevelError):
            module.u32(BASE + 6)


if __name__ == "__main__":
    unittest.main()
