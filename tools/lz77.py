"""The LZ77 container most data files are stored in.

"LZ77", then a word with 0x10 in the low byte and the expanded size above it,
then the stream in the format the console's BIOS expands: a flag byte for
eight blocks, most significant bit first; 0 = literal byte, 1 = copy of
length (n >> 4) + 3 from distance (12 bits) + 1.
"""

import struct

MAGIC = b"LZ77"


class Lz77Error(ValueError):
    pass


def is_packed(data):
    return data[:4] == MAGIC and data[4:5] == b"\x10"


def expand_stream(data, at=0):
    """Expand a bare BIOS-format stream starting at data[at]."""
    head = struct.unpack_from("<I", data, at)[0]
    if head & 0xFF != 0x10:
        raise Lz77Error("not an LZ77 stream")
    size, pos, out = head >> 8, at + 4, bytearray()
    while len(out) < size:
        flags = data[pos]
        pos += 1
        for bit in (0x80, 0x40, 0x20, 0x10, 8, 4, 2, 1):
            if len(out) >= size:
                break
            if flags & bit:
                first, second = data[pos], data[pos + 1]
                pos += 2
                start = len(out) - ((first & 15) << 8 | second) - 1
                if start < 0:
                    raise Lz77Error("copy from before the start")
                for i in range(start, start + (first >> 4) + 3):
                    out.append(out[i])
            else:
                out.append(data[pos])
                pos += 1
    return bytes(out[:size])


def load(data):
    """Return the plain contents of a file, packed or not."""
    return expand_stream(data, 4) if is_packed(data) else bytes(data)
