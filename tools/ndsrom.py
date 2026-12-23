"""Read, take apart and put back together a Nintendo DS cartridge image."""

import struct

import blz

HEADER_SIZE = 0x4000
BANNER_SIZES = {1: 0x840, 2: 0x940, 3: 0xA40}   # by version: one title more each
PARAMS_MAGIC = 0xDEC00621
OVERLAY_COMPRESSED = 1 << 24


def crc16(data, crc=0xFFFF):
    table = crc16.table
    for byte in data:
        crc = crc >> 8 ^ table[(crc ^ byte) & 0xFF]
    return crc


def _crc_table():
    table = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
        table.append(value)
    return table


crc16.table = _crc_table()


class RomError(ValueError):
    pass


class Overlay:
    __slots__ = ("index", "ram", "size", "bss", "init_start", "init_end",
                 "file_id", "flags", "raw")

    def __init__(self, record, raw):
        (self.index, self.ram, self.size, self.bss, self.init_start,
         self.init_end, self.file_id, self.flags) = struct.unpack("<8I", record)
        self.raw = raw

    @property
    def compressed(self):
        return bool(self.flags & OVERLAY_COMPRESSED)

    def expanded(self):
        data = blz.decompress(self.raw) if self.compressed else self.raw
        if len(data) != self.size:
            raise RomError("overlay %d has the wrong size" % self.index)
        return data

    def record(self):
        return struct.pack("<8I", self.index, self.ram, self.size, self.bss,
                           self.init_start, self.init_end, self.file_id,
                           self.flags)


class Rom:
    """Views on the parts of a cartridge image."""

    def __init__(self, data):
        self.data = data
        if len(data) < HEADER_SIZE:
            raise RomError("file is too small to be a cartridge image")
        u32 = lambda at: struct.unpack_from("<I", data, at)[0]  # noqa: E731
        self.title = data[:12].rstrip(b"\0").decode("ascii", "replace")
        self.code = data[12:16].decode("ascii", "replace")
        self.revision = data[0x1E]
        if crc16(data[:0x15E]) != struct.unpack_from("<H", data, 0x15E)[0]:
            raise RomError("header checksum is wrong")
        (self.arm9_offset, self.arm9_entry, self.arm9_ram, self.arm9_size,
         self.arm7_offset, self.arm7_entry, self.arm7_ram, self.arm7_size,
         self.fnt_offset, self.fnt_size, self.fat_offset, self.fat_size,
         self.ovt_offset, self.ovt_size) = struct.unpack_from("<14I", data, 0x20)
        self.banner_offset = u32(0x68)
        version, = struct.unpack_from("<H", data, self.banner_offset)
        self.banner_size = BANNER_SIZES.get(version, 0x840)
        self.used_size = u32(0x80)
        self.fat = [struct.unpack_from("<2I", data, self.fat_offset + i)
                    for i in range(0, self.fat_size, 8)]
        self.overlays = []
        for at in range(self.ovt_offset, self.ovt_offset + self.ovt_size, 32):
            record = data[at:at + 32]
            start, end = self.fat[struct.unpack_from("<I", record, 24)[0]]
            self.overlays.append(Overlay(record, data[start:end]))

    # -- programs ---------------------------------------------------------

    def arm9_raw(self):
        return self.data[self.arm9_offset:self.arm9_offset + self.arm9_size]

    def arm9_footer(self):
        """The three words behind the ARM9 program: magic, params, hash slot."""
        at = self.arm9_offset + self.arm9_size
        words = struct.unpack_from("<3I", self.data, at)
        return words if words[0] == PARAMS_MAGIC else None

    def arm9_params(self):
        """(offset of the parameter block, its first seven words)."""
        words = self.arm9_footer()
        if not words:
            raise RomError("no parameter block announced behind the ARM9 program")
        raw = self.arm9_raw()
        return words[1], struct.unpack_from("<7I", raw, words[1])

    def arm9_expanded(self):
        raw = self.arm9_raw()
        return blz.decompress(raw) if self.arm9_params()[1][5] else raw

    def arm9_keep(self):
        """How much of the start of the program is exempt from compression."""
        raw = self.arm9_raw()
        return len(raw) - blz.footer(raw)[0] if self.arm9_params()[1][5] else None

    def arm7_raw(self):
        return self.data[self.arm7_offset:self.arm7_offset + self.arm7_size]

    # -- file system ------------------------------------------------------

    def file(self, index):
        start, end = self.fat[index]
        return self.data[start:end]

    def names(self):
        """{file id: path} from the file name table."""
        base, data, found = self.fnt_offset, self.data, {}

        def walk(directory, prefix):
            sub, first, _ = struct.unpack_from(
                "<IHH", data, base + (directory & 0xFFF) * 8)
            at = base + sub
            while data[at]:
                kind, length = data[at] & 0x80, data[at] & 0x7F
                name = data[at + 1:at + 1 + length].decode("shift_jis")
                at += 1 + length
                if kind:
                    child = struct.unpack_from("<H", data, at)[0]
                    at += 2
                    walk(child, prefix + name + "/")
                else:
                    found[first] = prefix + name
                    first += 1

        walk(0xF000, "")
        return found

    # -- putting it back together -----------------------------------------

    def parts(self):
        """Every part of the image in the order it is stored:
        (name, offset, size). Files are named by their number."""
        out = [("header", 0, HEADER_SIZE),
               ("arm9", self.arm9_offset,
                self.arm9_size + (12 if self.arm9_footer() else 0)),
               ("ovt", self.ovt_offset, self.ovt_size),
               ("arm7", self.arm7_offset, self.arm7_size),
               ("fnt", self.fnt_offset, self.fnt_size),
               ("fat", self.fat_offset, self.fat_size),
               ("banner", self.banner_offset, self.banner_size)]
        out += [(index, start, end - start)
                for index, (start, end) in enumerate(self.fat)]
        out.sort(key=lambda part: (part[1], part[1] + part[2]))
        return out

    def signature(self):
        """Bytes behind the used area: a signature on most releases."""
        tail = self.data[self.used_size:]
        return tail[:0x88] if tail[:2] == b"ac" else b""


