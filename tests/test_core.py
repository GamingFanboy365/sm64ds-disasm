"""Compression, instruction decoding and the full build, without a ROM."""

import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import synthetic    # noqa: E402  (also makes tools/ importable)
import arm          # noqa: E402
import blz          # noqa: E402
import lz77         # noqa: E402
import ndsrom       # noqa: E402

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
AS = os.environ.get("CROSS", "arm-none-eabi-") + "as"


class Compression(unittest.TestCase):
    def test_backwards_round_trip(self):
        rng = random.Random(1)
        for size in (16, 33, 500, 4096, 20000):
            for keep in (0, 8):
                plain = synthetic.data(rng, size)
                packed = blz.compress(plain, keep)
                self.assertEqual(packed[:keep], plain[:keep])
                self.assertEqual(blz.decompress(packed), plain)

    def test_backwards_in_place(self):
        """Expanding must never overwrite input that is still needed."""
        rng = random.Random(2)
        for _ in range(20):
            plain = rng.randbytes(300) + synthetic.data(rng, 3000)
            packed = blz.compress(plain)
            size, head, extra = blz.footer(packed)
            memory = bytearray(packed) + bytearray(max(0, len(plain) - len(packed)))
            src, dst = len(packed) - head, len(packed) + extra
            stop = len(packed) - size
            while src > stop:
                src -= 1
                flags = memory[src]
                for bit in range(8):
                    if src <= stop:
                        break
                    if flags & 0x80 >> bit:
                        src -= 2
                        token = memory[src + 1] << 8 | memory[src]
                        for _ in range((token >> 12) + 3):
                            dst -= 1
                            memory[dst] = memory[dst + (token & 0xFFF) + 3]
                    else:
                        src -= 1
                        dst -= 1
                        memory[dst] = memory[src]
                    self.assertGreaterEqual(dst, src)
            self.assertEqual(bytes(memory[:len(plain)]), plain)

    def test_bad_footer(self):
        with self.assertRaises(blz.BlzError):
            blz.decompress(b"\0" * 32)

    def test_file_container(self):
        # 4 literals, then a copy of 5 from distance 4.
        stream = struct.pack("<I", 9 << 8 | 0x10) + b"\x08abcd\x20\x03"
        self.assertEqual(lz77.load(b"LZ77" + stream), b"abcdabcda")
        self.assertEqual(lz77.load(b"plain"), b"plain")


@unittest.skipUnless(shutil.which(AS), "GNU binutils for ARM not installed")
class Decoder(unittest.TestCase):
    """Whatever the decoder prints, the assembler turns back into the same
    bits."""

    def check(self, words, thumb, v5):
        lines, expected = [".syntax unified", ".thumb" if thumb else ".arm"], bytearray()
        for word in words:
            addr = 0x1000 + len(expected)
            if thumb:
                ins = arm.decode_thumb(word & 0xFFFF, word >> 16, addr, v5)
            else:
                ins = arm.decode_arm(word, addr, v5)
            if ins is None or ins[1] in (arm.CALL, arm.CALLX) or thumb and ins[1] == arm.LOAD:
                continue
            text, _, ref, size = ins
            if ref is not None:
                text = text.replace("{}", ".%+d" % (ref - addr))
            lines.append(text)
            expected += struct.pack("<I", word)[:size]
        with tempfile.TemporaryDirectory() as folder:
            source, target = os.path.join(folder, "t.s"), os.path.join(folder, "t.o")
            with open(source, "w") as f:
                f.write("\n".join(lines) + "\n")
            cpu = "arm946e-s" if v5 else "arm7tdmi"
            subprocess.run([AS, "--no-warn", "-mcpu=" + cpu, "-o", target, source], check=True)
            import build
            self.assertEqual(build.sections(target)[".text"], bytes(expected))

    def test_arm(self):
        rng = random.Random(3)
        self.check([rng.getrandbits(32) for _ in range(40000)], False, True)
        self.check([0xE << 28 | rng.getrandbits(26) for _ in range(40000)], False, True)
        self.check([rng.getrandbits(32) for _ in range(40000)], False, False)

    def test_thumb(self):
        for v5 in (True, False):
            self.check(range(0x10000), True, v5)


class Image(unittest.TestCase):
    def test_rebuild(self):
        for seed in range(3):
            image = synthetic.make_rom(seed)
            rom = ndsrom.Rom(image)
            again = ndsrom.rebuild(rom, rom.arm9_raw(), rom.arm7_raw(),
                                   [o.raw for o in rom.overlays])
            self.assertEqual(again, image)

    def test_names(self):
        rom = ndsrom.Rom(synthetic.make_rom(5))
        self.assertEqual(rom.names()[6], "file00")
        self.assertEqual(len(rom.names()), 9)

    @unittest.skipUnless(shutil.which(AS), "GNU binutils for ARM not installed")
    def test_full_build(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for seed in range(3):
                paths.append(os.path.join(folder, "random%d.nds" % seed))
                with open(paths[-1], "wb") as f:
                    f.write(synthetic.make_rom(seed))
            result = subprocess.run(
                [sys.executable, os.path.join(TOOLS, "build.py"), "--out",
                 os.path.join(folder, "out"), *paths], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count("identical"), 3)


if __name__ == "__main__":
    unittest.main()
