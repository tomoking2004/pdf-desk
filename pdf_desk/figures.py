"""Finding the figures on a page: vector drawings and embedded images, each with the labels that belong to it."""

from __future__ import annotations

import math
import re

import pymupdf

from .cutout import Box
from .sources import LOCK, Library, PageRef

MIN_SIDE = 30  # Points: anything smaller on a side is a rule, a table line or a bullet, not a figure.
MAX_COVER = 0.9  # Fraction of the page's width and height: anything larger is a background or a page border.
RULE_WIDTH = 3  # Points: a long piece no thicker than this is a rule (a line, an axis, the edge of a frame).
JOIN_GAP = 8  # Points: pieces of graphics closer than this belong to one figure.
TOUCH = 4  # Points: a rule this close to a figure runs through it.
LABEL_GAP = 7  # Points: a line of text this close to a figure is one of its labels (tick labels, axis titles).
LABEL_ROOM = 50  # Points: a line of text that sticks out of a figure further than this is not one of its labels.
LABEL_ROUNDS = 3  # Times the labels are gathered: an axis title sits beyond the tick labels, which come first.
GROUP_GAP = 24  # Points: parts of one figure (the panels over one caption) stand no further apart than this.
PAD = 2  # Points of air around a figure.
MAX_PIECES = 20000  # Paths on a page: beyond this, only the embedded images are looked at (gathering gets slow).
SCAN_SIDE = 1200  # Pixels: the longer side of the picture of the page in which the ink of a figure is looked for.
SQUARE = 64  # Points: the side of the squares by which rectangles are looked up when they are merged.
PAPER = 245  # Brightness (0-255): anything lighter is blank paper.

CAPTION = re.compile(r"^\s*(fig(ure|\.)?|table|tab\.|algorithm|listing)\s*\d", re.IGNORECASE)

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 in points


def find(library: Library, ref: PageRef) -> list[Box]:
    """Return the figures on a page, as boxes in fractions of the page as displayed, top to bottom."""
    with LOCK:
        _, page = library.page(ref)
        try:
            shown = _inked(page, [_turned(page, figure) for figure in _figures(page)])
        except Exception:  # A page MuPDF cannot take apart has no figures to offer.
            return []
        boxes = [_displayed(figure, tuple(page.rect), ref.rotation) for figure in shown]
    return sorted(boxes, key=lambda box: (box[1], box[0]))


def _figures(page: pymupdf.Page) -> list[Rect]:
    """Return the figures of a page in its own coordinates (before the page's rotation)."""
    sheet = _corners(page.rect * page.derotation_matrix)
    pieces = [piece for rect in _graphics(page) if (piece := _visible(rect, sheet)) is not None]
    labels, captions = _text(page)
    figures, rules = _clusters(pieces)
    figures, rules = _with_rules([figure for figure in figures if _is_figure(figure, sheet)], rules)
    for _ in range(LABEL_ROUNDS):
        figures = _join([_with_labels(figure, labels, rules) for figure in figures], 0)
    return [_clear_of(figure, captions) for figure in _group(figures, captions)]


# --- What is on the page ---------------------------------------------------------------------------------------------

def _graphics(page: pymupdf.Page) -> list[Rect]:
    """Return the box of every embedded image and of every path drawn on a page, as far as its clip path shows it."""
    rects = [tuple(image["bbox"]) for image in page.get_image_info()]
    paths = page.get_cdrawings(extended=True)
    if len(paths) > MAX_PIECES:
        return rects
    clips: list[tuple[int, Rect]] = []  # The clip paths in force, outermost first, each already cut by those before
    for path in paths:
        level = path.get("level", 0)
        while clips and clips[-1][0] >= level:
            clips.pop()
        if path["type"] == "clip":
            scissor = tuple(path["scissor"])
            clips.append((level, _overlap(scissor, clips[-1][1]) if clips else scissor))
        elif path["type"] != "group":  # A group spans what is drawn in it before clipping.
            rects.append(_overlap(tuple(path["rect"]), clips[-1][1]) if clips else tuple(path["rect"]))
    return rects


def _visible(rect: Rect, sheet: Rect) -> Rect | None:
    """Return the part of a piece that lies on the page, or None for a piece off the page or all over it."""
    piece = _overlap(rect, sheet)
    if piece[2] < piece[0] or piece[3] < piece[1] or _covers(piece, sheet):
        return None
    return piece


def _text(page: pymupdf.Page) -> tuple[list[Rect], list[Rect]]:
    """Return the lines of text that may be labels of a figure, and the captions, which a figure stops at.

    A caption starts with a line like "Figure 2" or "Table 1" and runs to the end of its block of text, or to the
    next such line (captions side by side come as one block). A caption is never a label.
    """
    labels: list[Rect] = []
    captions: list[Rect] = []
    for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        in_caption = False
        for line in block.get("lines", ()):
            text = "".join(span["text"] for span in line["spans"])
            if not text.strip():
                continue
            if CAPTION.match(text):
                in_caption = True
                captions.append(tuple(line["bbox"]))
            elif in_caption:
                captions[-1] = _union(captions[-1], tuple(line["bbox"]))
            else:
                labels.append(tuple(line["bbox"]))
    return labels, captions


