#!/usr/bin/env python3
"""THE SATURDAY GLOBE - one image summing up Saturday 5 December 2026.

Pure Python standard library. No network, no downloads, no timestamps,
no randomness: two runs produce a byte-identical entry.png.

Renders a broadsheet front page (1024x1024) with its own tiny rasterizer
(rects, circles, polygons, glyph-atlas text) and its own PNG encoder.
Glyphs come from assets_blob.py, rendered at build time from the
Liberation fonts (see gen_assets.py / FONT_LICENSES.md).

Usage:  MAKEFUN_OUTPUT_DIR=out python3 main.py
Writes: $MAKEFUN_OUTPUT_DIR/entry.png
"""
import base64
import binascii
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from assets_blob import BLOB

W, H = 1024, 1024

# ---------------------------------------------------------------- colours
CREAM = (247, 241, 222)
PAPER = (252, 248, 235)
INK = (28, 26, 22)
SOFTINK = (74, 70, 62)
GREY = (120, 114, 100)
RULE = (196, 184, 158)
RED = (178, 39, 30)
BLUE = (31, 78, 121)
OCHRE = (142, 91, 0)
GREEN = (46, 107, 52)
PURPLE = (122, 59, 143)
TEAL = (15, 118, 110)
SLATE = (75, 85, 99)
WHITE = (255, 255, 255)
BLACK = (16, 15, 13)
GOLD = (201, 162, 39)

REGION_COLOUR = {
    "ASIA": RED, "EUROPE": BLUE, "MIDDLE EAST": OCHRE, "AMERICAS": GREEN,
    "AFRICA": PURPLE, "OCEANIA": TEAL, "GLOBAL": SLATE,
}

# ---------------------------------------------------------------- atlas
ATLAS = {}  # font -> {char: (adv, bx, by, w, h, bits-bytes-0/1)}


