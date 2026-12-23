"""Backwards LZ compression, as used for the ARM9 program and its overlays.

The compressed image is read from its end towards its start so that it can be
expanded in place: the decompressor writes from the (higher) end of the
expanded image downwards and never overtakes its own input.

Layout, from low to high addresses:

    raw prefix      bytes that were left uncompressed (may be empty)
    token stream    read backwards
    padding         0xFF, up to a word boundary
    footer          u32  footer size (incl. padding) << 24 | compressed size
                    u32  expanded size - total compressed size

A flag byte announces eight tokens, most significant bit first. A clear bit is
one literal byte. A set bit is a two-byte copy: length - 3 in the top four
bits, distance - 3 in the low twelve.

The low end of an image may be left raw so that expanding in place never
overwrites input that is still to be read.

compress() reproduces the encoder that built the game: greedy, longest match
first, nearest match on a tie, and never a copy longer than its distance.
"""

import struct

MIN_MATCH = 3
MAX_MATCH = 18
MAX_DISTANCE = 0xFFF + 3


class BlzError(ValueError):
    pass


def footer(data):
    """Return (compressed size, footer size, extra size)."""
    if len(data) < 8:
        raise BlzError("too short for a compression footer")
    word, extra = struct.unpack_from("<Ii", data, len(data) - 8)
    size, head = word & 0xFFFFFF, word >> 24
    if head < 8 or head > 11 or size > len(data) or size < head:
        raise BlzError("not a valid compression footer")
    return size, head, extra


def decompress(data):
    size, head, extra = footer(data)
    end = len(data)
    pos, stop = end - head, end - size
    want = size + extra
    out = bytearray()           # the expanded image, last byte first
    while pos > stop:
        pos -= 1
        flags = data[pos]
        for bit in (0x80, 0x40, 0x20, 0x10, 8, 4, 2, 1):
            if pos <= stop:
                break
            if flags & bit:
                pos -= 2
                token = data[pos + 1] << 8 | data[pos]
                length, dist = (token >> 12) + 3, (token & 0xFFF) + 3
                if dist > len(out):
                    raise BlzError("copy from beyond the end of the image")
                start = len(out) - dist
                for i in range(start, start + length):
                    out.append(out[i])
            else:
                pos -= 1
                out.append(data[pos])
    if len(out) != want:
        raise BlzError("expanded to %#x bytes, footer says %#x"
                       % (len(out), want))
    out.reverse()
    return bytes(data[:stop]) + bytes(out)


def _encode(rev):
    """Encode a reversed image. Yields one bytes object per token."""
    size, pos = len(rev), 0
    rfind = rev.rfind
    while pos < size:
        low = max(0, pos - MAX_DISTANCE)
        best, where, high = 0, 0, pos
        limit = min(MAX_MATCH, size - pos)
        length = MIN_MATCH
        while length <= limit:
            # The match has to end before pos: no overlapping copies.
            found = rfind(rev[pos:pos + length], low, high)
            if found < 0:
                break
            best, where = length, found
            length += 1
            high = min(pos, found + length)
        if best:
            token = (best - 3) << 12 | (pos - where - 3)
            yield True, bytes((token >> 8, token & 0xFF)), best
            pos += best
        else:
            yield False, rev[pos:pos + 1], 1
            pos += 1


def compress(data, keep=0):
    """Compress data[keep:], leaving the first `keep` bytes as they are."""
    data = bytes(data)
    rev = data[keep:][::-1]
    out = bytearray()           # the token stream, last byte first
    count = flag_at = 0
    # Expanding in place only works while the write position stays above the
    # read position. marks holds (stream length, plain bytes left) after
    # each token; the stream is cut at the first token from which the
    # rest of the stream would be longer than the bytes it stands for. The last
    # flag byte is not cleaned up: it still announces the tokens cut away.
    left, marks = len(rev), []
    for is_copy, raw, length in _encode(rev):
        if count % 8 == 0:
            flag_at = len(out)
            out.append(0)
        if is_copy:
            out[flag_at] |= 0x80 >> (count % 8)
        out += raw
        count += 1
        left -= length
        marks.append((len(out), left))
    for cut, cut_left in marks:
        if cut + cut_left < len(out):
            del out[cut:]
            keep += cut_left
            break
    out.reverse()
    body = bytes(out)
    pad = -(keep + len(body)) % 4
    size = len(body) + pad + 8
    extra = len(data) - keep - size
    return (bytes(data[:keep]) + body + b"\xFF" * pad
            + struct.pack("<II", (pad + 8) << 24 | size, extra & 0xFFFFFFFF))
