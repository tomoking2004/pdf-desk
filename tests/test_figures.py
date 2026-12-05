"""Finding figures, on pages made on the spot."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from pdf_desk.cutout import PIXEL_DPI, cut
from pdf_desk.figures import PAD, find
from pdf_desk.sources import Library, PageRef

SIZE = (400, 600)
RED, BLUE, BLACK, WHITE = (1, 0, 0), (0, 0, 1), (0, 0, 0), (1, 1, 1)
PARAGRAPH = "\n".join(["Body text that runs on for the whole width of the column."] * 6)


def open_page(library: Library, tmp_path: Path, draw, *, rotate: int = 0) -> PageRef:
    """Write a one-page PDF drawn by `draw(page)`, with the page's own rotation set, and lay it on the desk."""
    doc = pymupdf.open()
    page = doc.new_page(width=SIZE[0], height=SIZE[1])
    draw(page)
    page.set_rotation(rotate)
    doc.save(tmp_path / "page.pdf")
    doc.close()
    (source,), _ = library.open([tmp_path / "page.pdf"])
    return PageRef(source.id, 0)


def points(box, size=SIZE) -> tuple[float, ...]:
    return box[0] * size[0], box[1] * size[1], box[2] * size[0], box[3] * size[1]


def plot(page: pymupdf.Page, x: float, y: float, width: float = 200, height: float = 120) -> None:
    """Draw a small line chart: a frame, a curve, tick labels on the left and an axis title below."""
    page.draw_rect((x, y, x + width, y + height), color=BLACK, width=1)
    page.draw_polyline([(x + 10, y + height - 10), (x + width / 2, y + 30), (x + width - 10, y + 15)], color=RED)
    for step in range(4):
        page.insert_text((x - 14, y + 12 + step * height / 4), str(30 - step * 10), fontsize=7)
    page.insert_text((x + width / 2 - 20, y + height + 10), "Samples", fontsize=7)


def test_a_plot_is_found_with_its_labels_but_without_caption_or_body_text(library: Library, tmp_path: Path):
    def draw(page):
        page.insert_textbox((60, 40, 340, 130), PARAGRAPH, fontsize=9)
        plot(page, 100, 160)
        page.insert_textbox((60, 300, 340, 330), "Figure 1. Accuracy against the number of samples.", fontsize=8)
        page.insert_textbox((60, 350, 340, 450), PARAGRAPH, fontsize=9)

    (box,) = find(library, open_page(library, tmp_path, draw))
    x0, y0, x1, y1 = points(box)
    assert 80 < x0 < 87 and 304 > x1 > 300  # The tick labels start at 86; the frame ends at 300.
    assert 150 < y0 < 160 and 290 < y1 < 298  # The axis title ends near 292; the caption starts at 300.


def test_an_embedded_image_is_found(library: Library, tmp_path: Path):
    def draw(page):
        picture = pymupdf.Pixmap(pymupdf.csRGB, 60, 40, bytes([40, 90, 160]) * 2400, False)
        page.insert_image((120, 200, 300, 320), pixmap=picture)
        page.insert_textbox((60, 40, 340, 130), PARAGRAPH, fontsize=9)

    (box,) = find(library, open_page(library, tmp_path, draw))
    assert points(box) == pytest.approx((120 - PAD, 200 - PAD, 300 + PAD, 320 + PAD), abs=1.5)


def test_text_rules_bullets_and_backgrounds_are_not_figures(library: Library, tmp_path: Path):
    def draw(page):
        page.draw_rect((0, 0, *SIZE), color=None, fill=(.95, .95, .9))  # A tinted sheet
        page.draw_rect((10, 10, 390, 590), color=BLACK)  # A border around the page
        page.draw_line((60, 30), (340, 30), color=BLACK)  # The rule under a running head
        page.insert_textbox((60, 40, 340, 130), PARAGRAPH, fontsize=9)
        page.draw_circle((50, 200), 3, color=BLACK, fill=BLACK)  # A bullet
        page.insert_text((60, 203), "An item of a list", fontsize=9)
        for y in (300, 315, 360):  # A table of rules and text
            page.draw_line((60, y), (340, y), color=BLACK)
        page.draw_line((140, 300), (140, 360), color=BLACK)
        page.insert_text((70, 311), "Model          Score", fontsize=9)
        page.insert_text((70, 330), "Ours            91.2", fontsize=9)

    assert find(library, open_page(library, tmp_path, draw)) == []


