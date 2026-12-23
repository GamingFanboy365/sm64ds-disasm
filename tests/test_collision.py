"""Tests for tools/collision.py on made-up collision data."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "tools"))

import collision  # noqa: E402


def pack(vertices, normals, prisms, tree, origin=(0, 0, 0), size=128,
         shift=6):
    """Build a file: positions in world units, normals as floats, prisms as
    (length, vertex, face, a, b, c, surface)."""
    body = b"".join(struct.pack("<3i", *(round(c * 64) for c in v))
                    for v in vertices)
    normals_at = 0x38 + len(body)
    body += b"".join(struct.pack("<3h", *(round(c * 1024) for c in n))
                     for n in normals)
    body += b"\0" * (-len(body) % 4)
    prisms_at = 0x38 + len(body) - 16
    body += b"".join(struct.pack("<i6H", round(p[0] * 65536), *p[1:])
                     for p in prisms)
    tree_at = 0x38 + len(body)
    mask = ~(size - 1) & 0xFFFFFFFF
    bits = (size >> shift).bit_length() - 1
    header = struct.pack("<4I i3i 3I 3I", 0x38, normals_at, prisms_at,
                         tree_at, 65536 * 5, *(o * 64 for o in origin),
                         mask, mask, mask, shift, bits, 2 * bits)
    return header + body + tree


def leaf_words(count, target):
    """`count` tree words that all point at the byte offset `target`."""
    return struct.pack("<%dI" % count, *[0x80000000 | target] * count)


UP, DOWN = (0, 1, 0), (0, -1, 0)
S = 0.5 ** 0.5
# A right angle at the origin: sides along +x and +z, both 100 long.  The
# face looks up; the sides are z = 0 and x = 0; the far side is x + z = 100.
SQUARE_NORMALS = [UP, (0, 0, -1), (-1, 0, 0), (S, 0, S)]
TRIANGLE = (100 * S, 0, 0, 1, 2, 3, 7)


def one_triangle(tree=None, prism=TRIANGLE):
    if tree is None:
        tree = leaf_words(8, 32) + struct.pack("<3H", 0xFFFF, 1, 0)
    return pack([(0, 10, 0)], SQUARE_NORMALS, [prism], tree)


class Geometry(unittest.TestCase):
    def test_corners(self):
        data = collision.Collision(one_triangle())
        corners = data.corners(1)
        for got, want in zip(sorted(corners),
                             [(0, 10, 0), (0, 10, 100), (100, 10, 0)]):
            for a, b in zip(got, want):
                self.assertAlmostEqual(a, b, delta=0.2)

    def test_winding_follows_the_face_normal(self):
        for normals in (SQUARE_NORMALS, [DOWN] + SQUARE_NORMALS[1:]):
            data = pack([(0, 0, 0)], normals, [TRIANGLE],
                        leaf_words(8, 32) + struct.pack("<3H", 0, 1, 0))
            _n, (a, b, c), _m = collision.Collision(data).triangles()[0]
            normal = collision.cross(collision.minus(b, a),
                                     collision.minus(c, a))
            self.assertGreater(normal[1] * normals[0][1], 0)

    def test_neighbours_share_corners(self):
        # The second triangle starts at the far corner of the first, stored
        # a little off its calculated place.
        normals = SQUARE_NORMALS + [(0, 0, 1), (1, 0, 0), (-S, 0, -S)]
        data = pack([(0, 0, 0), (100.3, 0, 0.2)], normals,
                    [TRIANGLE, (100, 1, 0, 6, 5, 4, 0)],
                    leaf_words(8, 32) + struct.pack("<4H", 0, 1, 2, 0))
        parsed = collision.Collision(data)
        first, second = parsed.triangles()
        self.assertIn((100.296875, 0.0, 0.203125), first[1])
        self.assertGreater(first[2], 0)
        self.assertEqual(second[1][0], (100.296875, 0.0, 0.203125))

    def test_triangle_without_area(self):
        parallel = (5, 0, 0, 1, 2, 1, 0)      # third side parallel to first
        data = pack([(0, 0, 0)], SQUARE_NORMALS, [parallel],
                    leaf_words(8, 32) + struct.pack("<3H", 0, 1, 0))
        parsed = collision.Collision(data)
        self.assertEqual(parsed.triangles(), [])
        self.assertEqual(parsed.degenerate, [1])


class Tree(unittest.TestCase):
    def test_flat(self):
        parsed = collision.Collision(one_triangle())
        self.assertEqual(parsed.grid(), (2, 2, 2))
        self.assertEqual(parsed.lookup((10, 10, 10)), [1])
        self.assertIsNone(parsed.lookup((10, 200, 10)))
        self.assertIsNone(parsed.lookup((-1, 0, 0)))
        info = parsed.check_tree(parsed.triangles())
        self.assertEqual((info["leaves"], info["lists"], info["depth"]),
                         (8, 1, 0))
        self.assertEqual(info["unreachable"], [])
        self.assertEqual(info["missing_at_own_centre"], [])

    def test_nested(self):
        # Top cell 0 has children: child 5 (x + 32, z + 32) holds the
        # prism, the other seven an empty list, given relative to the child
        # block.
        top = struct.pack("<I", 32) + leaf_words(7, 70)
        children = [0x80000000 | 38] * 8
        children[5] = 0x80000000 | 32
        lists = struct.pack("<4H", 0, 1, 0, 0) + b"\0" * 8
        tree = top + struct.pack("<8I", *children) + lists
        parsed = collision.Collision(one_triangle(tree))
        self.assertEqual(parsed.lookup((40, 10, 40)), [1])
        self.assertEqual(parsed.lookup((40, 10, 10)), [])
        self.assertEqual(max(d for d, _a in parsed.walk()), 1)
        lost = parsed.check_tree(parsed.triangles())["missing_at_own_centre"]
        self.assertEqual(lost, [])

    def test_unreachable_is_reported(self):
        tree = leaf_words(8, 32) + struct.pack("<2H", 0, 0)
        parsed = collision.Collision(one_triangle(tree))
        info = collision.describe(parsed, parsed.triangles(), [])
        self.assertEqual(info["tree"]["unreachable"], [1])
        self.assertEqual(len(collision.problems_of(info)), 2)

    def test_broken_trees(self):
        too_far = leaf_words(8, 5000)
        bad_number = leaf_words(8, 32) + struct.pack("<3H", 0, 9, 0)
        endless = leaf_words(8, 32) + struct.pack("<2H", 0, 1)
        loop = struct.pack("<8I", *[0] * 8)
        for tree in (too_far, bad_number, endless, loop):
            parsed = collision.Collision(one_triangle(tree))
            with self.assertRaises(collision.CollisionError):
                parsed.check_tree(parsed.triangles())


class Files(unittest.TestCase):
    def test_bad_input(self):
        with self.assertRaises(collision.CollisionError):
            collision.Collision(b"\0" * 20)
        with self.assertRaises(collision.CollisionError):
            collision.Collision(one_triangle(prism=(1, 4, 0, 1, 2, 3, 0)))

    def test_outputs(self):
        parsed = collision.Collision(one_triangle())
        triangles = parsed.triangles()
        text = collision.obj_text("made_up", parsed, triangles)
        self.assertEqual(text.count("\nv "), 3)
        self.assertIn("g surface_07\nusemtl surface_07\nf ", text)
        self.assertIn("newmtl surface_07\n", collision.mtl_text([7]))
        width, height, pixels = collision.draw_map(parsed, triangles)
        self.assertEqual(len(pixels), width * height * 3)
        near = 3 * (height // 5 * width + width // 5)
        far = 3 * (height * 9 // 10 * width + width * 9 // 10)
        self.assertNotEqual(pixels[near:near + 3], pixels[far:far + 3])

    def test_surface_table(self):
        parsed = collision.Collision(one_triangle())
        info = collision.describe(parsed, parsed.triangles(),
                                  [(3, [{}] * 8), (4, [{}])])
        self.assertAlmostEqual(info["thickness"], 5)
        self.assertEqual(info["surfaces"][0]["level_3"], {})
        self.assertEqual(collision.problems_of(info),
                         ["level 4 does not define surface 7"])

    def test_output_stem(self):
        self.assertEqual(collision.output_stem("o", "data/a/b.kcl"), "o/a/b")
        self.assertEqual(collision.output_stem("o", "x.narc:data/../b.kcl"),
                         "o/x.narc/b")


if __name__ == "__main__":
    unittest.main()
