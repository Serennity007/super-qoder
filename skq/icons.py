"""生成 super-qoder 的图标（纯标准库，零依赖）。

托盘和快捷方式都需要一个 .ico；这里直接按像素画：圆角方块 + 斜向渐变 + 白色闪电，
超采样做抗锯齿，再按 ICO 规范打包。顺带能导出 PNG，方便肉眼检查。
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

SIZES = (16, 20, 24, 32, 40, 48, 64)

C1 = (124, 92, 255)   # #7C5CFF
C2 = (34, 211, 238)   # #22D3EE
BOLT = (
    (0.560, 0.060),
    (0.265, 0.545),
    (0.455, 0.545),
    (0.395, 0.940),
    (0.740, 0.415),
    (0.520, 0.415),
)
SS = 4  # 超采样倍数


def _inside_round_rect(x: float, y: float, radius: float) -> bool:
    """x/y 归一化到 [0,1]，圆角半径也是归一化值。"""
    if x < 0 or y < 0 or x > 1 or y > 1:
        return False
    r = radius
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    dx, dy = x - cx, y - cy
    return dx * dx + dy * dy <= r * r


def _inside_bolt(x: float, y: float) -> bool:
    inside = False
    n = len(BOLT)
    for i in range(n):
        x1, y1 = BOLT[i]
        x2, y2 = BOLT[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = (x2 - x1) * (y - y1) / (y2 - y1 + 1e-12) + x1
            if x < xin:
                inside = not inside
    return inside


def _render(size: int) -> list[list[tuple[int, int, int, int]]]:
    """返回自上而下的 RGBA 行。"""
    radius = 0.235
    n = size * SS
    rows = []
    for py in range(size):
        row = []
        for px in range(size):
            acc_a = 0
            acc_r = acc_g = acc_b = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = (px * SS + sx + 0.5) / n
                    y = (py * SS + sy + 0.5) / n
                    if not _inside_round_rect(x, y, radius):
                        continue
                    t = min(1.0, max(0.0, (x + y) / 2))
                    r = int(C1[0] + (C2[0] - C1[0]) * t)
                    g = int(C1[1] + (C2[1] - C1[1]) * t)
                    b = int(C1[2] + (C2[2] - C1[2]) * t)
                    if _inside_bolt(x, y):
                        r = g = b = 255
                    acc_r += r
                    acc_g += g
                    acc_b += b
                    acc_a += 1
            total = SS * SS
            if acc_a == 0:
                row.append((0, 0, 0, 0))
            else:
                row.append((
                    acc_r // acc_a,
                    acc_g // acc_a,
                    acc_b // acc_a,
                    int(round(255 * acc_a / total)),
                ))
        rows.append(row)
    return rows


def _ico_bytes() -> bytes:
    images = []
    for size in SIZES:
        rows = _render(size)
        # XOR 位图：BGRA，自下而上
        pixels = bytearray()
        for row in reversed(rows):
            for (r, g, b, a) in row:
                pixels += bytes((b, g, r, a))
        # AND 掩码：1bpp，行按 4 字节对齐
        mask_row_bytes = ((size + 31) // 32) * 4
        mask = bytearray()
        for row in reversed(rows):
            bits = bytearray(mask_row_bytes)
            for x, (_r, _g, _b, a) in enumerate(row):
                if a == 0:
                    bits[x // 8] |= 0x80 >> (x % 8)
            mask += bits
        header = struct.pack(
            "<IiiHHIIiiII",
            40, size, size * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0,
        )
        images.append((size, header + bytes(pixels) + bytes(mask)))

    out = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, data in images:
        out += struct.pack("<BBBBHHII", size if size < 256 else 0, size if size < 256 else 0,
                           0, 0, 1, 32, len(data), offset)
        offset += len(data)
    for _size, data in images:
        out += data
    return bytes(out)


def _png_bytes(size: int = 128) -> bytes:
    rows = _render(size)
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for (r, g, b, a) in row:
            raw += bytes((r, g, b, a))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def ensure_icon(directory: Path) -> Path:
    path = Path(directory) / "super-qoder.ico"
    if not path.is_file() or path.stat().st_size < 1000:
        path.write_bytes(_ico_bytes())
    return path


def write_png(path: Path, size: int = 128) -> Path:
    Path(path).write_bytes(_png_bytes(size))
    return Path(path)


if __name__ == "__main__":
    import sys

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else Path(".")
    ico = ensure_icon(out)
    print("ico:", ico, ico.stat().st_size, "bytes")
    if "--png" in sys.argv:
        png = write_png(out / "icon-preview.png", 160)
        print("png:", png, png.stat().st_size, "bytes")