# --- From pieces to figures ------------------------------------------------------------------------------------------

def _clusters(pieces: list[Rect]) -> tuple[list[Rect], list[Rect]]:
    """Gather pieces into figures, and return them with the rules left over.

    A rule joins the figure it lies in, but does not tie its neighbours to that figure: the line under a running
    head would pull the head in. Nor do rules make a figure by themselves: rules with text between them are a table.
    """
    figures = _join([piece for piece in pieces if not _is_rule(piece)], JOIN_GAP)
    loose: list[Rect] = []
    for rule in filter(_is_rule, pieces):
        home = next((n for n, figure in enumerate(figures) if _overlap(rule, _grow(figure, JOIN_GAP)) == rule), None)
        if home is None:
            loose.append(rule)
        else:
            figures[home] = _union(figures[home], rule)
    return _join(figures, JOIN_GAP), loose


def _with_rules(figures: list[Rect], rules: list[Rect]) -> tuple[list[Rect], list[Rect]]:
    """Return figures grown by the rules that run through them, and the rest of the rules.

    A table found in part is thereby found whole.
    """
    rules = list(rules)
    grown = []
    for figure in figures:
        while crossing := [rule for rule in rules if _near(figure, rule, TOUCH)]:
            for rule in crossing:
                rules.remove(rule)
                figure = _union(figure, rule)
        grown.append(figure)
    return _join(grown, 0), rules


def _with_labels(figure: Rect, labels: list[Rect], rules: list[Rect]) -> Rect:
    """Return a figure grown to hold the lines of text next to it.

    A label does not stick far out of its figure, and no rule lies between the two (a running head has one under it).
    """
    reach = _grow(figure, LABEL_ROOM)
    grown = figure
    for label in labels:
        if _near(figure, label, LABEL_GAP) and _overlap(label, reach) == label:
            between = _between(figure, label)
            if not any(_near(rule, between, 0) for rule in rules):
                grown = _union(grown, label)
    return grown


def _between(a: Rect, b: Rect) -> Rect:
    """Return the gap between two rectangles that lie apart (or what they share, if they overlap)."""
    (x0, x1), (y0, y1) = sorted((min(a[2], b[2]), max(a[0], b[0]))), sorted((min(a[3], b[3]), max(a[1], b[1])))
    return x0, y0, x1, y1


def _group(figures: list[Rect], captions: list[Rect]) -> list[Rect]:
    """Merge the parts of one figure: neighbours that stand side by side or stacked, over the same caption."""
    figures = list(figures)
    while pair := next(((a, b) for a in figures for b in figures if a is not b and _are_parts(a, b, captions)), None):
        figures.remove(pair[0])
        figures.remove(pair[1])
        figures.append(_union(*pair))
    return figures


def _are_parts(a: Rect, b: Rect, captions: list[Rect]) -> bool:
    """Whether two figures are parts of one: neighbours in a row or a column, over the same caption.

    A caption that lies between them keeps them apart.
    """
    if not _near(a, b, GROUP_GAP):
        return False
    across = (min(a[2], b[2]) - max(a[0], b[0])) / min(a[2] - a[0], b[2] - b[0])
    down = (min(a[3], b[3]) - max(a[1], b[1])) / min(a[3] - a[1], b[3] - b[1])
    if max(across, down) < 0.5:
        return False  # Corner to corner: neither a row nor a column.
    whole = _union(a, b)
    if any(_near(whole, caption, 0) and not (_near(a, caption, 0) or _near(b, caption, 0)) for caption in captions):
        return False
    return _caption_of(a, captions) == _caption_of(b, captions)


def _caption_of(figure: Rect, captions: list[Rect]) -> Rect | None:
    """Return the caption under a figure: the nearest one below it that shares its columns."""
    below = [caption for caption in captions
             if caption[3] > figure[3] and min(caption[2], figure[2]) > max(caption[0], figure[0])]
    return min(below, key=lambda caption: caption[1], default=None)


def _clear_of(figure: Rect, captions: list[Rect]) -> Rect:
    """Return a figure pulled back from the captions it runs into from above or below."""
    x0, y0, x1, y1 = figure
    for caption in captions:
        if caption[0] >= x1 or caption[2] <= x0:
            continue
        middle = (caption[1] + caption[3]) / 2
        if y0 < caption[1] < y1 and middle > (y0 + y1) / 2:
            y1 = caption[1]
        elif y0 < caption[3] < y1 and middle < (y0 + y1) / 2:
            y0 = caption[3]
    return x0, y0, x1, y1


# --- From figures to boxes on the displayed page ---------------------------------------------------------------------

def _turned(page: pymupdf.Page, rect: Rect) -> Rect:
    """Return a rectangle of the page's own coordinates as it lies on the page after the page's rotation."""
    return _corners(pymupdf.Rect(rect) * page.rotation_matrix)


