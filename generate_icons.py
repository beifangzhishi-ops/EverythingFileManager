"""Generate the PWA's folder/search icon using only the standard library."""
import struct
import zlib
from pathlib import Path


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def icon(size):
    def pixel(x, y):
        if (x - 0.615)**2 + (y - 0.545)**2 <= 0.115**2:
            if (x - 0.615)**2 + (y - 0.545)**2 >= 0.075**2:
                return (40, 91, 214)
        if 0.675 < x < 0.77 and abs(y - x + 0.07) < 0.025:
            return (40, 91, 214)
        if (0.19 <= x <= 0.81 and 0.39 <= y <= 0.73) or (0.19 <= x <= 0.46 and 0.30 <= y < 0.39):
            return (255, 255, 255)
        return (40, 91, 214)

    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            raw.extend(pixel((x + .5) / size, (y + .5) / size))
    return (b"\x89PNG\r\n\x1a\n" +
            png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) +
            png_chunk(b"IDAT", zlib.compress(raw)) + png_chunk(b"IEND", b""))


if __name__ == "__main__":
    for size in (192, 512, 180):
        Path(__file__).with_name(f"icon-{size}.png").write_bytes(icon(size))
