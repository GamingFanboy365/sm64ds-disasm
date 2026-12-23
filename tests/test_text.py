"""Tests of the message tool on made-up message files."""

import json
import os
import struct
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))

import text     # noqa: E402


def message_file(messages, encoding=3, size=64):
    """messages: [(bytes without the end mark, width, rows)]"""
    entries, body = b"", b""
    for raw, width, rows in messages:
        entries += struct.pack("<IHBB", len(body), width, rows, 0)
        body += raw + b"\xff"
    info = struct.pack("<HHI", len(messages), size, 0) + entries
    info += b"\0" * (-len(info) % 32)
    out = b"1FNI" + struct.pack("<I", len(info) + 8) + info
    # The real files say one byte more than there is.
    out += b"1TAD" + struct.pack("<I", len(body) + 9) + body
    return b"GSEM1gmb" + struct.pack("<6I", 33 + len(out), 2, encoding,
                                     0, 0, 0)[:24] + out


def codes(table, words):
    return [table.index(c) for c in words]


class Western(unittest.TestCase):
    def setUp(self):
        _, self.table = text.charset("nes", 3)

    def convert(self, *messages, **more):
        return text.convert("msg_data_nes.bin", message_file(messages, **more))

    def test_plain(self):
        raw = bytes(codes(self.table, "Ab1")) + b"\xfd" + bytes(
            codes(self.table, "z"))
        table = self.convert((raw, 120, 3), (b"", 8, 1))
        self.assertEqual(table["count"], 2)
        first, second = table["messages"]
        self.assertEqual((first["text"], first["width"], first["rows"]),
                         ("Ab1\nz", 120, 3))
        self.assertEqual(second["text"], "")
        self.assertEqual(table["unreferenced bytes"], 0)

    def test_controls(self):
        table = self.convert(
            (b"\xfe\x07\x01\x00\x00\x00\x14" b"\xfe\x05\x01\x00\x01"
             b"\xfe\x05\x03\x00\x01" b"\xfe\x05\x09\x12\x34", 1, 1))
        message, = table["messages"]
        self.assertEqual(message["text"], "{stars missing to 20}{user name}"
                                          "{A}{fe05091234}")
        self.assertEqual(message["controls"][3], "fe05091234")

    def test_unknown_code_is_kept(self):
        code = next(i for i, c in enumerate(self.table)
                    if c == text.NONE and i < 0xFC)
        table = self.convert((bytes([code]), 1, 1))
        self.assertEqual(table["messages"][0]["text"], "{0x%02x}" % code)
        self.assertEqual(text.compare({"nes": table})["files"]["nes"][
            "unknown codes"], 1)

    def test_broken(self):
        with self.assertRaises(text.FormatError):
            text.parse(b"nonsense" + bytes(64))
        with self.assertRaises(text.FormatError):
            self.convert((b"", 1, 1), size=8)
        with self.assertRaises(text.FormatError):
            text.decode(b"\x01\x02", 0, 1, self.table)
        with self.assertRaises(text.FormatError):
            text.decode(b"\xfe\x00\xff", 0, 1, self.table)
        with self.assertRaises(text.FormatError):
            text.charset("nes", 9)


class Wide(unittest.TestCase):
    def setUp(self):
        # A made-up list of characters, not the one of any font.
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                         delete=False) as f:
            json.dump({k: "".join(chr(0x3400 + i) for i in range(400))
                       for k in ("hn", "zh")}, f)
        self.addCleanup(os.remove, f.name)
        patch = unittest.mock.patch.object(text, "CHARACTERS", f.name)
        patch.start()
        self.addCleanup(patch.stop)

    def test_without_the_list(self):
        with unittest.mock.patch.object(text, "CHARACTERS", "/nowhere"):
            message, = text.convert(
                "msg_data_hn.bin", message_file([(b"\x01\x2c", 9, 9)], 2))[
                    "messages"]
        self.assertEqual(message["text"], "{0x012c}")

    def test_two_byte_codes(self):
        for language, encoding in (("hn", 2), ("zh", 4)):
            size, table = text.charset(language, encoding)
            self.assertEqual(size, 2)
            code = 300
            raw = struct.pack(">H", code) + b"\xfc" + struct.pack(">H", 10)
            message, = text.convert("msg_data_%s.bin" % language,
                                    message_file([(raw, 9, 9)], encoding))[
                                        "messages"]
            self.assertEqual(message["text"], table[code] + " " + table[10])

    def test_no_letter_twice(self):
        # A letter read twice would mean that one of the two is misread.
        for language, encoding in (("jpn", 3), ("nes", 3), ("zh", 4)):
            _, table = text.charset(language, encoding)
            seen = [c for c in table if c != text.NONE and c.isalpha()]
            twice = {c for c in seen if seen.count(c) > 1}
            self.assertEqual(twice, set(), language)


class Compare(unittest.TestCase):
    def test_blank(self):
        def table(*texts):
            return {"language": "x", "count": len(texts), "encoding": 1,
                    "unreferenced bytes": 0,
                    "messages": [{"text": t} for t in texts]}
        out = text.compare({"a": table("x", "", " \n"),
                            "b": table("x", "y", "")})
        self.assertEqual(out["blank everywhere"], [2])
        self.assertEqual(out["blank in some languages only"],
                         {"a": [1], "b": []})


if __name__ == "__main__":
    unittest.main()