def test_a_rule_close_to_a_figure_does_not_widen_it(library: Library, tmp_path: Path):
    def draw(page):
        page.draw_line((40, 55), (360, 55), color=BLACK)
        page.draw_rect((150, 60, 250, 160), color=BLACK, fill=RED)

    (box,) = find(library, open_page(library, tmp_path, draw))
    assert points(box) == pytest.approx((150 - PAD, 60 - PAD, 250 + PAD, 160 + PAD), abs=1.5)


def test_what_does_not_show_is_not_found(library: Library, tmp_path: Path):
    def draw(page):
        page.draw_rect((100, 100, 300, 250), color=WHITE, fill=WHITE)  # The blank sheet of a plot, with no plot

    assert find(library, open_page(library, tmp_path, draw)) == []


def test_panels_over_one_caption_are_one_figure_and_figures_come_top_to_bottom(library: Library, tmp_path: Path):
    def draw(page):
        page.draw_rect((60, 60, 190, 160), color=BLACK, fill=BLUE)  # Two panels, 20 points apart
        page.draw_rect((210, 60, 340, 160), color=BLACK, fill=RED)
        page.insert_textbox((60, 170, 340, 190), "Figure 1. Two panels.", fontsize=8, align=pymupdf.TEXT_ALIGN_CENTER)
        page.draw_rect((60, 400, 190, 500), color=BLACK, fill=BLUE)  # Two figures, each with its caption
        page.insert_textbox((60, 510, 190, 530), "Figure 3. Below, left.", fontsize=8)
        page.draw_rect((210, 400, 340, 500), color=BLACK, fill=RED)
        page.insert_textbox((210, 510, 340, 530), "Figure 4. Below, right.", fontsize=8)
        page.draw_rect((60, 230, 340, 330), color=BLACK, fill=RED)
        page.insert_textbox((60, 340, 340, 360), "Figure 2. In between.", fontsize=8)

    boxes = [points(box) for box in find(library, open_page(library, tmp_path, draw))]
    assert [(round(box[0], -1), round(box[1], -1), round(box[2], -1), round(box[3], -1)) for box in boxes] == [
        (60, 60, 340, 160), (60, 230, 340, 330), (60, 400, 190, 500), (210, 400, 340, 500)]


@pytest.mark.parametrize("rotate", [0, 90, 270])
@pytest.mark.parametrize("turn", [0, 90, 180])
def test_a_found_box_cuts_out_exactly_the_figure(library: Library, tmp_path: Path, rotate: int, turn: int):
    def draw(page):  # A red figure, 180 by 90, with a blue mark in its top-left corner
        page.draw_rect((100, 200, 280, 290), color=RED, fill=RED)
        page.draw_rect((100, 200, 130, 230), color=BLUE, fill=BLUE)
        page.insert_textbox((60, 40, 340, 130), PARAGRAPH, fontsize=9)

    ref = open_page(library, tmp_path, draw, rotate=rotate)
    ref = PageRef(ref.source, ref.index, turn)
    (box,) = find(library, ref)
    picture = pymupdf.Pixmap(cut(library, ref, box, "png"))
    scale = PIXEL_DPI / 72
    quarter_turns = (rotate + turn) // 90 % 4
    width, height = (180, 90) if quarter_turns % 2 == 0 else (90, 180)
    assert picture.width == pytest.approx((width + 2 * PAD) * scale, abs=2 * scale)
    assert picture.height == pytest.approx((height + 2 * PAD) * scale, abs=2 * scale)

    def colour(x: float, y: float) -> str:
        red, green, blue = picture.pixel(int(x), int(y))[:3]
        return "red" if red > 200 > green + 100 else "blue" if blue > 200 > red + 100 else "white"

    inset = (PAD + 4) * scale
    corners = [(inset, inset), (picture.width - inset, inset), (picture.width - inset, picture.height - inset),
               (inset, picture.height - inset)]  # Clockwise from the top-left: a turn moves the mark one on
    assert [colour(*corner) for corner in corners] == [
        "blue" if number == quarter_turns else "red" for number in range(4)]
    edge = scale / 2  # The air around the figure is blank on every side.
    assert {colour(edge, picture.height / 2), colour(picture.width - edge, picture.height / 2),
            colour(picture.width / 2, edge), colour(picture.width / 2, picture.height - edge)} == {"white"}
