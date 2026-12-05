#!/usr/bin/env python3
"""Build-time generator for assets_blob.py.

Renders glyph atlases from the system Liberation fonts with Pillow
(build time only; the entry runtime in main.py is pure stdlib) and
packs them into one zlib+base64 blob.

Run once:  python3 gen_assets.py
Produces:  assets_blob.py  (BLOB = one base64 string)
"""
import base64
import struct
import zlib

from PIL import Image, ImageDraw, ImageFont

FONTS = {
    "serif_b": "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
    "serif": "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "sans_b": "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "sans": "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
}

SIZE = 48

CHARS = [chr(c) for c in range(32, 127)] + list("·—–−×°’“”…≈ñ")


def render_glyph(font, ch):
    """Render one char at a fixed baseline; return (adv, bx, by, w, h, bits).

    bits is a bytes object, row-major 1-bit-per-pixel, MSB first,
    padded to a whole byte per row. bx/by are the bearing of the
    bitmap's top-left corner relative to the pen origin (baseline).
    """
    img = Image.new("L", (120, 120), 0)
    d = ImageDraw.Draw(img)
    d.text((10, 48), ch, font=font, anchor="ls", fill=255)
    adv = int(round(font.getlength(ch)))
    bbox = img.getbbox()
    if bbox is None:
        return adv, 0, 0, 0, 0, b""
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    crop = img.crop(bbox)
    px = crop.load()
    row_bytes = (w + 7) // 8
    out = bytearray()
    for y in range(h):
        byte = 0
        bit = 7
        for x in range(w):
            if px[x, y] > 127:
                byte |= 1 << bit
            bit -= 1
            if bit < 0:
                out.append(byte)
                byte = 0
                bit = 7
        if bit != 7:
            out.append(byte)
    return adv, x0 - 10, y0 - 48, w, h, bytes(out)


def build():
    out = bytearray()
    out += b"ATLAS1"
    out += struct.pack(">H", len(FONTS))
    for name, path in FONTS.items():
        font = ImageFont.truetype(path, SIZE)
        glyphs = []
        for ch in CHARS:
            adv, bx, by, w, h, bits = render_glyph(font, ch)
            glyphs.append((ord(ch), adv, bx, by, w, h, bits))
        nb = name.encode("ascii")
        out += struct.pack(">B", len(nb)) + nb
        out += struct.pack(">HH", SIZE, len(glyphs))
        for code, adv, bx, by, w, h, bits in glyphs:
            out += struct.pack(">IhhhHHH", code, adv, bx, by, w, h, len(bits))
            out += bits
    raw = bytes(out)
    comp = zlib.compress(raw, 9)
    b64 = base64.b64encode(comp).decode("ascii")
    lines = [b64[i:i + 100] for i in range(0, len(b64), 100)]
    body = "\n".join('    "%s"' % ln for ln in lines)
    text = (
        "# Glyph atlas rendered at build time from the Liberation fonts\n"
        "# (SIL Open Font License 1.1, see FONT_LICENSES.md) with Pillow.\n"
        "# Format: b'ATLAS1' + u16 nfonts; per font: u8 namelen, name,\n"
        "# u16 pxsize, u16 nglyphs; per glyph: u32 codepoint, i16 adv,\n"
        "# i16 bx, i16 by, u16 w, u16 h, u16 nbytes, then 1-bit bitmap bytes.\n"
        "# The whole payload is zlib-compressed and base64-encoded.\n"
        "BLOB = (\n" + body + "\n)\n"
    )
    with open("assets_blob.py", "w", encoding="ascii") as f:
        f.write(text)
    print("raw %d bytes -> zlib %d -> b64 %d chars, %d lines"
          % (len(raw), len(comp), len(b64), len(lines)))


if __name__ == "__main__":
    build()
