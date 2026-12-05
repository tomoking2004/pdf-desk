"""Cutting a region out of a page: as SVG or PDF (still vector), or as PNG or JPG."""

from __future__ import annotations

from typing import get_args

import pymupdf

from .errors import UserError
from .export import JPG_QUALITY, SAVE_OPTIONS, Format
from .sources import LOCK, Library, PageRef, pixel_scale

PIXEL_DPI = 300  # Of a PNG or a JPG
MIN_SIDE = 2  # Points: a smaller region is a slip of the hand, not a figure.

Box = tuple[float, float, float, float]  # x0, y0, x1, y1 as fractions of the page as displayed


def cut(library: Library, ref: PageRef, box: Box, format: Format) -> bytes:
    """Return the region of a page as a file of the given format.

    The region is cut by narrowing the page's crop box, so text and lines stay vector in SVG and PDF.
    (In the PDF, what lies outside the region is hidden, not removed.)
    """
    if format not in get_args(Format):
        raise UserError("切り出しの形式が正しくありません")
    with LOCK:
        source, original = library.page(ref)
        scale = pixel_scale(source, original, PIXEL_DPI)
        doc = pymupdf.open()
        try:
            doc.insert_pdf(source.doc, from_page=ref.index, to_page=ref.index)
            page = doc[0]
            page.set_rotation((page.rotation + ref.rotation) % 360)
            shown = page.rect
            x0, x1 = sorted((box[0], box[2]))
            y0, y1 = sorted((box[1], box[3]))
            region = pymupdf.Rect(x0 * shown.width, y0 * shown.height, x1 * shown.width, y1 * shown.height) & shown
            if region.is_empty or region.width < MIN_SIDE or region.height < MIN_SIDE:
                raise UserError("範囲が小さすぎます。切り出したい部分を、ドラッグして囲んでください")
            # The crop box is given in the page's own (unturned) coordinates, measured from the media box's corner.
            unturned = (region * page.derotation_matrix).normalize()
            offset = page.cropbox_position
            page.set_cropbox(unturned + (offset.x, offset.y, offset.x, offset.y))
            if format == "svg":
                return page.get_svg_image(text_as_path=True).encode("utf-8")
            if format in ("png", "jpg"):
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                return pixmap.tobytes("png") if format == "png" else pixmap.tobytes("jpeg", jpg_quality=JPG_QUALITY)
            return doc.tobytes(**SAVE_OPTIONS)
        finally:
            doc.close()
