"""The files laid on the desk. Each is held in memory as a PDF document, whatever it was on disk."""

from __future__ import annotations

import io
import itertools
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pymupdf

from .errors import UserError

# MuPDF is not thread-safe, and the server answers requests on several threads: every use of a document holds this.
LOCK = threading.RLock()

PDF_SUFFIXES = frozenset({".pdf"})
IMAGE_SUFFIXES = frozenset({".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"})
SUFFIXES = PDF_SUFFIXES | IMAGE_SUFFIXES

Kind = Literal["pdf", "image"]


@dataclass(frozen=True, slots=True)
class PageRef:
    """One page on the desk: a page of a source, turned clockwise by a multiple of 90 degrees."""

    source: str
    index: int
    rotation: int = 0

    @classmethod
    def parse(cls, raw: dict) -> PageRef:
        """Read a reference as the page sends it, its rotation brought to 0, 90, 180 or 270."""
        return cls(str(raw["source"]), int(raw["index"]), int(raw.get("rotation", 0)) % 360 // 90 * 90)


@dataclass(slots=True)
class Source:
    """A file on the desk. The file itself is not kept open, so it can be replaced by what is written out."""

    id: str
    path: Path
    kind: Kind
    doc: pymupdf.Document
    locked: bool = False

    def describe(self) -> dict:
        """What the page needs to show this source: its name and the size of each page as displayed (in points)."""
        with LOCK:
            pages = [] if self.locked else [{"width": page.rect.width, "height": page.rect.height} for page in self.doc]
        return {"id": self.id, "name": self.path.name, "kind": self.kind, "locked": self.locked, "pages": pages}


def pixel_scale(source: Source, page: pymupdf.Page, dpi: int) -> float:
    """Return the pixels per point at which a page is drawn as a picture: at `dpi`, but an image at its own pixels.

    (An image drawn finer than it is would only be a larger file.) Call it holding LOCK.
    """
    if source.kind == "image" and (images := page.get_image_info()):
        x0, _, x1, _ = images[0]["bbox"]
        if x1 > x0:
            return images[0]["width"] / (x1 - x0)
    return dpi / 72


def natural_key(path: Path) -> list:
    """Return a sort key that puts page2 before page10."""
    return [int(part) if part.isdecimal() else part.casefold() for part in re.split(r"(\d+)", path.name)]


def expand(paths: Iterable[Path]) -> list[Path]:
    """Replace each folder by the files in it, and put the whole batch in natural order of name.

    A batch dropped from Explorer arrives in an order the user did not choose (the file under the pointer comes first).
    """
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files += [child for child in path.iterdir() if child.is_file() and child.suffix.lower() in SUFFIXES]
        else:
            files.append(path)
    return sorted(files, key=natural_key)


def _image_as_pdf(data: bytes, suffix: str) -> pymupdf.Document:
    """Return an image as a PDF whose pages are as large as the image (at its own resolution, or 96 dpi).

    A TIFF of several pages gives them all; an animated GIF gives its first frame.
    """
    try:
        image = pymupdf.open(stream=data, filetype=suffix.lstrip("."))
    except Exception:  # MuPDF does not read every format (WebP, for one): Pillow turns it into PNG.
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as picture:
            buffer = io.BytesIO()
            ImageOps.exif_transpose(picture).save(buffer, format="PNG")
        image = pymupdf.open(stream=buffer.getvalue(), filetype="png")
    return pymupdf.open("pdf", image.convert_to_pdf())


class Library:
    """Every source opened in this run of the app, by its id.

    Sources stay until the app closes: the page may bring back a removed page by undoing.
    """

    def __init__(self) -> None:
        self._sources: dict[str, Source] = {}
        self._ids = (f"s{n}" for n in itertools.count(1))

    def open(self, paths: Iterable[Path]) -> tuple[list[Source], list[dict]]:
        """Open files (and the files in folders). Return the sources, and the files left out with the reason."""
        opened: list[Source] = []
        skipped: list[dict] = []
        for path in expand(paths):
            try:
                opened.append(self._open(path))
            except UserError as error:
                skipped.append({"name": path.name, "reason": str(error)})
        return opened, skipped

    def _open(self, path: Path) -> Source:
        suffix = path.suffix.lower()
        if suffix not in SUFFIXES:
            raise UserError("対応していない形式です")
        try:
            data = path.read_bytes()
        except OSError as error:
            raise UserError("ファイルを読めません") from error
        with LOCK:
            try:
                if suffix in PDF_SUFFIXES:
                    kind, doc = "pdf", pymupdf.open(stream=data, filetype="pdf")
                else:
                    kind, doc = "image", _image_as_pdf(data, suffix)
            except Exception as error:  # Whatever the library says, the file cannot be used.
                raise UserError("ファイルが壊れているか、中身が拡張子と合っていません") from error
            locked = bool(doc.needs_pass)
            if not locked and doc.page_count == 0:
                raise UserError("ページがありません")
            source = Source(next(self._ids), path, kind, doc, locked)
            self._sources[source.id] = source
            return source

    def unlock(self, source_id: str, password: str) -> Source:
        """Open a password-protected source with its password."""
        source = self._sources.get(source_id)
        if source is None:
            raise UserError("このファイルは、もう机にありません")
        with LOCK:
            if source.locked:
                if not source.doc.authenticate(password):
                    raise UserError("パスワードが違います")
                if source.doc.page_count == 0:
                    raise UserError("ページがありません")
                source.locked = False
        return source

    def get(self, source_id: str) -> Source:
        """Return a source whose pages can be read."""
        source = self._sources.get(source_id)
        if source is None or source.locked:
            raise UserError("このファイルは、もう机にありません")
        return source

    def page(self, ref: PageRef) -> tuple[Source, pymupdf.Page]:
        """Return the source and the page a reference points at. Call it holding LOCK."""
        source = self.get(ref.source)
        if not 0 <= ref.index < source.doc.page_count:
            raise UserError("このページは、もう机にありません")
        return source, source.doc[ref.index]

    def render(self, source_id: str, index: int, width: int) -> bytes:
        """Return a page as a PNG of the given width in pixels (unturned: the page turns it on screen)."""
        with LOCK:
            _, page = self.page(PageRef(source_id, index))
            zoom = max(32, min(width, 4096)) / page.rect.width
            return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