def _inked(page: pymupdf.Page, figures: list[Rect]) -> list[Rect]:
    """Return figures drawn in to their ink, with some air around: blank edges go, and so do blank figures.

    (An image hidden by a clip path and the white sheet behind a plot are graphics, but nothing shows of them.)
    """
    if not figures:
        return []
    sheet = tuple(page.rect)
    zoom = min(1, SCAN_SIDE / max(sheet[2], sheet[3]))
    picture = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
    samples, frame = picture.samples, (0, 0, picture.width, picture.height)
    inked = []
    for figure in figures:
        pixels = _trimmed(samples, picture.stride, _overlap(tuple(value * zoom for value in figure), frame))
        if pixels is None:
            continue
        figure = _overlap(_grow(tuple(value / zoom for value in pixels), PAD), sheet)
        if _is_figure(figure, sheet):
            inked.append(figure)
    return inked


def _trimmed(samples: bytes, stride: int, rect: Rect) -> tuple[int, int, int, int] | None:
    """Return the part of a rectangle of a grey picture (one byte a pixel) that holds its ink, or None if blank."""
    x0, y0, x1, y1 = math.floor(rect[0]), math.floor(rect[1]), math.ceil(rect[2]), math.ceil(rect[3])
    if x1 <= x0 or y1 <= y0:
        return None

    def row(y: int) -> bool:
        return min(samples[y * stride + x0:y * stride + x1]) < PAPER

    def column(x: int) -> bool:
        return min(samples[y0 * stride + x:y1 * stride:stride]) < PAPER

    while y0 < y1 and not row(y0):
        y0 += 1
    if y0 == y1:
        return None
    while not row(y1 - 1):
        y1 -= 1
    while not column(x0):
        x0 += 1
    while not column(x1 - 1):
        x1 -= 1
    return x0, y0, x1, y1


def _displayed(rect: Rect, sheet: Rect, rotation: int) -> Box:
    """Return a rectangle of the page as fractions of the page turned clockwise by a multiple of 90 degrees."""
    x0, y0, x1, y1 = rect[0] / sheet[2], rect[1] / sheet[3], rect[2] / sheet[2], rect[3] / sheet[3]
    for _ in range(rotation % 360 // 90):
        x0, y0, x1, y1 = 1 - y1, x0, 1 - y0, x1
    return x0, y0, x1, y1


# --- Rectangles ------------------------------------------------------------------------------------------------------

def _corners(rect: pymupdf.Rect) -> Rect:
    return min(rect.x0, rect.x1), min(rect.y0, rect.y1), max(rect.x0, rect.x1), max(rect.y0, rect.y1)


def _overlap(a: Rect, b: Rect) -> Rect:
    """Return the part two rectangles share (a rectangle turned inside out when they share nothing)."""
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _union(a: Rect, b: Rect) -> Rect:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _grow(rect: Rect, by: float) -> Rect:
    return rect[0] - by, rect[1] - by, rect[2] + by, rect[3] + by


def _near(a: Rect, b: Rect, gap: float) -> bool:
    return a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]


def _join(rects: list[Rect], gap: float) -> list[Rect]:
    """Merge rectangles that lie within a gap of each other, until none do.

    The merged rectangles are kept by the squares of a coarse lattice they reach, so that each new one is held
    against its neighbours only: a page of thousands of separate marks would otherwise take seconds.
    """
    lattice: dict[tuple[int, int], dict[Rect, None]] = {}

    def squares(rect: Rect) -> list[tuple[int, int]]:
        return [(across, down) for across in range(int((rect[0] - gap) // SQUARE), int((rect[2] + gap) // SQUARE) + 1)
                for down in range(int((rect[1] - gap) // SQUARE), int((rect[3] + gap) // SQUARE) + 1)]

    for rect in rects:
        while near := {other for square in squares(rect) for other in lattice.get(square, ())
                       if _near(rect, other, gap)}:
            if len(near) == 1 and _union(rect, *near) in near:
                break  # Nothing new: it lies in a rectangle already there.
            for other in near:
                for square in squares(other):
                    del lattice[square][other]
                rect = _union(rect, other)
        else:
            for square in squares(rect):
                lattice.setdefault(square, {})[rect] = None
    return list(dict.fromkeys(rect for held in lattice.values() for rect in held))


def _is_rule(piece: Rect) -> bool:
    width, height = piece[2] - piece[0], piece[3] - piece[1]
    return min(width, height) <= RULE_WIDTH and max(width, height) >= MIN_SIDE


def _covers(rect: Rect, sheet: Rect) -> bool:
    return (rect[2] - rect[0] > MAX_COVER * (sheet[2] - sheet[0])
            and rect[3] - rect[1] > MAX_COVER * (sheet[3] - sheet[1]))


def _is_figure(rect: Rect, sheet: Rect) -> bool:
    return min(rect[2] - rect[0], rect[3] - rect[1]) >= MIN_SIDE and not _covers(rect, sheet)
