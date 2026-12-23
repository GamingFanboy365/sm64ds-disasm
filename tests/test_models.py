"""Tests of tools/models.py and tools/render.py with files made up here."""

import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))

import models  # noqa: E402
import render  # noqa: E402

RED, GREEN, BLUE = 0x001F, 0x03E0, 0x7C00
ONE = 4096


def pack(form, *values):
    return struct.pack("<" + form, *values)


def command_list(*commands):
    """Pack (command, parameter words...) the way the hardware wants it."""
    out = b""
    commands = list(commands) + [(0,)] * (-len(commands) % 4)
    for i in range(0, len(commands), 4):
        four = commands[i:i + 4]
        out += bytes(c[0] for c in four)
        for c in four:
            out += pack("%dI" % (len(c) - 1), *[w & 0xFFFFFFFF for w in c[1:]])
    return out


def pair(a, b):
    return (a & 0xFFFF) | (b & 0xFFFF) << 16


class Blob:
    """Grows a file; returns the offset of everything that is added."""

    def __init__(self, reserved):
        self.data = bytearray(reserved)

    def add(self, data, align=4):
        self.data += bytes(-len(self.data) % align)
        at = len(self.data)
        self.data += data
        return at

    def name(self, text):
        return self.add(text.encode() + b"\0", 1)


