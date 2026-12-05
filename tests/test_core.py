"""Opening, writing out and cutting, on files made on the spot."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
from pathlib import Path

import pymupdf
import pytest

from conftest import is_red, make_image, make_pdf, red_corner, texts
from pdf_desk.cutout import cut
from pdf_desk.errors import Conflict, UserError
from pdf_desk.export import A4, Plan, export, write_file
from pdf_desk.sources import Library, PageRef, expand


def refs(source, indexes=None, rotation=0) -> list[PageRef]:
    indexes = range(source.doc.page_count) if indexes is None else indexes
    return [PageRef(source.id, index, rotation) for index in indexes]


# --- Opening ---------------------------------------------------------------------------------------------------------

def test_a_batch_is_laid_in_natural_order_and_folders_are_opened(tmp_path: Path):
    folder = tmp_path / "scans"
    folder.mkdir()
    for name in ("page10.png", "page2.png", "page²3.png", "notes.txt"):  # A superscript digit, not a number to count
        (folder / name).write_bytes(b"")
    loose = tmp_path / "page1.png"
    loose.write_bytes(b"")
    assert [path.name for path in expand([folder, loose])] == ["page1.png", "page2.png", "page10.png", "page²3.png"]


@pytest.mark.parametrize("suffix", ["png", "jpg", "bmp", "gif", "tif", "webp"])
def test_every_image_format_becomes_one_page_of_its_own_size(library: Library, tmp_path: Path, suffix: str):
    (source,), skipped = library.open([make_image(tmp_path / f"picture.{suffix}", (300, 200))])
    assert not skipped and source.kind == "image"
    (page,) = source.describe()["pages"]
    assert page["width"] / page["height"] == pytest.approx(1.5)
    assert red_corner(source.doc[0]) == "tl"


def test_files_that_cannot_be_used_are_left_out_with_a_reason(library: Library, tmp_path: Path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    other = tmp_path / "notes.txt"
    other.write_text("hello")
    sources, skipped = library.open([broken, other, tmp_path / "missing.pdf", make_pdf(tmp_path / "good.pdf")])
    assert [source.path.name for source in sources] == ["good.pdf"]
    assert {entry["name"] for entry in skipped} == {"broken.pdf", "notes.txt", "missing.pdf"}


def test_a_protected_pdf_opens_with_its_password_only(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "secret.pdf", password="open sesame")])
    assert source.locked and source.describe()["pages"] == []
    with pytest.raises(UserError):
        library.get(source.id)
    with pytest.raises(UserError):
        library.unlock(source.id, "wrong")
    assert len(library.unlock(source.id, "open sesame").describe()["pages"]) == 3


def test_a_page_is_rendered_at_the_width_asked_for(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf")])
    pixmap = pymupdf.Pixmap(library.render(source.id, 0, 200))
    assert (pixmap.width, pixmap.height) == (200, 300)


# --- Writing out -----------------------------------------------------------------------------------------------------

def test_pages_of_several_files_are_written_in_the_order_of_the_desk(library: Library, tmp_path: Path):
    (a, b), _ = library.open([make_pdf(tmp_path / "a.pdf"), make_pdf(tmp_path / "b.pdf", 2)])
    pages = [PageRef(b.id, 1), *refs(a, [2, 0]), PageRef(b.id, 0)]
    written = export(library, Plan(pages), tmp_path / "out.pdf")
    assert written.files == [tmp_path / "out.pdf"]
    assert texts(tmp_path / "out.pdf") == ["b 2", "a 3", "a 1", "b 1"]


@pytest.mark.parametrize(("rotation", "corner"), [(0, "tl"), (90, "tr"), (180, "br"), (270, "bl")])
def test_a_turned_page_is_written_turned_clockwise(library: Library, tmp_path: Path, rotation: int, corner: str):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 1)])
    export(library, Plan(refs(source, rotation=rotation)), tmp_path / "out.pdf")
    with pymupdf.open(tmp_path / "out.pdf") as doc:
        assert red_corner(doc[0]) == corner
    export(library, Plan(refs(source, rotation=rotation), format="png"), tmp_path / "out.png")
    with pymupdf.open(tmp_path / "out.png") as image:
        assert red_corner(image[0]) == corner


def test_an_image_is_written_as_a_picture_at_its_own_pixels(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_image(tmp_path / "photo.jpg", (300, 200))])
    for rotation, size in ((0, (300, 200)), (90, (200, 300))):
        export(library, Plan(refs(source, rotation=rotation), format="png"), tmp_path / f"turned{rotation}.png")
        picture = pymupdf.Pixmap(tmp_path / f"turned{rotation}.png")
        assert (picture.width, picture.height) == size
    whole = pymupdf.Pixmap(cut(library, PageRef(source.id, 0), (0, 0, 1, 1), "png"))
    assert (whole.width, whole.height) == (300, 200)


@pytest.mark.parametrize(("rotation", "corner"), [(0, "tl"), (90, "tr"), (180, "br"), (270, "bl")])
def test_svg_is_one_vector_file_per_page_turned_like_the_page(library: Library, tmp_path: Path, rotation: int,
                                                              corner: str):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 2)])
    written = export(library, Plan(refs(source, rotation=rotation), format="svg"), tmp_path / "out.svg")
    assert [file.name for file in written.files] == ["out_1.svg", "out_2.svg"]
    size = (600, 400) if rotation % 180 else (400, 600)
    for file in written.files:
        svg = file.read_text(encoding="utf-8")
        assert "<path" in svg and "<image" not in svg
        with pymupdf.open(file) as drawing:
            assert tuple(drawing[0].rect) == pytest.approx((0, 0, *size))
            assert red_corner(drawing[0]) == corner


def test_the_source_can_be_replaced_by_what_is_written(library: Library, tmp_path: Path):
    path = make_pdf(tmp_path / "a.pdf")
    (source,), _ = library.open([path])
    export(library, Plan(refs(source, [2, 1])), path)
    assert texts(path) == ["a 3", "a 2"]


def test_bookmarks_follow_their_pages(library: Library, tmp_path: Path):
    files = [make_pdf(tmp_path / "a.pdf", bookmarks=True), make_pdf(tmp_path / "b.pdf", 2, bookmarks=True)]
    (a, b), _ = library.open(files)
    export(library, Plan([*refs(b), PageRef(a.id, 2)]), tmp_path / "out.pdf")
    with pymupdf.open(tmp_path / "out.pdf") as doc:
        assert doc.get_toc() == [[1, "Chapter 1", 1], [1, "Chapter 2", 2], [1, "Chapter 3", 3]]


def test_a_password_protects_the_written_pdf_and_none_frees_a_protected_one(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "secret.pdf", password="old")])
    library.unlock(source.id, "old")
    export(library, Plan(refs(source)), tmp_path / "free.pdf")
    with pymupdf.open(tmp_path / "free.pdf") as doc:
        assert not doc.needs_pass
    export(library, Plan(refs(source), password="new"), tmp_path / "locked.pdf")
    with pymupdf.open(tmp_path / "locked.pdf") as doc:
        assert doc.needs_pass
    assert len(texts(tmp_path / "locked.pdf", "new")) == 3


def test_splitting_by_page_count(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 5)])
    written = export(library, Plan(refs(source), split_by="count", split_value=2), tmp_path / "out.pdf")
    assert [file.name for file in written.files] == ["out_1.pdf", "out_2.pdf", "out_3.pdf"]
    assert [len(texts(file)) for file in written.files] == [2, 2, 1]


def test_splitting_by_size_keeps_every_page_and_every_file_within_the_limit(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 12, ballast=100_000)])
    limit = 0.35  # MB: three pages of about 100 KB fit, four do not.
    written = export(library, Plan(refs(source), split_by="size", split_value=limit), tmp_path / "out.pdf")
    assert written.oversized == 0
    assert [len(texts(file)) for file in written.files] == [3, 3, 3, 3]
    assert all(file.stat().st_size <= limit * 1024**2 for file in written.files)
    assert sum((texts(file) for file in written.files), []) == [f"a {number}" for number in range(1, 13)]


def test_a_page_larger_than_the_limit_is_written_alone_and_counted(library: Library, tmp_path: Path):
    (small, big), _ = library.open([make_pdf(tmp_path / "a.pdf", 2), make_pdf(tmp_path / "b.pdf", 1, ballast=300_000)])
    pages = [PageRef(small.id, 0), PageRef(big.id, 0), PageRef(small.id, 1)]
    written = export(library, Plan(pages, split_by="size", split_value=0.1), tmp_path / "out.pdf")
    assert written.oversized == 1
    assert [texts(file) for file in written.files] == [["a 1"], ["b 1"], ["a 2"]]


def test_numbered_files_are_not_replaced_without_asking(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 2)])
    plan = Plan(refs(source), format="png")
    (tmp_path / "out_2.png").write_bytes(b"mine")
    with pytest.raises(Conflict) as conflict:
        export(library, plan, tmp_path / "out.png")
    assert conflict.value.names == ["out_2.png"]
    assert not (tmp_path / "out_1.png").exists()
    assert len(export(library, plan, tmp_path / "out.png", overwrite=True).files) == 2


@pytest.mark.parametrize("change", [{"format": "gif"}, {"split": {"by": "day", "value": 1}}, {"fit": "stretch"}])
def test_a_plan_with_an_unknown_choice_is_refused(change: dict):
    with pytest.raises(UserError):
        Plan.parse({"pages": [{"source": "s1", "index": 0}], **change})


def test_an_image_is_written_at_its_own_size_or_fitted_on_a4(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_image(tmp_path / "wide.png", (300, 200))])
    export(library, Plan(refs(source)), tmp_path / "keep.pdf")
    with pymupdf.open(tmp_path / "keep.pdf") as doc:
        assert doc[0].rect.width / doc[0].rect.height == pytest.approx(1.5)
    export(library, Plan(refs(source), fit="a4"), tmp_path / "landscape.pdf")
    with pymupdf.open(tmp_path / "landscape.pdf") as doc:
        assert tuple(doc[0].rect)[2:] == pytest.approx((A4.height, A4.width))
    export(library, Plan(refs(source, rotation=90), fit="a4"), tmp_path / "portrait.pdf")
    with pymupdf.open(tmp_path / "portrait.pdf") as doc:
        assert tuple(doc[0].rect)[2:] == pytest.approx((A4.width, A4.height))
        pixmap = doc[0].get_pixmap(dpi=36)  # The red square is now top-right, inside the margin.
        red = [(x, y) for x in range(pixmap.width) for y in range(pixmap.height) if is_red(pixmap, x, y)]
        assert red and min(x for x, _ in red) > pixmap.width / 2 and max(y for _, y in red) < pixmap.height / 2


def test_a_failed_save_says_whether_another_program_holds_the_file(tmp_path: Path):
    held = tmp_path / "held.pdf"
    held.write_bytes(b"")
    kernel32 = ctypes.WinDLL("kernel32")  # An instance of its own: the app's settings of the functions stay untouched.
    kernel32.CreateFileW.restype = ctypes.wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
    handle = kernel32.CreateFileW(str(held), 0x80000000, 0, None, 3, 0, None)  # GENERIC_READ, sharing nothing
    try:
        with pytest.raises(UserError, match="ほかのアプリがこのファイルを開いています"):
            write_file(held, b"%PDF")
    finally:
        kernel32.CloseHandle(handle)
    with pytest.raises(UserError, match="保存先に書き込めません"):
        write_file(tmp_path, b"%PDF")  # A folder stands where the file would go.


# --- Cutting out -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_the_region_cut_is_the_region_drawn_on_the_displayed_page(library: Library, tmp_path: Path, rotation: int):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 1, size=(400, 600))])
    with pymupdf.open() as shown:  # Where the red square sits on the displayed page, as fractions
        shown.insert_pdf(source.doc)
        shown[0].set_rotation(rotation)
        width, height = shown[0].rect.width, shown[0].rect.height
    square_w, square_h = 40 / width, 40 / height
    x0 = 0 if rotation in (0, 270) else 1 - square_w
    y0 = 0 if rotation in (0, 90) else 1 - square_h
    data = cut(library, PageRef(source.id, 0, rotation), (x0, y0, x0 + square_w, y0 + square_h), "png")
    pixmap = pymupdf.Pixmap(data)
    assert pixmap.width == pytest.approx(40 / 72 * 300, abs=2) and pixmap.height == pytest.approx(40 / 72 * 300, abs=2)
    for x, y in ((5, 5), (pixmap.width - 6, pixmap.height - 6), (pixmap.width // 2, pixmap.height // 2)):
        assert is_red(pixmap, x, y)  # Red all over: exactly the square


def test_a_cut_stays_vector_in_svg_and_pdf(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 1)])
    box = (0.1, 0.1, 0.6, 0.3)  # Around the text "a 1"
    svg = cut(library, PageRef(source.id, 0), box, "svg").decode("utf-8")
    assert 'width="200"' in svg and 'height="120"' in svg and "<path" in svg and "<image" not in svg
    with pymupdf.open("pdf", cut(library, PageRef(source.id, 0), box, "pdf")) as doc:
        assert tuple(doc[0].rect)[2:] == pytest.approx((200, 120))
        assert doc[0].get_text().strip() == "a 1"


def test_a_cut_as_jpg_is_the_same_picture_as_png(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 1)])
    box = (0.1, 0.1, 0.6, 0.3)
    data = cut(library, PageRef(source.id, 0), box, "jpg")
    assert data.startswith(bytes((0xFF, 0xD8)))  # A JPEG
    jpg, png = pymupdf.Pixmap(data), pymupdf.Pixmap(cut(library, PageRef(source.id, 0), box, "png"))
    assert (jpg.width, jpg.height) == (png.width, png.height)


def test_a_region_too_small_is_refused(library: Library, tmp_path: Path):
    (source,), _ = library.open([make_pdf(tmp_path / "a.pdf", 1)])
    with pytest.raises(UserError):
        cut(library, PageRef(source.id, 0), (0.5, 0.5, 0.501, 0.9), "png")
