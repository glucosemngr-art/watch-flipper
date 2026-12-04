"""Draw the PNG app icons (no dependencies). Run: python tools/make_icons.py"""
import math
import os
import struct
import zlib

BG, RING, HAND = (0x12, 0x14, 0x17), (0x5c, 0xd0, 0x8b), (0xe9, 0xec, 0xf0)


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def pixel(x, y, n):
    u, v = x / n * 64, y / n * 64
    r = math.hypot(u - 32, v - 32)
    if abs(r - 19) <= 2.5:
        return RING
    if min(seg_dist(u, v, 32, 21, 32, 33), seg_dist(u, v, 32, 33, 40, 38)) <= 2:
        return HAND
    return BG


def png(n, path):
    rows = b"".join(b"\x00" + b"".join(bytes(pixel(x + .5, y + .5, n)) for x in range(n)) for y in range(n))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(data)


here = os.path.join(os.path.dirname(__file__), "..", "docs")
png(180, os.path.join(here, "icon-180.png"))
png(512, os.path.join(here, "icon-512.png"))
print("icons written")