def rebuild(rom, arm9, arm7, overlays):
    """Lay out a cartridge image from new programs.

    arm9 (compressed, without footer), arm7 and overlays (a list of stored
    images) replace the ones in rom; all other parts are carried over. Every
    offset, size and the header checksum are computed again.
    """
    order = rom.parts()
    old_fat = {i: rom.file(i) for i in range(len(rom.fat))}
    for overlay, raw in zip(rom.overlays, overlays):
        old_fat[overlay.file_id] = raw
    footer = rom.arm9_footer()
    pieces = {
        "arm9": arm9 + (struct.pack("<3I", *footer) if footer else b""),
        "arm7": arm7, "fnt": rom.data[rom.fnt_offset:rom.fnt_offset + rom.fnt_size],
        "fat": bytes(rom.fat_size), "ovt": bytes(rom.ovt_size),
        "banner": rom.data[rom.banner_offset:rom.banner_offset + rom.banner_size]}
    pieces.update(old_fat)
    out, where = bytearray(rom.data[:HEADER_SIZE]), {}
    previous = None
    for name, _, _ in order[1:]:
        # The programs, the banner and the block of data files start on a
        # card page, everything else on a word.
        align = 0x200 if name in ("arm9", "arm7", "banner") \
            or previous == "banner" else 4
        previous = name
        out += b"\xFF" * (-len(out) % align)
        where[name] = len(out)
        out += pieces[name]
    used = len(out)
    for i in range(len(rom.fat)):
        struct.pack_into("<2I", out, where["fat"] + 8 * i,
                         where[i], where[i] + len(pieces[i]))
    for i, (overlay, raw) in enumerate(zip(rom.overlays, overlays)):
        record = bytearray(overlay.record())
        if overlay.compressed:
            struct.pack_into("<I", record, 28, overlay.flags & 0xFF000000 | len(raw))
        out[where["ovt"] + 32 * i:where["ovt"] + 32 * i + 32] = record
    struct.pack_into("<I", out, 0x20, where["arm9"])
    struct.pack_into("<I", out, 0x2C, len(arm9))
    struct.pack_into("<I", out, 0x30, where["arm7"])
    struct.pack_into("<I", out, 0x3C, len(arm7))
    struct.pack_into("<I", out, 0x40, where["fnt"])
    struct.pack_into("<I", out, 0x48, where["fat"])
    struct.pack_into("<I", out, 0x50, where["ovt"])
    struct.pack_into("<I", out, 0x68, where["banner"])
    struct.pack_into("<I", out, 0x80, used)
    struct.pack_into("<H", out, 0x15E, crc16(out[:0x15E]))
    out += rom.signature()
    out += b"\xFF" * (len(rom.data) - len(out))
    return bytes(out)
