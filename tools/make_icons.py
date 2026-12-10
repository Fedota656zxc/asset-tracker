"""Рисует иконки приложения (PNG) без сторонних библиотек: тёмно-синий фон как у карты капитала
и белый график из логотипа в шапке.

python tools/make_icons.py  ->  icons/icon-180.png, icon-192.png, icon-512.png, icon-maskable-512.png"""
import math, os, struct, zlib

D = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'icons')
NAVY1, NAVY2, GLOW = (0x0d, 0x1f, 0x3c), (0x1b, 0x3b, 0x6f), (0x2d, 0x5b, 0xa8)
PATH = [(4, 18), (9, 12), (13, 15), (20, 6)]          # логотип, viewBox 24×24
STROKE = 2.2

def mix(a, b, t): return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))

def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)

def render(size, art):
    """art — доля стороны иконки под логотип (для maskable меньше: края обрезаются)."""
    scale = size * art / 24
    off = (size - 24 * scale) / 2
    pts = [(off + x * scale, off + y * scale + scale * 0.5) for x, y in PATH]   # чуть ниже центра — визуально ровнее
    half = STROKE * scale / 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            cx, cy = x + 0.5, y + 0.5
            t = (cx + cy) / (2 * size)                                         # 135°, как в .logo
            c = mix(NAVY2, NAVY1, t)
            g = max(0, 1 - math.hypot(cx - size, cy) / (size * 0.9)) * 0.55    # свечение справа сверху, как у карты
            c = mix(c, GLOW, g)
            d = min(seg_dist(cx, cy, *pts[i], *pts[i + 1]) for i in range(len(pts) - 1))
            a = max(0, min(1, half + 0.5 - d))
            c = mix(c, (255, 255, 255), a)
            row += bytes(round(v) for v in c)
        rows.append(bytes(row))
    raw = zlib.compress(b''.join(rows), 9)
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', raw) + chunk(b'IEND', b''))

if __name__ == '__main__':
    os.makedirs(D, exist_ok=True)
    for name, size, art in [('icon-180.png', 180, .6), ('icon-192.png', 192, .6),
                            ('icon-512.png', 512, .6), ('icon-maskable-512.png', 512, .5)]:
        open(os.path.join(D, name), 'wb').write(render(size, art))
        print(name)
