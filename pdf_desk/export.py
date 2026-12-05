"""Writing the desk out: one PDF, several PDFs split by size or by page count, or one image or SVG per page."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, get_args

import pymupdf

from . import windows
from .errors import Conflict, UserError
from .sources import LOCK, Library, PageRef, pixel_scale

A4 = pymupdf.paper_rect("a4")
MARGIN = 10 / 25.4 * 72  # 10 mm around an image placed on A4, in points
IMAGE_DPI = 200
JPG_QUALITY = 90
SAVE_OPTIONS = {"garbage": 3, "deflate": True, "use_objstms": 1}

Format = Literal["pdf", "png", "jpg", "svg"]
SplitBy = Literal["none", "size", "count"]
Fit = Literal["keep", "a4"]


@dataclass(frozen=True, slots=True)
class Plan:
    """What to write: these pages, in this order, in this form."""

    pages: Sequence[PageRef]
    format: Format = "pdf"
    split_by: SplitBy = "none"
    split_value: float = 0  # Megabytes for "size", pages for "count"
    fit: Fit = "keep"  # How a page that came from an image is laid out in a PDF
    password: str = ""

    @classmethod
    def parse(cls, raw: dict) -> Plan:
        """Read a plan as the page sends it, and refuse one that cannot be written."""
        split = raw.get("split") or {}
        plan = cls(pages=[PageRef.parse(page) for page in raw.get("pages", [])], format=raw.get("format", "pdf"),
                   split_by=split.get("by", "none"), split_value=float(split.get("value") or 0),
                   fit=raw.get("fit", "keep"), password=str(raw.get("password") or ""))
        if not plan.pages:
            raise UserError("書き出すページがありません")
        if (plan.format not in get_args(Format) or plan.split_by not in get_args(SplitBy)
                or plan.fit not in get_args(Fit)):
            raise UserError("書き出しの指定が正しくありません")
        if plan.split_by != "none" and plan.split_value <= 0:
            raise UserError("分ける大きさは、0 より大きい数で指定してください")
        return plan


@dataclass(slots=True)
class Written:
    """The files written, and how many of them hold a single page that alone exceeds the size asked for."""

    files: list[Path] = field(default_factory=list)
    oversized: int = 0


def assemble(library: Library, pages: Sequence[PageRef], fit: Fit = "keep") -> pymupdf.Document:
    """Build a PDF of the pages. Call it holding LOCK.

    A run of consecutive pages of one source is copied in one go, which keeps the links between them.
    Bookmarks follow the pages they point at.
    """
    out = pymupdf.open()
    start = 0
    while start < len(pages):
        first = pages[start]
        source, _ = library.page(first)
        if source.kind == "image" and fit == "a4":
            _place_on_a4(out, library, first)
            start += 1
            continue
        end = start + 1
        while end < len(pages) and pages[end].source == first.source and pages[end].index == pages[end - 1].index + 1:
            library.page(pages[end])
            end += 1
        # final=0 keeps the record of what was copied from this source, so a later run shares its fonts and images.
        out.insert_pdf(source.doc, from_page=first.index, to_page=pages[end - 1].index, final=0)
        for offset, ref in enumerate(pages[start:end], start=out.page_count - (end - start)):
            if ref.rotation:
                out[offset].set_rotation((out[offset].rotation + ref.rotation) % 360)
        start = end
    _carry_bookmarks(out, library, pages)
    return out


def _place_on_a4(out: pymupdf.Document, library: Library, ref: PageRef) -> None:
    """Add an A4 page (turned to the image's orientation) with the image fitted inside the margin."""
    source, page = library.page(ref)
    sideways = ref.rotation % 180 == 90
    wide = (page.rect.width > page.rect.height) != sideways
    width, height = (A4.height, A4.width) if wide else (A4.width, A4.height)
    sheet = out.new_page(width=width, height=height)
    # show_pdf_page turns anticlockwise for a positive angle; a page on the desk is turned clockwise.
    sheet.show_pdf_page(pymupdf.Rect(MARGIN, MARGIN, width - MARGIN, height - MARGIN), source.doc, ref.index,
                        rotate=-ref.rotation)


def _carry_bookmarks(out: pymupdf.Document, library: Library, pages: Sequence[PageRef]) -> None:
    """Give the new PDF the bookmarks of its sources that point at a page it holds."""
    position: dict[tuple[str, int], int] = {}
    for number, ref in enumerate(pages, start=1):
        position.setdefault((ref.source, ref.index), number)
    entries: list[tuple[int, int, str]] = []  # Page in the new PDF, level, title
    for source_id in dict.fromkeys(ref.source for ref in pages):
        for level, title, page_number, *_ in library.get(source_id).doc.get_toc(simple=True):
            if (source_id, page_number - 1) in position:
                entries.append((position[source_id, page_number - 1], level, title))
    entries.sort(key=lambda entry: entry[0])  # A stable sort: bookmarks of one page keep their order.
    toc, depth = [], 0
    for page_number, level, title in entries:
        depth = min(level, depth + 1)  # An outline starts at level 1 and deepens one level at a time.
        toc.append([depth, title, page_number])
    if toc:
        out.set_toc(toc)


def _chunks_by_size(count: int, limit: float, size_of: Callable[[int, int], int]) -> tuple[list[range], int]:
    """Cut pages 0..count into the fewest consecutive chunks whose files stay within the limit (bytes).

    A file's size is not the sum of its pages (pages share fonts and images), so each candidate is built and measured:
    the chunk grows by doubling while it fits, then the boundary is found by bisection.
    A page that alone exceeds the limit becomes a chunk of its own, and is counted.
    """
    chunks: list[range] = []
    oversized = 0
    start = 0
    while start < count:
        if size_of(start, start + 1) > limit:
            chunks.append(range(start, start + 1))
            oversized += 1
            start += 1
            continue
        fits, over = 1, None  # The largest length known to fit, the smallest known not to
        while over is None and fits < count - start:
            length = min(fits * 2, count - start)
            if size_of(start, start + length) <= limit:
                fits = length
            else:
                over = length
        while over is not None and over - fits > 1:
            length = (fits + over) // 2
            if size_of(start, start + length) <= limit:
                fits = length
            else:
                over = length
        chunks.append(range(start, start + fits))
        start += fits
    return chunks, oversized


def _numbered(target: Path, count: int) -> list[Path]:
    """Return the names of `count` files: the target itself for one, otherwise name_1, name_2... padded to one width."""
    if count == 1:
        return [target]
    width = len(str(count))
    return [target.with_name(f"{target.stem}_{number:0{width}}{target.suffix}") for number in range(1, count + 1)]


def _check_free(paths: Sequence[Path], asked: Path, overwrite: bool) -> None:
    """Stop before replacing a file the save dialog did not ask about (the dialog asks about the chosen name only)."""
    taken = [path.name for path in paths if path != asked and path.exists()]
    if taken and not overwrite:
        raise Conflict(taken)


def write_file(path: Path, data: bytes) -> None:
    """Write a file. A failure becomes a sentence for the user."""
    try:
        path.write_bytes(data)
    except OSError as error:
        why = "ほかのアプリがこのファイルを開いています" if windows.held_open(path) else "保存先に書き込めません"
        raise UserError(f"「{path.name}」に保存できませんでした。{why}") from error


def export(library: Library, plan: Plan, target: Path, *, overwrite: bool = False) -> Written:
    """Write the plan out to the target (to files named after it, when there are several)."""
    with LOCK:
        if plan.format == "pdf":
            return _export_pdf(library, plan, target, overwrite)
        return _export_pages(library, plan, target, overwrite)


def _export_pdf(library: Library, plan: Plan, target: Path, overwrite: bool) -> Written:
    """Write the pages as one PDF, or as several when the plan splits them."""
    encryption = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": plan.password,
                  "owner_pw": plan.password} if plan.password else {}

    def build(start: int, stop: int) -> bytes:
        doc = assemble(library, plan.pages[start:stop], plan.fit)
        try:
            return doc.tobytes(**SAVE_OPTIONS, **encryption)
        finally:
            doc.close()

    count = len(plan.pages)
    built: dict[tuple[int, int], bytes] = {}  # The latest candidate only, so memory stays bounded

    def size_of(start: int, stop: int) -> int:
        built.clear()
        built[start, stop] = build(start, stop)
        return len(built[start, stop])

    oversized = 0
    if plan.split_by == "size":
        chunks, oversized = _chunks_by_size(count, plan.split_value * 1024**2, size_of)
    elif plan.split_by == "count":
        step = max(1, int(plan.split_value))
        chunks = [range(start, min(start + step, count)) for start in range(0, count, step)]
    else:
        chunks = [range(count)]

    paths = _numbered(target, len(chunks))
    _check_free(paths, target, overwrite)
    for path, chunk in zip(paths, chunks, strict=True):
        write_file(path, built.get((chunk.start, chunk.stop)) or build(chunk.start, chunk.stop))
    return Written(paths, oversized)


def _export_pages(library: Library, plan: Plan, target: Path, overwrite: bool) -> Written:
    """Write each page as a file of its own: a picture, or an SVG (whose lines and text stay vector)."""
    paths = _numbered(target, len(plan.pages))
    _check_free(paths, target, overwrite)
    for path, ref in zip(paths, plan.pages, strict=True):
        source, page = library.page(ref)
        if plan.format == "svg":
            # A picture is laid at the origin by itself; an SVG keeps where the turn left the page, so it is moved back.
            turn = pymupdf.Matrix(1, 1).prerotate(ref.rotation)
            turned = page.rect * turn
            back = pymupdf.Matrix(1, 0, 0, 1, -turned.x0, -turned.y0)
            data = page.get_svg_image(turn * back, text_as_path=True).encode("utf-8")
        else:
            zoom = pixel_scale(source, page, IMAGE_DPI)
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom).prerotate(ref.rotation), alpha=False)
            data = pixmap.tobytes("jpeg", jpg_quality=JPG_QUALITY) if plan.format == "jpg" else pixmap.tobytes("png")
        write_file(path, data)
    return Written(paths)
