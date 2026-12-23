"""A small PNG writer: 8-bit palette, RGB or RGBA images."""

import struct
import zlib


def _chunk(kind, body):
    return (struct.pack(">I", len(body)) + kind + body
            + struct.pack(">I", zlib.crc32(kind + body)))


def encode(width, height, pixels, palette=None, alpha=None):
    """pixels: bytes, row by row. With a palette (list of (r, g, b)) one byte
    per pixel, and alpha may list the opacity of the first entries. Without
    one, 3 or 4 bytes per pixel, told apart by the length."""
    if not width or not height:
        raise ValueError("empty image")
    depth = len(pixels) // (width * height)
    if len(pixels) != width * height * depth or depth not in (1, 3, 4):
        raise ValueError("pixel data does not fit the image size")
    if (depth == 1) != (palette is not None):
        raise ValueError("palette and pixel format disagree")
    stride = width * depth
    rows = b"".join(b"\0" + bytes(pixels[y * stride:(y + 1) * stride])
                    for y in range(height))
    kind = {1: 3, 3: 2, 4: 6}[depth]
    out = b"\x89PNG\r\n\x1a\n" + _chunk(
        b"IHDR", struct.pack(">IIBBBBB", width, height, 8, kind, 0, 0, 0))
    if palette is not None:
        out += _chunk(b"PLTE", b"".join(bytes(c[:3]) for c in palette))
        if alpha:
            out += _chunk(b"tRNS", bytes(alpha))
    return out + _chunk(b"IDAT", zlib.compress(rows, 6)) + _chunk(b"IEND", b"")


def write(path, width, height, pixels, palette=None, alpha=None):
    with open(path, "wb") as f:
        f.write(encode(width, height, pixels, palette, alpha))


def rgb555(value):
    """Hardware colour (5 bits each, red lowest) to 8-bit (r, g, b)."""
    parts = value & 31, value >> 5 & 31, value >> 10 & 31
    return tuple(c << 3 | c >> 2 for c in parts)
