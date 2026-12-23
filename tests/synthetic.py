"""Random cartridge images with the structure the tools expect, so that the
whole pipeline can be tested without any game."""

import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))

import arm      # noqa: E402
import blz      # noqa: E402
import ndsrom   # noqa: E402

RET, PUSH, POP = 0xE12FFF1E, 0xE92D4010, 0xE8BD8010


def body(rng, v5, count):
    """Straight-line instructions that decode and do not touch pc."""
    out = []
    while len(out) < count:
        word = 0xE << 28 | rng.getrandbits(26)
        ins = arm.decode_arm(word, 0, v5)
        if ins and ins[1] == arm.NEXT and "pc" not in ins[0] \
                and not ins[0].startswith(("svc", "rsc", "msr", "mcr", "mrc")):
            out.append(word)
    return out


def functions(rng, base, count, v5, targets=()):
    """Functions that call each other. Returns (words, entry addresses)."""
    sizes = [rng.randrange(3, 30) for _ in range(count)]
    starts, at = [], base
    for size in sizes:
        starts.append(at)
        at += 4 * (size + 5)
    words = []
    for start, size in zip(starts, sizes):
        code = [PUSH] + body(rng, v5, size)
        here = start + 4 * len(code)
        target = rng.choice(list(targets) + starts)
        code.append(0xEB000000 | ((target - here - 8) >> 2) & 0xFFFFFF)
        literal = start + 4 * (size + 4)
        code.append(0xE59F0000 | literal - (start + 4 * len(code)) - 8)
        code.append(POP)
        code.append(rng.choice(starts + [rng.getrandbits(31)]))
        words += code
    return words, starts


def pack(words):
    return struct.pack("<%dI" % len(words), *words)


def data(rng, size):
    """Compressible filler."""
    out = bytearray()
    while len(out) < size:
        out += rng.choice((bytes(rng.randrange(1, 40)), rng.randbytes(rng.randrange(1, 30)),
                           bytes(out[-20:]), b"some text\0"))
    return bytes(out[:size])


def make_rom(seed):
    rng = random.Random(seed)
    ram, itcm, dtcm = 0x02004000, 0x01FF8000, 0x023C0000
    # ARM9: filler, start-up code, parameters, code, data, then the blocks
    # for tightly coupled memory and their list.
    fast, fast_starts = functions(rng, itcm, 12, True)
    code_at = ram + 0x900
    main, starts = functions(rng, code_at, 150, True, fast_starts)
    image = bytearray(rng.randbytes(0x800))
    image += pack([PUSH, 0xEB000000 | (code_at - ram - 0x804 - 8) >> 2, POP])
    image += bytes(0x900 - len(image))
    image += pack(main) + data(rng, 0x6000) + pack(rng.sample(starts, 20))
    source = ram + len(image)
    image += pack(fast) + bytes(0x20)
    listing = ram + len(image)
    image += pack([itcm, len(fast) * 4, 0, dtcm, 0x20, 0x40])
    bss_end = source + 0x1000
    params = 0x880
    stored_size = 0
    for _ in range(2):          # the size field is inside the raw part
        struct.pack_into("<7I", image, params, listing, listing + 24, source,
                         source, bss_end, stored_size and ram + stored_size, 0x1000001)
        arm9 = blz.compress(bytes(image), 0x1000)
        stored_size = len(arm9)
    # ARM7: one tiny program and two blocks it copies.
    ram7 = 0x02380000
    wram, _ = functions(rng, 0x037F8000, 30, False)
    high, _ = functions(rng, 0x027C0000, 20, False)
    head = [PUSH, POP] + [0] * 8
    total = 4 * (len(head) + len(wram) + len(high)) + 24
    head[3:8] = [ram7 + total - 24, ram7 + total, ram7 + 40, ram7 + 40, ram7 + 40]
    arm7 = pack(head + wram + high + [0x037F8000, len(wram) * 4, 16,
                                      0x027C0000, len(high) * 4, 0])
    # Overlays sharing addresses.
    overlays, records = [], []
    for i in range(6):
        base = bss_end if i < 3 else bss_end + 0x4000
        code, own = functions(rng, base, 25, True, starts)
        plain = pack(code)
        ctor = base + len(plain)
        plain += pack([own[0], 0]) + data(rng, rng.randrange(0x100, 0x900) & ~3)
        raw = blz.compress(plain)
        overlays.append(raw)
        records.append(struct.pack("<8I", i, base, len(plain), 0x40, ctor, ctor + 4,
                                   i, 1 << 24 | len(raw)))
    files = [data(rng, rng.randrange(1, 900)) for _ in range(9)]
    names = b"".join(bytes([6]) + b"file%02d" % i for i in range(9)) + b"\0"
    fnt = struct.pack("<IHH", 8, len(overlays), 1) + names
    out = bytearray(ndsrom.HEADER_SIZE)
    where = {}

    def put(key, raw, align=4):
        out.extend(b"\xFF" * (-len(out) % align))
        where[key] = len(out)
        out.extend(raw)

    put("arm9", arm9 + struct.pack("<3I", ndsrom.PARAMS_MAGIC, params, 0), 0x200)
    put("ovt", b"".join(records))
    for i, raw in enumerate(overlays):
        put(i, raw)
    put("arm7", arm7, 0x200)
    put("fnt", fnt)
    put("fat", bytes(8 * (len(overlays) + len(files))))
    put("banner", struct.pack("<H", 1) + bytes(0x83E), 0x200)
    for i, raw in enumerate(files):
        put(len(overlays) + i, raw, 4 if i else 0x200)
    for i, raw in enumerate(overlays + files):
        struct.pack_into("<2I", out, where["fat"] + 8 * i, where[i], where[i] + len(raw))
    struct.pack_into("<14I", out, 0x20,
                     where["arm9"], ram + 0x800, ram, len(arm9),
                     where["arm7"], ram7, ram7, len(arm7),
                     where["fnt"], len(fnt), where["fat"], 8 * (len(overlays) + len(files)),
                     where["ovt"], 32 * len(overlays))
    out[:16] = b"SYNTHETIC\0\0\0TEST"
    struct.pack_into("<I", out, 0x68, where["banner"])
    struct.pack_into("<I", out, 0x80, len(out))
    struct.pack_into("<H", out, 0x15E, ndsrom.crc16(out[:0x15E]))
    out += b"\xFF" * (-len(out) % 0x20000)
    return bytes(out)
