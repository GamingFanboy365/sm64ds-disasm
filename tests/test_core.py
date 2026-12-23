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
import analyze  # noqa: E402
import arm          # noqa: E402
import blz          # noqa: E402
import lz77         # noqa: E402
import match       # noqa: E402
import ndsrom       # noqa: E402
import program      # noqa: E402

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


class Switches(unittest.TestCase):
    """Branch tables, in every form of the bounds check."""

    def cases(self, check, entries):
        # check, `b out`, the table, one `mov r0, #n; bx lr` per entry, out.
        out = len(check) + 1 + entries * 3
        words = list(check)
        words.append(0xEA000000 | (out - len(words) - 2))
        for i in range(entries):
            words.append(0xEA000000 | (len(check) + 1 + entries + 2 * i
                                       - len(words) - 2))
        for i in range(entries):
            words += [0xE3A00000 | i, 0xE12FFF1E]
        words.append(0xE12FFF1E)
        return struct.pack("<%dI" % len(words), *words)

    def check(self, words, entries):
        data = self.cases(words, entries)
        module = analyze.Module("m", 0x2000000, data)
        self.assertTrue(module.add(0x2000000, False))
        table = 0x2000000 + 4 * len(words) + 4
        self.assertEqual(module.tables, {table: entries})
        self.assertNotIn(0, [module.kind(a) for a in
                             range(0x2000000, 0x2000000 + len(data), 4)])

    def test_unsigned(self):
        self.check([0xE3500004, 0x908FF100], 5)     # cmp r0, #4; addls

    def test_signed(self):
        # cmp ip, #5; bgt out; cmp ip, #0; addge pc, pc, ip, lsl #2
        self.check([0xE35C0005, 0xCA000014, 0xE35C0000, 0xA08FF10C], 6)

    def test_range(self):
        # cmp r1, #0x8d; bgt out; subs r0, r1, #0x8a; addpl pc, ...
        self.check([0xE351008D, 0xCA00000E, 0xE251008A, 0x508FF100], 4)


class Constructors(unittest.TestCase):
    def test_list(self):
        ram = 0x2000000
        words = [0xE59F4010, 0xEA000000,        # ldr r4, [pc, #0x10]; b
                 0xE12FFF30, 0xE2844004, 0xE3540000, 0xE12FFF1E,
                 ram + 0x20, 0, ram + 0x14, ram + 0x14, 0]
        words[6] = ram + 0x20
        image = struct.pack("<11I", *words)
        self.assertEqual(program.static_constructors(image, ram),
                         [ram + 0x14] * 2)
        self.assertEqual(program.static_constructors(image[:-4], ram), [])
        self.assertEqual(program.static_constructors(image[12:], ram), [])


class Overlays(unittest.TestCase):
    def test_shared_addresses(self):
        """Two overlays at one address, and calls that fit only one each."""
        base, over = 0x2000000, 0x2100000
        count = 10
        simple = [0xE3A00001, 0xE12FFF1E]           # mov r0, #1; bx lr
        first = simple * count
        inner = over + 4 * len(first) + 8
        first += [0xE92D4010, 0xE1A04000,           # push {r4, lr}; mov r4, r0
                  0xE2840001, 0xE1A00004,           # add r0, r4, #1; mov r0, r4
                  0xE8BD4010, 0xE12FFF1E]
        second = [0xFFFFFFFF] * ((inner - over) // 4) + simple + [0xFFFFFFFF]
        calls = [over + 8 * i for i in range(count + 1)] + [inner]
        code = [0xE92D4010]
        for target in calls:
            here = base + 4 * len(code)
            code.append(0xEB000000 | (target - here - 8 >> 2) & 0xFFFFFF)
        code += [0xE8BD4010, 0xE12FFF1E]

        def module(name, at, words, **more):
            return analyze.Module(name, at, struct.pack(
                "<%dI" % len(words), *words), **more)
        main = module("main", base, code, seeds=[(base, False)])
        release = analyze.Release([main, module("ov000", over, first),
                                   module("ov001", over, second)])
        release.run()
        self.assertEqual(release.owner(over, main).name, "ov000")
        self.assertEqual(release.owner(inner, main).name, "ov001")
        self.assertNotIn(inner, release.modules[1].starts)
        self.assertIn(inner, release.modules[2].starts)


class Twins(unittest.TestCase):
    def test_callers_decide(self):
        """Two functions with the same code, one of them new: only the caller
        shows which is the old one."""
        base = 0x2000000

        def release(twins, called):
            target = base + 16 + 8 * called
            code = [0xE92D4010,                     # push {r4, lr}
                    0xEB000000 | (target - base - 12 >> 2) & 0xFFFFFF,
                    0xE8BD4010, 0xE12FFF1E]         # pop {r4, lr}; bx lr
            code += [0xE3A00001, 0xE12FFF1E] * twins
            seeds = [(base, False)] + [(base + 16 + 8 * i, False)
                                       for i in range(twins)]
            made = analyze.Release([analyze.Module(
                "main", base, struct.pack("<%dI" % len(code), *code),
                seeds=seeds)])
            made.run()
            return made
        found = match.Matcher(release(1, 0), release(2, 1))
        self.assertEqual(found.functions["main", base + 16],
                         ("main", base + 24, True))
        self.assertEqual([f.start for f in found.only_b], [base + 16])


class ChanceStarts(unittest.TestCase):
    def test_joined(self):
        """A number that happens to be an address inside a function does not
        cut it in two; one that points behind its end is a function."""
        base = 0x2000000
        code = [0xE92D4010, 0xE3A04001,             # push {r4, lr}; mov r4, #1
                0xE92D0001, 0xE28DD004,             # push {r0}; add sp, #4
                0xE3540000, 0x1AFFFFFB,             # cmp r4, #0; bne +08
                0xE8BD4010, 0xE12FFF1E,             # pop {r4, lr}; bx lr
                0xE92D4010, 0xE8BD4010, 0xE12FFF1E]
        middle, second = base + 8, base + 32
        module = analyze.Module("main", base, struct.pack(
            "<%dI" % len(code), *code), seeds=[(base, False)])
        module.starts = {}
        release = analyze.Release([module])
        release.run()
        for addr in (middle, base + 20, second):
            module.starts[addr] = False
        module.map[16:22] = module.map[0:1] * 6
        module.join(set())
        self.assertEqual(sorted(module.starts), [base, second])
        module.starts[middle] = False
        module.join({middle})                       # really called: it stays
        self.assertIn(middle, module.starts)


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