def _decode_atlas():
    raw = zlib.decompress(base64.b64decode(BLOB))
    assert raw[:6] == b"ATLAS1", "bad atlas magic"
    pos = 6
    nfonts = struct.unpack_from(">H", raw, pos)[0]
    pos += 2
    for _ in range(nfonts):
        nlen = raw[pos]
        pos += 1
        name = raw[pos:pos + nlen].decode("ascii")
        pos += nlen
        pxsize, nglyphs = struct.unpack_from(">HH", raw, pos)
        pos += 4
        glyphs = {}
        for _ in range(nglyphs):
            code, adv, bx, by, gw, gh, nbytes = struct.unpack_from(
                ">IhhhHHH", raw, pos)
            pos += 16
            packed = raw[pos:pos + nbytes]
            pos += nbytes
            bits = bytearray(gw * gh)
            rowbytes = (gw + 7) // 8
            for yy in range(gh):
                for xx in range(gw):
                    if packed[yy * rowbytes + xx // 8] & (1 << (7 - xx % 8)):
                        bits[yy * gw + xx] = 1
            glyphs[chr(code)] = (adv, bx, by, gw, gh, bytes(bits))
        ATLAS[name] = glyphs
    return pxsize


ATLAS_PX = _decode_atlas()
_GLYPH_CACHE = {}


def _axis_weights(src_n, dst_n):
    """Per target index: list of (source index, weight) summing to 1."""
    res = []
    for d in range(dst_n):
        s0 = d * src_n / dst_n
        s1 = (d + 1) * src_n / dst_n
        i0 = int(s0)
        i1 = int(s1)
        ws = []
        if i1 <= i0:
            ws.append((min(i0, src_n - 1), 1.0))
        else:
            ws.append((i0, (i0 + 1 - s0) / (s1 - s0)))
            for i in range(i0 + 1, i1):
                ws.append((i, 1.0 / (s1 - s0)))
            if s1 > i1:
                ws.append((i1, (s1 - i1) / (s1 - s0)))
        res.append(ws)
    return res


def _scaled_glyph(font, size, ch):
    key = (font, size, ch)
    got = _GLYPH_CACHE.get(key)
    if got is not None:
        return got
    glyphs = ATLAS[font]
    g = glyphs.get(ch) or glyphs["?"]
    adv, bx, by, gw, gh, bits = g
    scale = size / ATLAS_PX
    tw = max(1, int(round(gw * scale)))
    th = max(1, int(round(gh * scale)))
    cov = bytearray(tw * th)
    if gw and gh:
        xw = _axis_weights(gw, tw)
        yw = _axis_weights(gh, th)
        for ty in range(th):
            ywrow = yw[ty]
            base = ty * tw
            for tx in range(tw):
                xwrow = xw[tx]
                s = 0.0
                for (sy, wy) in ywrow:
                    row = sy * gw
                    for (sx, wx) in xwrow:
                        if bits[row + sx]:
                            s += wx * wy
                if s > 0.0:
                    cov[base + tx] = 255 if s >= 1.0 else int(s * 255 + 0.5)
    out = (tw, th, bytes(cov), bx * scale, by * scale, adv * scale)
    _GLYPH_CACHE[key] = out
    return out


def text_width(s, font, size):
    total = 0.0
    for ch in s:
        total += _scaled_glyph(font, size, ch)[5]
    return total


def wrap_text(s, font, size, max_w):
    words = s.split(" ")
    lines = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if text_width(trial, font, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- canvas
class Canvas:
    def __init__(self, w, h, bg):
        self.w = w
        self.h = h
        self.buf = bytearray(bytes(bg) * (w * h))

    def _clip(self, x, y, w, h):
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.w, x + w)
        y1 = min(self.h, y + h)
        return x0, y0, x1, y1

    def rect(self, x, y, w, h, c):
        x, y, w, h = int(x), int(y), int(w), int(h)
        x0, y0, x1, y1 = self._clip(x, y, w, h)
        if x1 <= x0 or y1 <= y0:
            return
        fill = bytes(c) * (x1 - x0)
        stride = self.w * 3
        for yy in range(y0, y1):
            o = yy * stride + x0 * 3
            self.buf[o:o + len(fill)] = fill

    def hline(self, x, y, w, c, t=1):
        self.rect(x, y, w, t, c)

    def vline(self, x, y, h, c, t=1):
        self.rect(x, y, t, h, c)

    def circle(self, cx, cy, r, c):
        cx, cy, r = int(cx), int(cy), int(r)
        if r <= 0:
            return
        for dy in range(-r, r + 1):
            dx = int((r * r - dy * dy) ** 0.5)
            self.rect(cx - dx, cy + dy, 2 * dx + 1, 1, c)

    def ellipse(self, cx, cy, rx, ry, c):
        cx, cy, rx, ry = int(cx), int(cy), int(rx), int(ry)
        if rx <= 0 or ry <= 0:
            return
        for dy in range(-ry, ry + 1):
            f = 1.0 - (dy * dy) / float(ry * ry)
            dx = int(rx * (f ** 0.5)) if f > 0 else 0
            self.rect(cx - dx, cy + dy, 2 * dx + 1, 1, c)

    def ring(self, cx, cy, r, c, t=2):
        self.circle(cx, cy, r, c)
        self.circle(cx, cy, r - t, self._bg_at(cx, cy))

    def _bg_at(self, x, y):
        o = (y * self.w + x) * 3
        return tuple(self.buf[o:o + 3])

    def poly(self, pts, c):
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0, y1 = max(0, min(ys)), min(self.h - 1, max(ys))
        n = len(pts)
        for y in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x1, y1p = pts[i]
                x2, y2p = pts[(i + 1) % n]
                if (y1p <= y < y2p) or (y2p <= y < y1p):
                    xs.append(x1 + (y - y1p) * (x2 - x1) / (y2p - y1p))
            if len(xs) < 2:
                continue
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                xa = int(xs[k] + 0.5)
                xb = int(xs[k + 1] + 0.5)
                if xb >= xa:
                    self.rect(xa, y, xb - xa + 1, 1, c)

    def line(self, x1, y1, x2, y2, c):
        dx = abs(x2 - x1)
        dy = -abs(y2 - y1)
        sx = 1 if x1 < x2 else -1
        sy = 1 if y1 < y2 else -1
        err = dx + dy
        x, y = x1, y1
        while True:
            self.rect(x, y, 1, 1, c)
            if x == x2 and y == y2:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x += sx
            if e2 <= dx:
                err += dx
                y += sy

    def thick_line(self, x1, y1, x2, y2, t, c):
        import math
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length == 0:
            self.circle(x1, y1, t // 2, c)
            return
        px, py = -dy / length * t / 2.0, dx / length * t / 2.0
        self.poly([(int(x1 + px), int(y1 + py)), (int(x2 + px), int(y2 + py)),
                   (int(x2 - px), int(y2 - py)), (int(x1 - px), int(y1 - py))], c)

    def rrect(self, x, y, w, h, r, c):
        x, y, w, h, r = int(x), int(y), int(w), int(h), int(r)
        if r <= 0:
            self.rect(x, y, w, h, c)
            return
        r = min(r, w // 2, h // 2)
        self.rect(x + r, y, w - 2 * r, h, c)
        self.rect(x, y + r, w, h - 2 * r, c)
        for cx, cy in ((x + r, y + r), (x + w - r - 1, y + r),
                       (x + r, y + h - r - 1), (x + w - r - 1, y + h - r - 1)):
            self.circle(cx, cy, r, c)

    def star(self, cx, cy, r, c, rot=-90.0):
        import math
        pts = []
        for i in range(10):
            ang = math.radians(rot + i * 36.0)
            rr = r if i % 2 == 0 else r * 0.45
            pts.append((int(cx + rr * math.cos(ang)),
                        int(cy + rr * math.sin(ang))))
        self.poly(pts, c)

    def diamond(self, cx, cy, r, c):
        self.poly([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], c)

    def text(self, x, y_baseline, s, font, size, color, align="l"):
        if align == "c":
            x -= text_width(s, font, size) / 2.0
        elif align == "r":
            x -= text_width(s, font, size)
        pen = float(x)
        W3 = self.w * 3
        cr, cg, cb = color
        for ch in s:
            tw, th, cov, bx, by, adv = _scaled_glyph(font, size, ch)
            gx = int(pen + bx + 0.5)
            gy = int(y_baseline + by + 0.5)
            for ty in range(th):
                yy = gy + ty
                if yy < 0 or yy >= self.h:
                    continue
                row = yy * W3 + gx * 3
                crow = ty * tw
                for tx in range(tw):
                    a = cov[crow + tx]
                    if a == 0:
                        continue
                    xx = gx + tx
                    if xx < 0 or xx >= self.w:
                        continue
                    o = row + tx * 3
                    if a == 255:
                        self.buf[o] = cr
                        self.buf[o + 1] = cg
                        self.buf[o + 2] = cb
                    else:
                        inv = 255 - a
                        self.buf[o] = (cr * a + self.buf[o] * inv) // 255
                        self.buf[o + 1] = (cg * a + self.buf[o + 1] * inv) // 255
                        self.buf[o + 2] = (cb * a + self.buf[o + 2] * inv) // 255
            pen += adv

    def blit_mask(self, layer, x, y, mask):
        """Copy layer pixels where mask (bytes 0/1, layer-sized) is 1."""
        for ly in range(layer.h):
            dy = y + ly
            if dy < 0 or dy >= self.h:
                continue
            for lx in range(layer.w):
                if not mask[ly * layer.w + lx]:
                    continue
                dx = x + lx
                if dx < 0 or dx >= self.w:
                    continue
                so = (ly * layer.w + lx) * 3
                do = (dy * self.w + dx) * 3
                self.buf[do:do + 3] = layer.buf[so:so + 3]


def encode_png(w, h, buf):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += buf[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 6)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", binascii.crc32(tag + data) & 0xffffffff)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", comp) + chunk(b"IEND", b""))


# ---------------------------------------------------------------- flags
def draw_flag(cv, code, x, y):
    """Tiny 16x11 simplified flag at (x, y)."""
    w, h = 16, 11
    if code == "DK":
        cv.rect(x, y, w, h, (198, 12, 48))
        cv.rect(x + 5, y, 2, h, WHITE)
        cv.rect(x, y + 4, w, 2, WHITE)
    elif code == "US":
        for i in range(6):
            cv.rect(x, y + i * 2, w, 1, (178, 34, 52) if i % 2 == 0 else WHITE)
        cv.rect(x, y, 7, 6, (60, 59, 110))
        for dy in (1, 3, 5):
            for dx in (1, 3, 5):
                cv.rect(x + dx, y + dy, 1, 1, WHITE)
    elif code == "RU":
        cv.rect(x, y, w, 4, WHITE)
        cv.rect(x, y + 4, w, 4, (0, 57, 166))
        cv.rect(x, y + 8, w, 3, (213, 0, 50))
    elif code == "UA":
        cv.rect(x, y, w, 6, (0, 91, 187))
        cv.rect(x, y + 6, w, 5, (255, 213, 0))
    elif code == "CU":
        for i in range(5):
            cv.rect(x, y + i * 2 + (0 if i < 2 else 1), w, 2,
                    (0, 82, 165) if i % 2 == 0 else WHITE)
        cv.poly([(x, y), (x, y + h), (x + 8, y + 5)], (207, 20, 43))
        cv.star(x + 3, y + 5, 2, WHITE)
    elif code == "GB":
        cv.rect(x, y, w, h, (0, 36, 125))
        cv.thick_line(x, y, x + w, y + h, 2, WHITE)
        cv.thick_line(x + w, y, x, y + h, 2, WHITE)
        cv.rect(x + 7, y, 2, h, WHITE)
        cv.rect(x, y + 4, w, 2, WHITE)
        cv.rect(x + 7, y, 2, h, (207, 20, 43))
        cv.rect(x, y + 5, w, 1, (207, 20, 43))
    elif code == "FR":
        cv.rect(x, y, 5, h, (0, 85, 164))
        cv.rect(x + 5, y, 6, h, WHITE)
        cv.rect(x + 11, y, 5, h, (239, 65, 53))
    elif code == "CN":
        cv.rect(x, y, w, h, (222, 41, 16))
        cv.star(x + 4, y + 3, 3, (255, 222, 0))
        cv.rect(x + 9, y + 2, 1, 1, (255, 222, 0))
        cv.rect(x + 11, y + 4, 1, 1, (255, 222, 0))
        cv.rect(x + 10, y + 6, 1, 1, (255, 222, 0))
    elif code == "IN":
        cv.rect(x, y, w, 4, (255, 153, 51))
        cv.rect(x, y + 4, w, 3, WHITE)
        cv.rect(x, y + 7, w, 4, (19, 136, 8))
        cv.circle(x + 8, y + 5, 2, (0, 0, 128))
    elif code == "SA":
        cv.rect(x, y, w, h, (0, 122, 61))
        cv.rect(x + 3, y + 3, 10, 1, WHITE)
        cv.rect(x + 4, y + 7, 8, 1, WHITE)
    elif code == "AE":
        cv.rect(x, y, 4, h, (200, 16, 46))
        cv.rect(x + 4, y, w - 4, 4, (0, 122, 61))
        cv.rect(x + 4, y + 4, w - 4, 3, WHITE)
        cv.rect(x + 4, y + 7, w - 4, 4, BLACK)
    elif code == "JP":
        cv.rect(x, y, w, h, WHITE)
        cv.circle(x + 8, y + 5, 3, (188, 0, 45))
    elif code == "ET":
        cv.rect(x, y, w, 4, (7, 137, 48))
        cv.rect(x, y + 4, w, 3, (252, 221, 9))
        cv.rect(x, y + 7, w, 4, (218, 41, 35))
        cv.circle(x + 8, y + 5, 2, (15, 71, 175))
    elif code == "ZA":
        cv.rect(x, y, w, h, WHITE)
        cv.poly([(x, y), (x + 6, y), (x + 10, y + 5), (x + 16, y + 5),
                 (x + 16, y + 6), (x + 10, y + 6), (x + 6, y + 11),
                 (x, y + 11)], GREEN)
        cv.poly([(x, y), (x + 6, y), (x + 10, y + 5), (x, y + 5)], RED)
        cv.poly([(x + 16, y + 6), (x + 10, y + 6), (x + 6, y + 11),
                 (x + 16, y + 11)], BLUE)
        cv.poly([(x, y), (x + 5, y + 5), (x, y + 11)], BLACK)
    elif code == "AU":
        cv.rect(x, y, w, h, (0, 32, 91))
        cv.rect(x, y, 8, 6, (0, 36, 125))
        cv.rect(x + 3, y, 1, 6, WHITE)
        cv.rect(x, y + 2, 8, 1, WHITE)
        cv.rect(x + 12, y + 2, 1, 1, WHITE)
        cv.rect(x + 13, y + 7, 1, 1, WHITE)
        cv.rect(x + 10, y + 8, 1, 1, WHITE)
    elif code == "LB":
        cv.rect(x, y, w, 3, (237, 0, 20))
        cv.rect(x, y + 3, w, 5, WHITE)
        cv.rect(x, y + 8, w, 3, (237, 0, 20))
        cv.poly([(x + 8, y + 3), (x + 6, y + 7), (x + 10, y + 7)], (0, 122, 61))
    elif code == "HK":
        cv.rect(x, y, w, h, (222, 41, 16))
        cv.circle(x + 8, y + 5, 2, WHITE)
        for dx, dy in ((0, -4), (4, -1), (2, 3), (-2, 3), (-4, -1)):
            cv.rect(x + 8 + dx, y + 5 + dy, 1, 1, WHITE)
    elif code == "YE":
        cv.rect(x, y, w, 4, (206, 17, 38))
        cv.rect(x, y + 4, w, 3, WHITE)
        cv.rect(x, y + 7, w, 4, BLACK)
    elif code == "AR":
        cv.rect(x, y, w, 4, (116, 172, 223))
        cv.rect(x, y + 4, w, 3, WHITE)
        cv.rect(x, y + 7, w, 4, (116, 172, 223))
        cv.circle(x + 8, y + 5, 1, (246, 180, 27))
    elif code == "EU":
        cv.rect(x, y, w, h, (0, 51, 153))
        for dx, dy in ((0, -3), (3, -2), (3, 2), (0, 3), (-3, 2), (-3, -2)):
            cv.rect(x + 8 + dx, y + 5 + dy, 1, 1, (255, 204, 0))
    elif code == "SP":
        cv.rect(x, y, w, h, (16, 18, 40))
        cv.circle(x + 10, y + 6, 3, (198, 90, 60))
        cv.rect(x + 3, y + 2, 1, 1, WHITE)
        cv.rect(x + 5, y + 8, 1, 1, WHITE)
        cv.rect(x + 13, y + 3, 1, 1, WHITE)
    else:  # GL - generic globe
        cv.rect(x, y, w, h, (31, 78, 121))
        cv.circle(x + 8, y + 5, 4, (120, 190, 120))
        cv.circle(x + 8, y + 5, 4, (31, 78, 121))
        cv.circle(x + 7, y + 4, 2, (120, 190, 120))


def draw_flag_small(cv, code, x, y, w=13, h=9):
    """Flag scaled down (nearest neighbour) so it fits a 9px brief row."""
    tmp = Canvas(16, 11, CREAM)
    draw_flag(tmp, code, 0, 0)
    for ty in range(h):
        sy = ty * 11 // h
        for tx in range(w):
            sx = tx * 16 // w
            so = (sy * 16 + sx) * 3
            do = ((y + ty) * cv.w + (x + tx)) * 3
            cv.buf[do:do + 3] = tmp.buf[so:so + 3]


# ---------------------------------------------------------------- icons
def draw_icon(cv, kind, x, y, s, fg, bg):
    """Flat  s x s  icon in a tinted rounded square at (x, y)."""
    cv.rrect(x, y, s, s, 7, bg)
    cx, cy = x + s // 2, y + s // 2
    if kind == "mine":
        cv.poly([(cx - 13, cy + 12), (cx - 4, cy - 8), (cx + 4, cy - 12),
                 (cx + 13, cy + 12)], (150, 138, 120))
        cv.circle(cx, cy + 9, 4, BLACK)
        cv.rect(cx - 4, cy + 5, 8, 4, (150, 138, 120))
    elif kind == "atom":
        cv.circle(cx, cy, 3, fg)
        for rx, ry in ((14, 6), (6, 14)):
            cv.ellipse(cx, cy, rx, ry, fg)
            cv.ellipse(cx, cy, rx - 2, ry - 2, bg)
        cv.circle(cx, cy, 3, fg)
    elif kind == "chart":
        cv.line(cx - 13, cy + 10, cx - 13, cy - 12, fg)
        cv.line(cx - 13, cy + 10, cx + 13, cy + 10, fg)
        cv.thick_line(cx - 11, cy - 6, cx - 3, cy + 2, 3, RED)
        cv.thick_line(cx - 3, cy + 2, cx + 4, cy - 2, 3, RED)
        cv.thick_line(cx + 4, cy - 2, cx + 12, cy + 8, 3, RED)
        cv.poly([(cx + 12, cy + 8), (cx + 5, cy + 8), (cx + 12, cy + 1)], RED)
    elif kind == "chip":
        cv.rrect(cx - 10, cy - 10, 20, 20, 3, fg)
        cv.rrect(cx - 5, cy - 5, 10, 10, 2, bg)
        for dx in (-7, 0, 7):
            cv.rect(cx + dx - 1, cy - 14, 2, 4, fg)
            cv.rect(cx + dx - 1, cy + 10, 2, 4, fg)
        for dy in (-7, 0, 7):
            cv.rect(cx - 14, cy + dy - 1, 4, 2, fg)
            cv.rect(cx + 10, cy + dy - 1, 4, 2, fg)
    elif kind == "gavel":
        cv.thick_line(cx - 10, cy + 10, cx + 8, cy - 8, 4, fg)
        cv.thick_line(cx - 2, cy - 12, cx + 12, cy + 2, 7, fg)
        cv.rect(cx - 12, cy + 12, 16, 3, fg)
    elif kind == "pin":
        cv.circle(cx, cy - 3, 9, fg)
        cv.poly([(cx - 8, cy + 2), (cx + 8, cy + 2), (cx, cy + 14)], fg)
        cv.circle(cx, cy - 3, 3, bg)
    elif kind == "tent":
        cv.poly([(cx - 13, cy + 11), (cx, cy - 10), (cx + 13, cy + 11)], fg)
        cv.poly([(cx - 4, cy + 11), (cx, cy + 1), (cx + 4, cy + 11)], bg)
        cv.line(cx - 12, cy - 12, cx - 12, cy - 6, BLUE)
        cv.line(cx + 12, cy - 12, cx + 12, cy - 6, BLUE)
    elif kind == "boat":
        cv.poly([(cx - 12, cy + 2), (cx + 12, cy + 2), (cx + 8, cy + 10),
                 (cx - 8, cy + 10)], fg)
        cv.line(cx, cy + 2, cx, cy - 12, fg)
        cv.poly([(cx, cy - 12), (cx, cy - 2), (cx + 9, cy - 2)], WHITE)
        cv.line(cx - 13, cy + 13, cx + 13, cy + 13, BLUE)
    elif kind == "btc":
        cv.circle(cx, cy, 13, (247, 147, 26))
        cv.text(cx, cy + 6, "B", "sans_b", 17, WHITE, align="c")
    elif kind == "court":
        cv.line(cx, cy - 12, cx, cy + 12, fg)
        cv.line(cx - 12, cy - 10, cx + 12, cy - 10, fg)
        cv.line(cx - 12, cy - 10, cx - 12, cy - 2, fg)
        cv.line(cx + 12, cy - 10, cx + 12, cy - 2, fg)
        cv.poly([(cx - 16, cy - 2), (cx - 8, cy - 2), (cx - 12, cy + 6)], fg)
        cv.poly([(cx + 8, cy - 2), (cx + 16, cy - 2), (cx + 12, cy + 6)], fg)
        cv.rect(cx - 8, cy + 12, 16, 3, fg)


# ---------------------------------------------------------------- hero scenes
def scene_tunnel(w, h):
    cv = Canvas(w, h, (43, 47, 54))
    # dusk sky band + mountains
    cv.rect(0, 0, w, 52, (58, 66, 80))
    cv.poly([(0, 52), (60, 18), (120, 52), (190, 10), (250, 52),
             (316, 30), (316, 52)], (38, 42, 50))
    # tunnel mouth
    cv.ellipse(158, 150, 120, 118, (18, 19, 23))
    cv.rect(38, 62, 240, 88, (18, 19, 23))
    cv.ellipse(158, 62, 120, 40, (58, 62, 70))
    # road
    cv.poly([(38, 150), (278, 150), (250, 108), (66, 108)], (52, 54, 58))
    for i in range(4):
        cv.rect(120 + i * 22, 128, 12, 3, (230, 200, 90))
    # truck
    cv.rect(118, 78, 62, 26, (196, 110, 40))
    cv.rect(180, 84, 22, 20, (220, 140, 60))
    cv.rect(118, 104, 84, 8, (30, 30, 32))
    cv.circle(132, 112, 6, BLACK)
    cv.circle(168, 112, 6, BLACK)
    cv.circle(192, 112, 6, BLACK)
    # fire glow + flames
    cv.circle(150, 74, 30, (230, 90, 20))
    cv.circle(150, 74, 20, (250, 160, 30))
    cv.poly([(138, 82), (146, 52), (152, 72), (160, 46), (166, 72),
             (172, 56), (176, 82)], (255, 200, 40))
    cv.poly([(144, 82), (150, 62), (156, 82)], (255, 240, 150))
    # smoke
    for sx, sy, sr in ((110, 46, 12), (128, 34, 15), (152, 26, 17),
                       (178, 34, 14), (196, 46, 11)):
        cv.circle(sx, sy, sr, (120, 122, 126))
    # warning sign
    cv.poly([(286, 30), (306, 62), (266, 62)], (240, 180, 30))
    cv.text(286, 56, "!", "sans_b", 20, BLACK, align="c")
    return cv


def scene_hormuz(w, h):
    cv = Canvas(w, h, (191, 217, 232))
    cv.circle(268, 26, 20, (240, 200, 90))
    cv.circle(268, 26, 20, (240, 200, 90))
    # clouds
    for cx, cy in ((60, 24), (140, 16), (210, 30)):
        cv.ellipse(cx, cy, 26, 9, WHITE)
    # sea
    cv.rect(0, 92, w, 58, (31, 111, 139))
    cv.rect(0, 92, w, 6, (80, 160, 185))
    for wy in (104, 120, 136):
        for wx in range(0, w, 44):
            cv.thick_line(wx, wy, wx + 22, wy - 5, 2, (150, 205, 225))
    # jet silhouette - slim delta
    cv.poly([(96, 54), (210, 53), (240, 56), (247, 58), (240, 60),
             (210, 61), (96, 58)], (52, 58, 66))
    cv.poly([(150, 54), (174, 36), (184, 54)], (52, 58, 66))
    cv.poly([(150, 60), (174, 78), (184, 60)], (52, 58, 66))
    cv.poly([(98, 54), (90, 44), (106, 54)], (52, 58, 66))
    cv.circle(224, 57, 2, (200, 200, 200))
    # parachute + pilot
    cv.ellipse(84, 64, 16, 8, (230, 90, 20))
    cv.line(66, 66, 84, 92, (60, 60, 60))
    cv.line(102, 66, 84, 92, (60, 60, 60))
    cv.circle(84, 96, 4, (30, 30, 34))
    # drone boat
    cv.poly([(238, 118), (292, 118), (284, 132), (246, 132)], (240, 240, 235))
    cv.rect(258, 106, 4, 12, (60, 60, 64))
    cv.circle(260, 104, 3, RED)
    cv.thick_line(84, 96, 252, 118, 1, WHITE)
    return cv


def scene_kyiv(w, h):
    cv = Canvas(w, h, (168, 178, 190))
    # distant skyline
    cv.rect(0, 62, w, 40, (120, 128, 140))
    for bx, bw, bh in ((8, 34, 34), (52, 26, 44), (88, 40, 30),
                       (230, 30, 40), (268, 36, 32)):
        cv.rect(bx, 102 - bh, bw, bh, (96, 104, 116))
    # main shopping centre
    cv.rect(120, 48, 150, 102, (210, 205, 190))
    cv.rect(120, 48, 150, 10, (160, 40, 40))
    for ry in (66, 84, 102, 120):
        for rx in range(128, 262, 18):
            cv.rect(rx, ry, 12, 10, (70, 110, 150))
    cv.rect(120, 138, 150, 12, (90, 90, 92))
    # explosion burst
    cv.star(252, 52, 34, (255, 170, 30))
    cv.star(252, 52, 22, (255, 220, 90))
    cv.star(252, 52, 12, (255, 240, 180))
    # smoke
    for sx, sy, sr in ((232, 26, 13), (256, 18, 16), (282, 28, 12)):
        cv.circle(sx, sy, sr, (110, 112, 116))
    # debris + ground snow
    cv.rect(0, 150, w, 0, WHITE)
    for dx, dy in ((140, 96), (160, 110), (200, 100), (240, 120)):
        cv.rect(dx, dy, 3, 3, (60, 60, 62))
    return cv


SCENES = {"tunnel": scene_tunnel, "hormuz": scene_hormuz, "kyiv": scene_kyiv}


def arch_mask(w, h, spring=60):
    mask = bytearray(w * h)
    rx, ry = w / 2.0, float(spring)
    cx = w / 2.0
    for ly in range(h):
        for lx in range(w):
            if ly >= spring:
                mask[ly * w + lx] = 1
            else:
                dx = (lx + 0.5 - cx) / rx
                dy = (ly + 0.5 - spring) / ry
                if dx * dx + dy * dy <= 1.0:
                    mask[ly * w + lx] = 1
    return bytes(mask)


# ---------------------------------------------------------------- world map
# (row, col_start, col_end) land spans on a 64x26 equirectangular grid.
LAND_SPANS = [
    (0, 3, 16), (0, 22, 27), (0, 40, 63),
    (1, 2, 18), (1, 22, 27), (1, 34, 63),
    (2, 1, 19), (2, 23, 26), (2, 34, 63),
    (3, 3, 20), (3, 30, 30), (3, 34, 62),
    (4, 4, 20), (4, 30, 31), (4, 32, 62),
    (5, 5, 20), (5, 31, 61),
    (6, 6, 21), (6, 32, 39), (6, 41, 58), (6, 60, 61),
    (7, 7, 21), (7, 32, 38), (7, 41, 57), (7, 60, 60),
    (8, 8, 20), (8, 29, 39), (8, 40, 46), (8, 47, 57),
    (9, 9, 19), (9, 29, 38), (9, 41, 45), (9, 48, 57),
    (10, 11, 20), (10, 29, 38), (10, 42, 45), (10, 49, 56),
    (11, 16, 24), (11, 29, 38), (11, 50, 50), (11, 53, 56),
    (12, 20, 25), (12, 29, 38), (12, 53, 55),
    (13, 20, 25), (13, 30, 37), (13, 49, 56),
    (14, 21, 25), (14, 31, 36), (14, 50, 55), (14, 58, 60),
    (15, 21, 25), (15, 31, 35), (15, 51, 54), (15, 58, 59),
    (16, 21, 25), (16, 32, 35), (16, 52, 58),
    (17, 22, 25), (17, 32, 35), (17, 38, 39), (17, 52, 58),
    (18, 22, 25), (18, 32, 35), (18, 52, 58),
    (19, 22, 24), (19, 33, 35), (19, 53, 57),
    (20, 22, 24), (20, 33, 34), (20, 53, 56),
    (21, 22, 24), (21, 54, 56), (21, 60, 61),
    (22, 22, 23), (22, 60, 60),
    (23, 22, 23),
    (24, 22, 23),
    (25, 22, 22),
]

# (lon, lat) of numbered / dotted story locations.
MAP_POINTS = [
    (118.5, 26.0, "1"), (56.5, 26.5, "2"), (30.5, 50.4, "3"),
    (62.0, 29.0, None), (43.3, 54.9, None), (141.0, -4.0, None),
    (34.5, 31.5, None), (10.0, 34.0, None), (4.3, 52.0, None),
]


def grid_xy(lon, lat, x0, y0, gw, gh):
    col = (lon + 180.0) * 64.0 / 360.0
    row = (80.0 - lat) * 26.0 / 140.0
    return x0 + col * gw / 64.0, y0 + row * gh / 26.0


# ---------------------------------------------------------------- data
HEROES = [
    dict(num="1", place="FUJIAN, CHINA", beat="DISASTER", region="ASIA",
         headline="Tunnel fire kills 26 in Fujian",
         deck=("A truck caught fire late Friday in the Jikeng Tunnel; flames "
               "spread to trapped vehicles and most victims died from smoke "
               "inhalation."),
         why=("China's deadliest tunnel fire in years."),
         tag="REPORTED", stat="26 KILLED", scene="tunnel", field="Disaster"),
    dict(num="2", place="STRAIT OF HORMUZ", beat="DEFENCE", region="MIDDLE EAST",
         headline="US jet down near Hormuz; pilot saved",
         deck=("An F-16 crashed near the Strait of Hormuz; a US drone boat "
               "rescued the pilot off Oman."),
         why=("A rare US loss as Trump weighs strikes on Iran."),
         tag="OFFICIAL", stat="PILOT RESCUED", scene="hormuz", field="Conflict"),
    dict(num="3", place="KYIV, UKRAINE", beat="WAR", region="EUROPE",
         headline="Missile hits Kyiv mall; four dead",
         deck=("A Russian missile struck the Oasis shopping centre in Kyiv, "
               "killing at least four people and wounding 12."),
         why=("Civilian sites keep being hit in Kyiv."),
         tag="REPORTED", stat="4 DEAD · 12 WOUNDED", scene="kyiv",
         field="Conflict"),
]

MIDS = [
    dict(place="REKO DIQ, PAKISTAN", region="ASIA", icon="mine",
         headline="Mine siege in Pakistan",
         deck="Separatists stormed Barrick's mine and seized 30 hostages.",
         chip="30 HOSTAGES", field="Conflict"),
    dict(place="SAROV, RUSSIA", region="EUROPE", icon="atom",
         headline="Blast at Russian nuclear site",
         deck="A blast at the VNIIEF nuclear centre killed five people.",
         chip="5 DEAD", field="Disaster"),
    dict(place="WASHINGTON, US", region="AMERICAS", icon="chart",
         headline="US jobs fall; stocks slide",
         deck="Employers cut 6,000 jobs as US stocks slid sharply.",
         chip="S&P −1.47%", field="Markets"),
    dict(place="SANTA CLARA, US", region="AMERICAS", icon="chip",
         headline="Nvidia filing delayed",
         deck="Nvidia delayed its filing amid a board probe of Huang.",
         chip="FILING LATE", field="Tech"),
    dict(place="WASHINGTON, US", region="AMERICAS", icon="gavel",
         headline="Bolton jailed for six months",
         deck="Bolton gets six months for keeping classified records.",
         chip="6 MONTHS", field="Crime"),
    dict(place="PAPUA, INDONESIA", region="ASIA", icon="pin",
         headline="Papua toll reaches 62",
         deck="Unrest toll hits 62 in Papua, most of them civilians.",
         chip="62 DEAD", field="Conflict"),
    dict(place="GAZA", region="MIDDLE EAST", icon="tent",
         headline="Gaza tents flooded",
         deck="Floods swamped Gaza tents, wrecking over 2,800 shelters.",
         chip="2,800 SHELTERS", field="Disaster"),
    dict(place="TUNISIA", region="AFRICA", icon="boat",
         headline="23 migrants drown off Tunisia",
         deck="At least 23 migrants drowned off Tunisia, four children.",
         chip="23 DEAD", field="Migration"),
    dict(place="GLOBAL MARKETS", region="GLOBAL", icon="btc",
         headline="Bitcoin crashes below $43,000",
         deck="Bitcoin slid below $43,000 in a one-day drop over 16%.",
         chip="−16% IN A DAY", field="Markets"),
    dict(place="THE HAGUE", region="EUROPE", icon="court",
         headline="Duterte on trial at The Hague",
         deck="Duterte faces trial at the ICC over the drug war.",
         chip="ICC TRIAL", field="Crime"),
]

BRIEFS = [
    ("Denmark approves expanded US military access to Greenland", "DK", "EUROPE", "Diplomacy", False),
    ("Abu Dhabi US–Russia–Ukraine talks end with no breakthrough", "AE", "MIDDLE EAST", "Diplomacy", False),
    ("Plane drops leaflets over Havana; Cuba condemns the flight", "CU", "AMERICAS", "Diplomacy", False),
    ("Russia summons UK, French envoys over 'fake' transcript", "RU", "EUROPE", "Diplomacy", False),
    ("Supreme Court lets Fort Hood shooter's execution proceed", "US", "AMERICAS", "Crime", False),
    ("Hezbollah protests turn tense in Beirut", "LB", "MIDDLE EAST", "Politics", False),
    ("Three get life for the Abby Choi murder in Hong Kong", "HK", "ASIA", "Crime", False),
    ("World Bank minerals pact with India and 8 states, $5B by 2031", "IN", "ASIA", "Markets", False),
    ("Houthis hit floating pier at Saudi Arabia's Farasan Port", "SA", "MIDDLE EAST", "Conflict", False),
    ("India to sign an EU free-trade deal in about 10 days", "IN", "ASIA", "Markets", False),
    ("Trump names Mike Waltz press secretary from 1 January", "US", "AMERICAS", "Politics", False),
    ("Trump renames San Bernardino forest after John Wayne", "US", "AMERICAS", "Politics", False),
    ("Kim Jong Un concludes his first state visit to China", "CN", "ASIA", "Diplomacy", False),
    ("Ethiopia's parliament approves a constitutional overhaul", "ET", "AFRICA", "Politics", False),
    ("India's central bank raises the repo rate 50bp to 6%", "IN", "ASIA", "Markets", False),
    ("Four cheetah cubs born at Kuno; India's population now 66", "IN", "ASIA", "Science", False),
    ("Gukesh draws Game 9 vs Sindarov, still trails by two", "IN", "ASIA", "Sport", False),
    ("Pretorius, 20, youngest with centuries in all formats", "ZA", "AFRICA", "Sport", False),
    ("Cesc Fabregas inducted into the Premier League Hall of Fame", "GB", "EUROPE", "Sport", False),
    ("UAE beat Jersey by 8 wickets; Kuwait beat Canada by 3", "AE", "MIDDLE EAST", "Sport", False),
    ("Sydney Sixers Women beat Perth Scorchers by 1 wicket", "AU", "OCEANIA", "Sport", False),
    ("First fully AI-made feature film reaches theatres", "GL", "GLOBAL", "Culture", False),
    ("Cognition raises over $3B at $78B as Citi deploys Devin", "US", "AMERICAS", "Tech", False),
    ("Hidden glaciers found inside Martian craters", "SP", "GLOBAL", "Science", True),
    ("Sei whale moves from endangered to vulnerable on IUCN list", "GL", "GLOBAL", "Science", False),
    ("Post-quantum news sparks panic over computer security", "GL", "GLOBAL", "Tech", True),
    ("Report: China-linked hackers used AI to breach CIA, FBI", "CN", "ASIA", "Tech", True),
    ("UN weather agency warns El Niño is the strongest on record", "GL", "GLOBAL", "Science", False),
    ("Japan scrambles jets as Russian helicopter nears Senkakus", "JP", "ASIA", "Conflict", False),
    ("OECD cuts Argentina's 2026 growth forecast to 0.8%", "AR", "AMERICAS", "Markets", False),
    ("Saudi Arabia approves the world's first purple gold coin", "SA", "MIDDLE EAST", "Markets", False),
    ("India to host first Women's Champions Trophy in 2027", "IN", "ASIA", "Sport", False),
    ("Atiqa Mir becomes first Asian to win FIA Girls on Track award", "IN", "ASIA", "Sport", False),
]

STATS = [
    ("S&P 500", "7,297.07", "−1.47%", False),
    ("NASDAQ", "24,186.78", "−2.37%", False),
    ("NIKKEI 225", "59,944.73", "−2.70%", False),
    ("FTSE 100", "10,976.26", "+0.46%", True),
    ("DAX", "25,917.05", "+0.40%", True),
    ("BRENT CRUDE", "$91.63", "−1.41%", False),
    ("GOLD", "$3,783.3", "+0.33%", True),
    ("BITCOIN", "~$42,000", "−16%", False),
]

SUMMARY = ("A tunnel fire kills 26 in China, a US jet goes down near Hormuz "
           "and Kyiv is struck again — as markets tumble and a mine siege "
           "unfolds in Pakistan.")


# ---------------------------------------------------------------- render
def render():
    cv = Canvas(W, H, CREAM)
    M = 26
    CW = W - 2 * M  # 972

    # ---- dateline
    y = 12
    cv.hline(M, y, CW, INK, 2)
    cv.text(M, y + 15, "SATURDAY 5 DECEMBER 2026", "sans_b", 12, INK)
    cv.text(M + CW // 2, y + 15, "THE WORLD IN ONE PAGE", "sans_b", 12, INK,
            align="c")
    cv.text(M + CW, y + 15, "LATE EDITION · NO. 339", "sans_b", 12, INK,
            align="r")
    cv.hline(M, y + 20, CW, INK, 1)

    # ---- masthead
    my = 94
    cv.diamond(M + 52, my - 26, 6, RED)
    cv.diamond(M + CW - 52, my - 26, 6, RED)
    cv.text(M + CW // 2, my, "THE SATURDAY GLOBE", "serif_b", 62, INK,
            align="c")
    cv.hline(M + 120, my + 8, CW - 240, INK, 2)
    cv.diamond(M + CW // 2, my + 8, 4, GOLD)

    # ---- strip
    n_stories = len(HEROES) + len(MIDS) + len(BRIEFS)
    regions = set([h["region"] for h in HEROES] + [m["region"] for m in MIDS]
                  + [b[2] for b in BRIEFS])
    fields = set([h["field"] for h in HEROES] + [m["field"] for m in MIDS]
                 + [b[3] for b in BRIEFS])
    sy = 118
    cv.rect(M, sy, CW, 24, BLACK)
    strip = ("%d STORIES · %d REGIONS · %d FIELDS · ALL FIRST REPORTED ON "
             "SATURDAY 5 DECEMBER 2026" % (n_stories, len(regions),
                                            len(fields)))
    cv.text(M + CW // 2, sy + 17, strip, "sans_b", 13, WHITE, align="c")

    # ---- summary
    sum_lines = wrap_text(SUMMARY, "serif", 19, CW - 40)
    yy = 170
    for ln in sum_lines:
        cv.text(M + CW // 2, yy, ln, "serif", 19, SOFTINK, align="c")
        yy += 23

    # ---- region tabs
    counts = {}
    for r in [h["region"] for h in HEROES] + [m["region"] for m in MIDS] \
            + [b[2] for b in BRIEFS]:
        counts[r] = counts.get(r, 0) + 1
    order = ["ASIA", "EUROPE", "MIDDLE EAST", "AMERICAS", "AFRICA",
             "OCEANIA", "GLOBAL"]
    tabs = []
    total_w = 0
    for r in order:
        label = "%s · %d" % (r, counts.get(r, 0))
        tw = text_width(label, "sans_b", 11) + 22
        tabs.append((r, label, tw))
        total_w += tw + 8
    total_w -= 8
    tx = M + (CW - total_w) // 2
    ty = 202
    for r, label, tw in tabs:
        cv.rrect(tx, ty, int(tw), 20, 10, REGION_COLOUR[r])
        cv.text(tx + int(tw) // 2, ty + 14, label, "sans_b", 11, WHITE,
                align="c")
        tx += int(tw) + 8

    # ---- stat row
    sty = 232
    cv.hline(M, sty, CW, RULE, 1)
    col_w = CW / len(STATS)
    for i, (label, val, delta, up) in enumerate(STATS):
        cx = M + col_w * i + col_w / 2
        cv.text(cx, sty + 14, label, "sans_b", 9, GREY, align="c")
        cv.text(cx, sty + 36, val, "serif_b", 20, INK, align="c")
        cv.text(cx, sty + 52, delta, "sans_b", 11,
                GREEN if up else RED, align="c")
        if i:
            cv.vline(M + int(col_w * i), sty + 6, 48, RULE, 1)
    cv.hline(M, sty + 60, CW, INK, 2)
    cv.hline(M, sty + 63, CW, INK, 1)

    # ---- heroes
    hy = 304
    hw = 316
    gap = 12
    for i, h in enumerate(HEROES):
        hx = M + i * (hw + gap)
        # scene in arch frame
        layer = SCENES[h["scene"]](hw, 140)
        cv.blit_mask(layer, hx, hy, arch_mask(hw, 140, 58))
        # arch border
        import math
        pts = []
        for k in range(0, 33):
            ang = math.pi + k * math.pi / 32.0
            px = hx + hw / 2.0 + (hw / 2.0) * math.cos(ang)
            py = hy + 58 + 58 * math.sin(ang)
            pts.append((int(px), int(py)))
        for a, b in zip(pts, pts[1:]):
            cv.thick_line(a[0], a[1], b[0], b[1], 2, INK)
        cv.vline(hx, hy + 58, 82, INK, 2)
        cv.vline(hx + hw - 2, hy + 58, 82, INK, 2)
        cv.hline(hx, hy + 138, hw, INK, 2)
        # badge
        cv.circle(hx + 20, hy + 128, 14, RED)
        cv.circle(hx + 20, hy + 128, 14, RED)
        cv.text(hx + 20, hy + 134, h["num"], "sans_b", 16, WHITE, align="c")
        # kicker + tag
        ky = hy + 152
        cv.text(hx, ky, "%s · %s" % (h["place"], h["beat"]), "sans_b", 11,
                REGION_COLOUR[h["region"]])
        tag = h["tag"]
        tagw = text_width(tag, "sans_b", 9) + 12
        cv.rrect(hx + hw - int(tagw), ky - 11, int(tagw), 14, 7,
                 REGION_COLOUR[h["region"]])
        cv.text(hx + hw - int(tagw) // 2, ky + 1, tag, "sans_b", 9, WHITE,
                align="c")
        # headline
        hl = wrap_text(h["headline"], "serif_b", 25, hw)
        yy = ky + 24
        for ln in hl:
            cv.text(hx, yy, ln, "serif_b", 25, INK)
            yy += 26
        # deck
        dl = wrap_text(h["deck"], "sans", 13, hw)
        yy += 2
        for ln in dl:
            cv.text(hx, yy, ln, "sans", 13, SOFTINK)
            yy += 15
        # why it matters
        yy += 6
        cv.text(hx, yy, "WHY IT MATTERS", "sans_b", 10, RED)
        yy += 13
        wl = wrap_text(h["why"], "sans", 12, hw)
        for ln in wl:
            cv.text(hx, yy, ln, "sans", 12, INK)
            yy += 13
        # stat chip
        yy += 8
        cv.hline(hx, yy, hw, RULE, 1)
        cv.text(hx, yy + 13, h["stat"], "sans_b", 12, RED)

    # ---- mids: two rows of five
    mid_y = 626
    mw = 188
    mgap = 8
    row_h = 76
    for idx, m in enumerate(MIDS):
        r, cidx = divmod(idx, 5)
        mx = M + cidx * (mw + mgap)
        myy = mid_y + r * (row_h + 6)
        tint = REGION_COLOUR[m["region"]]
        draw_icon(cv, m["icon"], mx, myy, 34,
                  (40, 40, 40), (233, 226, 205))
        cv.rect(mx, myy, 34, 3, tint)
        hx2 = mx + 42
        hw2 = mw - 42
        cv.text(hx2, myy + 10, m["place"], "sans_b", 8, tint)
        hl = wrap_text(m["headline"], "sans_b", 12, hw2)
        yy = myy + 23
        for ln in hl[:2]:
            cv.text(hx2, yy, ln, "sans_b", 12, INK)
            yy += 13
        dl = wrap_text(m["deck"], "sans", 10, mw)
        yy = myy + 50
        for ln in dl[:2]:
            cv.text(mx, yy, ln, "sans", 10, SOFTINK)
            yy += 12
        cv.text(mx, myy + 74, m["chip"], "sans_b", 10, RED)

    # ---- bottom band: map + briefs
    by = 790
    cv.hline(M, by, CW, INK, 2)
    cv.hline(M, by + 3, CW, INK, 1)
    by += 12
    map_x, map_y, map_w, map_h = M, by, 296, 108
    cv.text(map_x, map_y + 10, "WHERE IT HAPPENED", "sans_b", 11, INK)
    map_y += 16
    for (row, c0, c1) in LAND_SPANS:
        for col in range(c0, c1 + 1):
            px = map_x + (col + 0.5) * map_w / 64.0
            py = map_y + (row + 0.5) * map_h / 26.0
            cv.circle(int(px), int(py), 2, (150, 158, 168))
    for (lon, lat, num) in MAP_POINTS:
        px, py = grid_xy(lon, lat, map_x, map_y, map_w, map_h)
        if num:
            cv.circle(int(px), int(py), 7, RED)
            cv.text(int(px), int(py) + 4, num, "sans_b", 10, WHITE,
                    align="c")
        else:
            cv.circle(int(px), int(py), 3, INK)
    cv.text(map_x, map_y + map_h + 12,
            "1 FUJIAN · 2 HORMUZ · 3 KYIV", "sans_b", 9, GREY)

    # brief list, two columns
    bx0 = M + 316
    col_w = (CW - 316) // 2
    n_left = (len(BRIEFS) + 1) // 2
    for i, (txt, flag, region, field, claim) in enumerate(BRIEFS):
        col = 0 if i < n_left else 1
        row = i if col == 0 else i - n_left
        x = bx0 + col * col_w
        y = by + row * 9
        num = "%d." % (i + 1)
        cv.text(x, y + 7, num, "sans_b", 9, GREY)
        draw_flag_small(cv, flag, x + 20, y)
        tx = x + 38
        avail = col_w - 38 - (34 if claim else 0)
        lines = wrap_text(txt, "sans", 9, avail)
        line = lines[0]
        cv.text(tx, y + 7, line, "sans", 9, INK)
        if claim:
            cw = text_width("CLAIM", "sans_b", 8) + 8
            cv.rrect(x + col_w - int(cw) - 2, y, int(cw), 9, 4, OCHRE)
            cv.text(x + col_w - int(cw) // 2 - 2, y + 7, "CLAIM", "sans_b",
                    8, WHITE, align="c")

    # ---- footer
    fy = 958
    cv.rect(M, fy, CW, 18, RED)
    cv.text(M + CW // 2, fy + 13,
            "DATE CHECK — EVERY STORY ON THIS PAGE WAS FIRST REPORTED ON "
            "SATURDAY 5 DECEMBER 2026", "sans_b", 10, WHITE, align="c")
    fy += 24
    lx = M
    for sq_col, label in ((RED, "OFFICIAL"), (BLUE, "REPORTED"),
                          (OCHRE, "CLAIM")):
        cv.rect(lx, fy + 3, 8, 8, sq_col)
        cv.text(lx + 12, fy + 11, label, "sans_b", 9, SOFTINK)
        lx += 12 + int(text_width(label, "sans_b", 9)) + 14
    cv.text(lx, fy + 11, "— SINGLE SOURCE, UNCONFIRMED", "sans_b", 9, GREY)
    cv.text(M + CW, fy + 11, "SOURCES: INTERNATIONAL WIRES & OFFICIAL "
            "STATEMENTS", "sans_b", 9, SOFTINK, align="r")
    fy += 16
    cv.hline(M, fy, CW, RULE, 1)
    cv.text(M + CW // 2, fy + 11,
            "THE SATURDAY GLOBE · 5 DECEMBER 2026 · PAGE 1 OF 1 · SET IN "
            "LIBERATION SERIF & SANS", "sans_b", 9, GREY, align="c")

    return cv


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output/entry.png")
    if out_dir.endswith(".png"):
        out_dir = os.path.dirname(out_dir) or "."
    os.makedirs(out_dir, exist_ok=True)
    cv = render()
    png = encode_png(W, H, cv.buf)
    path = os.path.join(out_dir, "entry.png")
    with open(path, "wb") as f:
        f.write(png)
    print("wrote %s (%d bytes, %dx%d)" % (path, len(png), W, H))


if __name__ == "__main__":
    main()
