"""Tiny stdlib-only PNG canvas used to draw simulated sandbox frames.

No Pillow, no numpy: an RGB byte buffer, filled rectangles, a 3x5 pixel font,
and zlib for the PNG encoder. Frames are deliberately schematic and always carry
a "SANDBOX - SIMULATED" watermark so nobody mistakes them for real footage.
"""
import struct
import zlib

FONT = {  # 3x5 glyphs, rows top->bottom, '1' = pixel on
    "A": "010101111101101", "B": "110101110101110", "C": "011100100100011", "D": "110101101101110",
    "E": "111100110100111", "F": "111100110100100", "G": "011100101101011", "H": "101101111101101",
    "I": "111010010010111", "J": "001001001101010", "K": "101101110101101", "L": "100100100100111",
    "M": "101111111101101", "N": "110101101101101", "O": "010101101101010", "P": "110101110100100",
    "Q": "010101101110011", "R": "110101110101101", "S": "011100010001110", "T": "111010010010010",
    "U": "101101101101111", "V": "101101101101010", "W": "101101111111101", "X": "101101010101101",
    "Y": "101101010010010", "Z": "111001010100111",
    "0": "111101101101111", "1": "010110010010111", "2": "110001010100111", "3": "110001010001110",
    "4": "101101111001001", "5": "111100110001110", "6": "011100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001110",
    "$": "011110010011110", ".": "000000000000010", "-": "000000111000000", ":": "000010000010000",
    "/": "001001010100100", "#": "101111101111101", " ": "000000000000000", "%": "101001010100101",
}


class Canvas:
    def __init__(self, w=320, h=180, bg=(20, 24, 30)):
        self.w, self.h = w, h
        self.px = bytearray(bytes(bg) * (w * h))

    def rect(self, x, y, w, h, rgb):
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(self.w, int(x + w)), min(self.h, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(rgb) * (x1 - x0)
        for yy in range(y0, y1):
            i = (yy * self.w + x0) * 3
            self.px[i:i + len(row)] = row

    def frame(self, x, y, w, h, rgb, t=2):
        self.rect(x, y, w, t, rgb); self.rect(x, y + h - t, w, t, rgb)
        self.rect(x, y, t, h, rgb); self.rect(x + w - t, y, t, h, rgb)

    def text(self, x, y, s, rgb, scale=2, bg=None):
        s = str(s).upper()
        if bg is not None:
            self.rect(x - scale, y - scale, len(s) * 4 * scale + scale, 7 * scale, bg)
        for ch in s:
            g = FONT.get(ch, FONT[" "])
            for i, bit in enumerate(g):
                if bit == "1":
                    self.rect(x + (i % 3) * scale, y + (i // 3) * scale, scale, scale, rgb)
            x += 4 * scale

    def png(self):
        raw = b"".join(b"\x00" + bytes(self.px[y * self.w * 3:(y + 1) * self.w * 3]) for y in range(self.h))

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
