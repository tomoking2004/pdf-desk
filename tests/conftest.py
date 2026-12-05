"""Sample files made on the spot: every page carries a red square in its top-left corner, to tell which way is up."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw

from pdf_desk.sources import Library

RED = (1, 0, 0)


def make_pdf(path: Path, pages: int = 3, *, size: tuple[float, float] = (400, 600), password: str = "",
             bookmarks: bool = False, ballast: int = 0) -> Path:
    """Write a PDF whose pages say "<stem> <number>". `ballast` adds that many bytes of incompressible image to each."""
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page(width=size[0], height=size[1])
        page.draw_rect((0, 0, 40, 40), color=RED, fill=RED)
        page.insert_text((60, 100), f"{path.stem} {number}", fontsize=20)
        if ballast:
            side = int((ballast / 3) ** .5) + 1
            noise = pymupdf.Pixmap(pymupdf.csRGB, side, side, os.urandom(side * side * 3), False)
            page.insert_image((100, 200, 300, 400), pixmap=noise)
    if bookmarks:
        doc.set_toc([[1, f"Chapter {number}", number] for number in range(1, pages + 1)])
    options = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password, "owner_pw": password} if password else {}
    doc.save(path, **options)
    doc.close()
    return path


def make_image(path: Path, size: tuple[int, int] = (300, 200)) -> Path:
    """Write an image with a red square in its top-left corner, in the format of the path's suffix."""
    image = Image.new("RGB", size, "white")
    ImageDraw.Draw(image).rectangle((0, 0, 39, 39), fill="red")
    image.save(path)
    return path


def is_red(pixmap: pymupdf.Pixmap, x: int, y: int) -> bool:
    """Whether a pixel is red (and not white, which has as much red)."""
    red, green = pixmap.pixel(x, y)[:2]
    return red > 200 > green + 100


def red_corner(page: pymupdf.Page) -> str:
    """Return the corner of the displayed page that holds the red square: "tl", "tr", "bl" or "br"."""
    pixmap = page.get_pixmap(dpi=36)
    corners = {"tl": (4, 4), "tr": (pixmap.width - 5, 4), "bl": (4, pixmap.height - 5),
               "br": (pixmap.width - 5, pixmap.height - 5)}
    found = [name for name, (x, y) in corners.items() if is_red(pixmap, x, y)]
    assert len(found) == 1, found
    return found[0]


def texts(path: Path, password: str = "") -> list[str]:
    """Return the text of each page of a PDF."""
    with pymupdf.open(path) as doc:
        if password:
            assert doc.authenticate(password)
        return [page.get_text().strip() for page in doc]


@pytest.fixture
def library() -> Library:
    return Library()
