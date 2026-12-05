"""Make pdf_desk/ui/icon.ico from icon.svg and icon-small.svg.

Run it again whenever either drawing changes:

    python scripts/make_icon.py

Each size is drawn by headless Microsoft Edge (the engine that also shows the app's UI), because the drawings
use an SVG filter for the sheets' soft shadow, which lighter SVG renderers do not draw. Edge takes a screenshot
of a window exactly as large as the icon, on a transparent background. The ICO container is written here by
hand: sizes below 256 as 32-bit bitmaps, 256 as a PNG, which is what Windows expects.
"""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "pdf_desk" / "ui"
SIZES = (16, 20, 24, 32, 40, 48, 64, 256)
SMALL_UP_TO = 24  # Sizes up to this one use the simplified drawing.
PNG_FROM = 256  # Sizes from this one are stored as PNG, the smaller ones as bitmaps.
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PAGE = ("<!doctype html><style>html,body{{margin:0;background:transparent}}img{{display:block}}</style>"
        '<img src="{src}" width="{size}" height="{size}">')


def find_edge() -> Path:
    """Return the path of msedge.exe."""
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        path = Path(os.environ.get(variable, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if path.is_file():
            return path
    raise SystemExit("Microsoft Edge was not found.")


def render(edge: Path, svg: Path, size: int, work: Path) -> bytes:
    """Return the PNG of a drawing at a size, on a transparent background."""
    page, shot = work / f"{size}.html", work / f"{size}.png"
    page.write_text(PAGE.format(src=svg.as_uri(), size=size), encoding="utf-8")
    subprocess.run(
        [str(edge), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
         "--default-background-color=00000000", f"--window-size={size},{size}", f"--screenshot={shot}", page.as_uri()],
        check=True, capture_output=True, timeout=60,
    )
    return shot.read_bytes()


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """Return the width, the height and the RGBA bytes of an 8-bit RGBA, non-interlaced PNG."""
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG")
    position, header, packed = len(PNG_SIGNATURE), b"", b""
    while position < len(data):
        length, kind = struct.unpack(">I4s", data[position:position + 8])
        body = data[position + 8:position + 8 + length]
        position += 12 + length
        if kind == b"IHDR":
            header = body
        elif kind == b"IDAT":
            packed += body
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", header)
    if (depth, colour, interlace) != (8, 6, 0):
        raise ValueError("only 8-bit RGBA, non-interlaced PNGs are read")
    raw, stride, pixel = zlib.decompress(packed), width * 4, 4
    rows, previous = bytearray(), bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        method, row = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        for x in range(stride):
            left = row[x - pixel] if x >= pixel else 0
            up, corner = previous[x], previous[x - pixel] if x >= pixel else 0
            if method == 1:
                row[x] = (row[x] + left) & 255
            elif method == 2:
                row[x] = (row[x] + up) & 255
            elif method == 3:
                row[x] = (row[x] + (left + up) // 2) & 255
            elif method == 4:  # Paeth: the neighbour nearest to left + up - corner
                estimate = left + up - corner
                nearest = min((left, up, corner), key=lambda value: abs(estimate - value))
                row[x] = (row[x] + nearest) & 255
        rows += row
        previous = row
    return width, height, bytes(rows)


def bitmap_entry(png: bytes) -> bytes:
    """Return an ICO bitmap entry: a header, the pixels as BGRA from the bottom row up, and an empty mask."""
    width, height, rgba = decode_png(png)
    pixels = bytearray()
    for y in reversed(range(height)):
        row = rgba[y * width * 4:(y + 1) * width * 4]
        for x in range(0, len(row), 4):
            pixels += bytes((row[x + 2], row[x + 1], row[x], row[x + 3]))
    mask = bytes(((width + 31) // 32) * 4 * height)  # Transparency is in the alpha channel, so the mask stays empty.
    header = struct.pack("<IiiHHIIiiII", 40, width, height * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0)
    return header + bytes(pixels) + mask


def build_ico(images: dict[int, bytes]) -> bytes:
    """Return an ICO file holding the given images, by size."""
    directory, bodies = b"", b""
    offset = 6 + 16 * len(images)
    for size, body in sorted(images.items()):
        side = size % 256  # 0 stands for 256.
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(body), offset)
        bodies += body
        offset += len(body)
    return struct.pack("<HHH", 0, 1, len(images)) + directory + bodies


def main() -> None:
    """Draw every size and write the icon."""
    edge = find_edge()
    images = {}
    with tempfile.TemporaryDirectory() as folder:
        for size in SIZES:
            svg = UI_DIR / ("icon-small.svg" if size <= SMALL_UP_TO else "icon.svg")
            png = render(edge, svg, size, Path(folder))
            images[size] = png if size >= PNG_FROM else bitmap_entry(png)
    target = UI_DIR / "icon.ico"
    target.write_bytes(build_ico(images))
    print(f"{target} ({', '.join(map(str, SIZES))})")


if __name__ == "__main__":
    main()
