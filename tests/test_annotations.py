"""Names written for one release and carried over to the others."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import synthetic    # noqa: E402,F401  (makes tools/ importable)
import annotations  # noqa: E402


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name

    def write(self, path, text):
        path = os.path.join(self.root, *path.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def load(self, release):
        return annotations.load(release, "arm9", self.root)

    def test_later_releases(self):
        self.write("annotations/arm9/main.txt",
                   "main:02000000 First\n    About it.\n  +4 here\n"
                   "main:02000100 Second\n    Old way.\n")
        self.write("annotations/arm9/later/jp.txt",
                   "main:02000180 Second\n    New way.\n")
        self.write("symbols/jp.txt", "arm9 main:02000000 main:02000010 =\n")
        self.write("symbols/us1.txt",
                   "arm9 main:02000000 main:02000020 ~\n"
                   "arm9 jp/main:02000180 main:020001a0 =\n")
        self.assertEqual(self.load("us")[0], {("main", 0x2000000): "First",
                                              ("main", 0x2000100): "Second"})
        names, comments = self.load("jp")
        self.assertEqual(names, {("main", 0x2000010): "First",
                                 ("main", 0x2000180): "Second"})
        self.assertEqual(comments["main", 0x2000180], ["New way."])
        self.assertEqual(comments["main", 0x2000014, "inline"], "here")
        names, comments = self.load("us1")
        self.assertEqual(names, {("main", 0x2000020): "First",
                                 ("main", 0x20001a0): "Second"})
        self.assertIn("written for the USA release",
                      comments["main", 0x2000020][-1])
        self.assertNotIn(("main", 0x2000024, "inline"), comments)

    def test_own_entry_wins(self):
        self.write("annotations/arm9/main.txt", "main:02000000 Swap\n")
        self.write("annotations/arm9/later/jp.txt", "main:02000040 ReadIt\n")
        self.write("symbols/jp.txt", "arm9 main:02000000 main:02000040 ~\n")
        self.assertEqual(self.load("jp")[0], {("main", 0x2000040): "ReadIt"})

    def test_mistakes(self):
        for text in ("main:02000000 A\nmain:02000000 B\n",
                     "main:02000000 A\nmain:02000004 A\n",
                     "    a comment first\n", "main:02000000 1st\n"):
            self.write("annotations/arm9/main.txt", text)
            with self.assertRaises(annotations.AnnotationError):
                annotations.read("arm9", self.root)


if __name__ == "__main__":
    unittest.main()