def quad(slot=0, size=ONE):
    """A square facing the viewer, white, with a texture 8 texels wide."""
    corners = ((0, 0), (0, 8), (8, 8), (8, 0))
    out = [(0x14, slot), (0x20, 0x7FFF), (0x40, 1)]
    for s, t in corners:
        out += [(0x22, pair(s * 16, t * 16)),
                (0x23, pair(s * size // 8, (8 - t) * size // 8), 0)]
    return command_list(*out + [(0x41,)])


def make_model(lists=None, bones=None, texture_bits=0x30000, scale=1,
               polygon_bits=0x001F0080, slots=(0,)):
    """One material, one 8x8 texture with 16 colours (left half red, right
    half green), and the given display lists and bones."""
    lists = lists or [quad()]
    bones = bones or [dict(draws=[(0, 0)])]
    blob = Blob(60)
    records = []
    for i, bone in enumerate(bones):
        name = blob.name("bone%d" % i)
        draws = bone.get("draws", [])
        materials = blob.add(bytes(d[0] for d in draws), 1)
        numbers = blob.add(bytes(d[1] for d in draws), 1)
        records.append(pack(
            "II4h3i3HH3iIIII", i, name, bone.get("parent", 0),
            bone.get("child", 0), bone.get("sibling", 0), 0,
            *[int(v * ONE) for v in bone.get("scale", (1, 1, 1))],
            *bone.get("rotation", (0, 0, 0)), 0,
            *[int(v * ONE) for v in bone.get("position", (0, 0, 0))],
            len(draws), materials, numbers, bone.get("flags", 0)))
    bone_at = blob.add(b"".join(records))
    entries = b""
    for data in lists:
        slot_at = blob.add(bytes(slots))
        start = blob.add(data)
        entries += pack("2I", 1, blob.add(
            pack("4I", len(slots), slot_at, len(data), start)))
    list_at = blob.add(entries)
    table_at = blob.add(pack("%dH" % len(bones), *range(len(bones))))
    names = [blob.name(n) for n in ("pic", "pic_pl", "paint")]
    material_at = blob.add(pack(
        "I2i2iHH2i4I", names[2], 0, 0, ONE, ONE, 0, 0, 0, 0, texture_bits,
        polygon_bits, 0x7FFF | 0x8000, 0))
    texture_at = blob.add(bytes(20))
    palette_at = blob.add(bytes(16))
    pixels = blob.add(bytes.fromhex("11112222") * 8)
    colours = blob.add(pack("3H", 0, RED, GREEN) + bytes(10))
    blob.data[texture_at:texture_at + 20] = pack(
        "IIIHHI", names[0], pixels, 32, 8, 8, 3 << 26)
    blob.data[palette_at:palette_at + 16] = pack(
        "4I", names[1], colours, 16, 0xFFFFFFFF)
    blob.data[:60] = pack(
        "15I", scale, len(bones), bone_at, len(lists), list_at, 1, texture_at,
        1, palette_at, 1, material_at, table_at, 0, 0, pixels)
    return bytes(blob.data)


class Textures(unittest.TestCase):
    palette = models.colours(pack("4H", 0, RED, GREEN, BLUE))

    def test_palette_formats(self):
        for kind, data in ((2, bytes([0b11100100] * 16)),
                           (3, bytes([0x10, 0x32] * 16)),
                           (4, bytes([0, 1, 2, 3] * 16))):
            for clear in (False, True):
                image = models.decode_texture(kind, 8, 8, data, self.palette,
                                              clear)
                self.assertEqual(image.rgba[:4], [
                    (0, 0, 0, 0 if clear else 255), (255, 0, 0, 255),
                    (0, 255, 0, 255), (0, 0, 255, 255)])
                self.assertEqual(len(image.rgba), 64)
                self.assertEqual(image.png()[:4], b"\x89PNG")

    def test_formats_with_opacity(self):
        image = models.decode_texture(1, 8, 8, bytes([0xE1, 0x01, 0x82, 0x43])
                                      * 16, self.palette)
        self.assertEqual([p[3] for p in image.rgba[:4]], [255, 0, 148, 74])
        self.assertEqual(image.rgba[0][:3], (255, 0, 0))
        image = models.decode_texture(6, 8, 8, bytes([0xF9, 0x01, 0x82, 0x43])
                                      * 16, self.palette)
        self.assertEqual([p[3] for p in image.rgba[:4]], [255, 0, 132, 66])
        self.assertEqual(image.rgba[3][:3], (0, 0, 255))

    def test_direct_colour(self):
        image = models.decode_texture(7, 8, 8, pack("2H", BLUE | 0x8000, RED)
                                      * 32, [])
        self.assertEqual(image.rgba[:2], [(0, 0, 255, 255), (255, 0, 0, 0)])

    def test_blocks(self):
        # Every row of a block shows the colours 0 1 2 3; one block per mode.
        data = pack("4I", *[0xE4E4E4E4] * 4) + pack(
            "4H", 0x0000, 0x4000, 0x8000, 0xC000)
        palette = models.colours(pack("4H", 0, 31, GREEN, BLUE))
        rgba = models.decode_texture(5, 8, 8, data, palette).rgba
        black, red = (0, 0, 0, 255), (255, 0, 0, 255)
        self.assertEqual(rgba[0:4], [black, red, (0, 255, 0, 255), (0,) * 4])
        self.assertEqual(rgba[4:8], [black, red, (127, 0, 0, 255), (0,) * 4])
        self.assertEqual(rgba[32:36], [black, red, (0, 255, 0, 255),
                                       (0, 0, 255, 255)])
        self.assertEqual(rgba[36:40], [black, red, (95, 0, 0, 255),
                                       (159, 0, 0, 255)])

    def test_block_palette_offset_and_overrun(self):
        data = pack("4I", *[0] * 4) + pack("4H", 1, 1, 1, 1)
        rgba = models.decode_texture(5, 8, 8, data, self.palette).rgba
        self.assertEqual(rgba[0], (0, 255, 0, 255))
        with self.assertRaises(models.PaletteError):
            models.decode_texture(5, 8, 8, data, self.palette[:2])

    def test_errors(self):
        with self.assertRaises(models.FormatError):
            models.decode_texture(3, 8, 8, bytes(31), self.palette)
        with self.assertRaises(models.PaletteError):
            models.decode_texture(4, 8, 8, bytes([4] * 64), self.palette)
        with self.assertRaises(models.FormatError):
            models.decode_texture(0, 8, 8, bytes(64), self.palette)

    def test_unfolded(self):
        image = models.Image(2, 1, ["a", "b"]).unfolded(True, True)
        self.assertEqual((image.width, image.height), (4, 2))
        self.assertEqual("".join(image.rgba), "abbaabba")


class DisplayLists(unittest.TestCase):
    slots = [(0, models.IDENTITY)]

    def run_list(self, *commands):
        return models.run(command_list(*commands), self.slots, 1)

    def test_all_vertex_commands(self):
        faces = self.run_list(
            (0x40, 0), (0x23, pair(ONE, -ONE), 2 * ONE),
            (0x24, 64 | (1023 << 10) | 0),        # 1.0, -1/64, 0
            (0x25, pair(3 * ONE, ONE)),
            (0x26, pair(ONE, ONE)), (0x27, pair(0, -ONE)),
            (0x28, 8 | (0x3F8 << 10)), (0x41,))
        points = [v.position for face in faces for v in face]
        self.assertEqual(points, [
            (1, -1, 2), (1, -1 / 64, 0), (3, 1, 0), (1, 1, 1), (1, 0, -1),
            (1 + 8 / ONE, -8 / ONE, -1)])

    def corners(self, kind, count):
        return [[int(v.position[0]) for v in face] for face in self.run_list(
            (0x40, kind), *[(0x25, pair(i * ONE, 0)) for i in range(count)],
            (0x41,))]

    def test_primitives(self):
        self.assertEqual(self.corners(0, 6), [[0, 1, 2], [3, 4, 5]])
        self.assertEqual(self.corners(1, 4), [[0, 1, 2, 3]])
        self.assertEqual(self.corners(2, 5), [[0, 1, 2], [2, 1, 3], [2, 3, 4]])
        self.assertEqual(self.corners(3, 6), [[0, 1, 3, 2], [2, 3, 5, 4]])

    def test_attributes(self):
        (face,) = self.run_list(
            (0x40, 0), (0x20, GREEN), (0x22, pair(-16, 24)), (0x25, 0),
            (0x21, 0x1FF << 20), (0x25, 0), (0x30, 0x8000 | BLUE), (0x25, 0),
            (0x41,))
        self.assertEqual(face[0].colour, (0, 255, 0))
        self.assertEqual(face[0].texel, (-1.0, 1.5))
        self.assertIsNone(face[1].colour)
        self.assertEqual(face[1].normal, (0, 0, 511 / 512))
        self.assertEqual((face[2].colour, face[2].normal), ((0, 0, 255), None))

    def test_errors(self):
        for bad in ([(0x40, 0), (0x25, 0), (0x41,)], [(0x25, 0)],
                    [(0x14, 5)], [(0x50, 0)]):
            with self.assertRaises(models.FormatError):
                self.run_list(*bad)
        with self.assertRaises(models.FormatError):
            list(models.commands(b"\x99\0\0\0"))
        with self.assertRaises(models.FormatError):
            list(models.commands(b"\x23\0\0\0" + bytes(4)))


class Models(unittest.TestCase):
    def test_bones(self):
        data = make_model(bones=[
            dict(child=1, position=(10, 0, 0), rotation=(0, 0, 1024)),
            dict(parent=-1, draws=[(0, 0)], position=(1, 0, 0),
                 scale=(2, 2, 2))], slots=(1,))
        model = models.Model(data)
        ((bone, material, faces),) = model.draws()
        self.assertEqual((bone.name, material, model.scale), ("bone1", 0, 2))
        # The corner (1, 1), doubled by the header and by the bone, moved by 1
        # and turned a quarter around z.
        found = [round(v, 6) + 0 for v in faces[0][3].position]
        self.assertEqual(found, [10 - 4, 1 + 4, 0])

    def test_rotation_order(self):
        m = models.local_matrix((1, 1, 1), (1024, 1024, 0), (0, 0, 0))
        moved = [round(v) for v in models.multiply(
            m, models.IDENTITY)[3:6]]             # where the y axis goes
        self.assertEqual(moved, [1, 0, 0])        # y -> z by x, z -> x by y

    def test_texture_transform(self):
        model = models.Model(make_model())
        material, texture = model.materials[0], model.textures[0]
        texture.width, texture.height = 16, 32
        material.texture_bits |= 1 << 30
        plain = models.texture_transform(material, texture)((3, 5), None)
        self.assertAlmostEqual(plain[0], 3)
        self.assertAlmostEqual(plain[1] % 32, 5)
        material.scale, material.shift = (2.0, 1.0), (0.25, 0.0)
        s, _ = models.texture_transform(material, texture)((3, 5), None)
        self.assertAlmostEqual(s, 2 * (3 - 0.25 * 16))
        material.scale, material.shift = (1.0, 1.0), (0.0, 0.0)
        material.rotation = 2048                  # about the middle
        s, t = models.texture_transform(material, texture)((3, 5), None)
        self.assertAlmostEqual(s, 16 - 3)
        self.assertAlmostEqual(t % 32, 32 - 5)

    def test_broken_files(self):
        good = make_model()
        for bad in (b"", good[:100], good[:-20],
                    pack("I", 99) + good[4:],
                    good[:48] + pack("I", 1) + good[52:]):
            with self.assertRaises(models.FormatError):
                models.Model(bad).draws()

    def test_palette_overrun_reads_the_palette_before(self):
        model = models.Model(make_model())
        first = models.Palette.__new__(models.Palette)
        first.name, first.colours = "first", [(9, 9, 9)] * 8
        second = models.Palette.__new__(models.Palette)
        second.name, second.colours = "second", [(1, 1, 1)] * 8
        model.palettes = [first, second]
        model.textures[0].kind = 4
        model.textures[0].data = bytes([7, 8] * 32)
        image = model.image(0, 1)
        self.assertEqual(image.rgba[:2], [(1, 1, 1, 255), (9, 9, 9, 255)])
        self.assertEqual(len(model.notes), 1)

    def test_export(self):
        with tempfile.TemporaryDirectory() as folder:
            models.export_model(make_model(texture_bits=0x70000), folder,
                                "thing", 32)
            self.assertEqual(sorted(os.listdir(folder)), [
                "model.json", "preview.png", "textures", "thing.mtl",
                "thing.obj"])
            self.assertEqual(sorted(os.listdir(folder + "/textures")),
                             ["pic.mirror_s.png", "pic.png"])
            with open(folder + "/thing.obj") as f:
                lines = f.read().split("\n")
            self.assertEqual(sum(x.startswith("v ") for x in lines), 4)
            self.assertIn("v 0 2 0 1 1 1", lines)
            self.assertIn("vt 0.5 0", lines)      # mirrored: twice as wide
            self.assertIn("f 1/1 2/2 3/3 4/4", lines)
            with open(folder + "/thing.mtl") as f:
                self.assertIn("map_Kd textures/pic.mirror_s.png", f.read())
            with open(folder + "/model.json") as f:
                about = json.load(f)
            self.assertEqual(about["materials"][0]["wrap"],
                             ["mirror", "repeat"])
            self.assertEqual(about["textures"][0]["palettes"], ["pic_pl"])


class Previews(unittest.TestCase):
    front = render.Camera(0, 0)

    def pixels(self, data, size=16, camera=None):
        model = models.Model(data)
        images = {(0, 0): model.image(0, 0)}
        camera = camera or self.front
        out = render.render(models.scene(model, model.draws(camera), images,
                                         camera), camera, size)
        return lambda x, y: tuple(out[3 * (y * size + x):][:3])

    def test_texture_and_frame(self):
        at = self.pixels(make_model())
        self.assertEqual(at(4, 8), (255, 0, 0))
        self.assertEqual(at(11, 8), (0, 255, 0))
        self.assertNotIn(at(0, 0), ((255, 0, 0), (0, 255, 0)))

    def test_back_faces(self):
        behind = render.Camera(180, 0)
        at = self.pixels(make_model(), camera=behind)
        self.assertNotIn(at(8, 8), ((255, 0, 0), (0, 255, 0)))
        at = self.pixels(make_model(polygon_bits=0x1F00C0), camera=behind)
        self.assertEqual(at(4, 8), (0, 255, 0))

    def test_faces_the_camera(self):
        bones = [dict(draws=[(0, 0)], flags=1)]
        at = self.pixels(make_model(bones=bones), camera=render.Camera(90, 40))
        self.assertEqual((at(4, 8), at(11, 8)), ((255, 0, 0), (0, 255, 0)))

    def test_depth_and_blending(self):
        def square(z, colour, surface):
            points = [(0, 0, z), (1, 0, z), (1, 1, z), (0, 1, z)]
            a, b, c, d = [(p, (0, 0), colour) for p in points]
            return [(surface, (a, b, c)), (surface, (a, c, d))]
        solid = render.Surface()
        glass = render.Surface(alpha=127)
        near, far = square(1, (200, 0, 0), solid), square(0, (0, 0, 200), solid)
        for scene in (near + far, far + near):
            self.assertEqual(render.render(scene, self.front, 8)[3 * 36:][:3],
                             bytes((200, 0, 0)))
        out = render.render(square(1, (200, 0, 0), glass) + far, self.front, 8)
        self.assertEqual(list(out[3 * 36:][:3]), [99, 0, 100])

    def test_shrink(self):
        self.assertEqual(render.shrink(bytes([0, 10, 20] * 2 + [4, 10, 20] * 2),
                                       2, 2), bytes([2, 10, 20]))


class Animations(unittest.TestCase):
    def make(self, frames, curves):
        """curves: 9 lists (shift, keys); a list with one key stands still."""
        arrays, table = [[], [], []], b""
        for i, (shift, keys) in enumerate(curves):
            array = arrays[i // 3]
            table += pack("BBH", shift, len(keys) > 1, len(array))
            array += keys
        scales = pack("%di" % len(arrays[0]), *arrays[0])
        angles = pack("%dH" % len(arrays[1]), *arrays[1])
        angles += bytes(-len(angles) % 4)
        places = pack("%di" % len(arrays[2]), *arrays[2])
        at = [24, 24 + len(scales), 24 + len(scales) + len(angles)]
        return pack("HHIIIII", 1, frames, 1, *at, at[2] + len(places)) \
            + scales + angles + places + table

    def test_bca(self):
        still = (0, [ONE])
        data = self.make(7, [still, still, still,
                             (1, [4000, 100, 200, 300]), (0, [0]), (0, [5]),
                             (0, list(range(0, 7 * ONE, ONE))),
                             (2, [0, 4 * ONE, 5 * ONE, 9 * ONE]), (0, [0])])
        found = models.parse_bca(data)
        self.assertEqual(found["frames"], 7)
        (bone,) = found["bones"]
        self.assertEqual(bone["scale"]["x"],
                         {"moves": False, "shift": 0, "keys": [1.0]})
        self.assertEqual(bone["position"]["x"]["keys"], list(range(7)))
        y = bone["position"]["y"]
        self.assertEqual([models.sample(y, f, 7) for f in range(7)],
                         [0, 1, 2, 3, 4, 5, 9])
        x = bone["rotation"]["x"]
        self.assertEqual(models.sample(x, 1, 7, True), 2)      # 4000 -> 4196
        self.assertEqual(models.sample(x, 2, 7, True), 100)
        self.assertEqual(models.sample(x, 6, 7, True), 300)

    def test_scale_the_game_ignores(self):
        for first, ignored in ((2 * ONE, True), (ONE, False)):
            data = self.make(3, [(0, [first])] + [(0, [ONE])] * 8)
            table = len(data) - 36      # let all three use the first entry
            data = data[:table] + bytes(12) + data[table + 12:]
            (bone,) = models.parse_bca(data)["bones"]
            self.assertEqual("scale_ignored" in bone, ignored)

    def test_keys_needed(self):
        self.assertEqual([models.keys_needed(9, s) for s in (0, 1, 2)],
                         [9, 5, 3])
        self.assertEqual(models.keys_needed(8, 1), 5)
        self.assertEqual(models.keys_needed(1, 2), 1)

    def test_bca_errors(self):
        data = self.make(3, [(0, [1])] * 9)
        for bad in (data[:-1], pack("HH", 1, 0) + data[4:], data[:20]):
            with self.assertRaises(models.FormatError):
                models.parse_bca(bad)

    def make_btp(self, second=5):
        blob = Blob(36)
        names = [blob.name(n) for n in ("eye", "shut", "eye_pl", "face")]
        head = [
            blob.add(pack("HHI", 0xFFFF, 0, names[0])
                     + pack("HHI", 0xFFFF, 0, names[1])),
            blob.add(pack("HHI", 0xFFFF, 0, names[2])),
            blob.add(pack("2H", 0, second)), blob.add(pack("2H", 0, 1)),
            blob.add(pack("2H", 0, 0xFFFF)),
            blob.add(pack("HHIHH", 0xFFFF, 0, names[3], 2, 0))]
        blob.data[:36] = pack("HHIHHIIIIHHI", 10, 2, head[0], 1, 0, *head[1:5],
                              1, 0, head[5])
        return bytes(blob.data)

    def test_btp(self):
        found = models.parse_btp(self.make_btp())
        self.assertEqual(found["frames"], 10)
        self.assertEqual(found["materials"], [{"material": "face", "keys": [
            {"frame": 0, "texture": "eye", "palette": "eye_pl"},
            {"frame": 5, "texture": "shut", "palette": None}]}])
        with self.assertRaises(models.FormatError):
            models.parse_btp(self.make_btp(second=0))


class Whole(unittest.TestCase):
    def archive(self, files):
        """All files in one folder "d"."""
        table = b"".join(bytes([len(n)]) + n.encode() for n, _ in files) + b"\0"
        root = b"\x81d" + pack("H", 0xF001)
        names = pack("IHH", 16, 0, 2) + pack("IHH", 21, 0, 0xF000) \
            + root + b"\0" + table
        names += bytes(-len(names) % 4)
        fat, image = pack("I", len(files)), b""
        for _, data in files:
            fat += pack("2I", len(image), len(image) + len(data))
            image += data
        parts = b"".join(kind + pack("I", 8 + len(body)) + body
                         for kind, body in ((b"BTAF", fat), (b"BTNF", names),
                                            (b"GMIF", image)))
        return b"NARC" + pack("HHIHH", 0xFFFE, 0x100, 16 + len(parts), 16, 3) \
            + parts

    def test_archive(self):
        files = [("a.bmd", b"one!"), ("b.bca", b"two?")]
        self.assertEqual(models.archive(self.archive(files)),
                         [("d/" + n, d) for n, d in files])
        with self.assertRaises(models.FormatError):
            models.archive(b"nothing of the kind")

    def test_failures_are_reported(self):
        """One good and one broken file: exit code 1, one of each counted."""
        packed = self.archive([("good.bmd", make_model()), ("bad.bca", b"")])

        class FakeRom:
            def __init__(self, data):
                pass

            def names(self):
                return {0: "x.narc", 1: "y/z.bmd"}

            def file(self, index):
                return packed if index == 0 else make_model()

        real, models.ndsrom.Rom = models.ndsrom.Rom, FakeRom
        try:
            with tempfile.TemporaryDirectory() as folder:
                rom, out = folder + "/rom", folder + "/out"
                open(rom, "wb").close()
                text, errors = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(text), \
                        contextlib.redirect_stderr(errors):
                    code = models.main([rom, "--out", out, "--jobs", "1",
                                        "--no-preview"])
                    fine = models.main([rom, "--out", out, "--jobs", "1",
                                        "--preview-size", "16", "--only", "z.b"])
                self.assertEqual((code, fine), (1, 0))
                self.assertIn("x.narc/d/bad.bca", errors.getvalue())
                self.assertIn("2 .bmd, 0 .bca, 0 .btp, 1 failed",
                              text.getvalue())
                self.assertTrue(os.path.exists(
                    out + "/x.narc/d/good/good.obj"))
                self.assertTrue(os.path.exists(out + "/y/z/preview.png"))
        finally:
            models.ndsrom.Rom = real


class Heads(unittest.TestCase):
    def test_heads_for(self):
        paths = ["a/bob_model.bmd", "a/bob_head_cap.bmd", "a/bob_head.bmd",
                 "a/tim_head.bmd", "b/bob_head.bmd"]
        self.assertEqual(models.heads_for("a/bob_model.bmd", paths),
                         ["a/bob_head.bmd", "a/bob_head_cap.bmd"])
        self.assertEqual(models.heads_for("a/bob.bmd", paths), [])

    def test_usual_textures(self):
        def track(*names):
            return {"material": "m", "keys": [
                {"frame": i, "texture": n, "palette": n + "_p"}
                for i, n in enumerate(names)]}
        self.assertEqual(models.usual_textures([track("solid", "holes")]),
                         {("m", "holes"): ("solid", "solid_p")})
        self.assertEqual(models.usual_textures(
            [track("solid", "holes"), track("holes")]), {})


if __name__ == "__main__":
    unittest.main()
