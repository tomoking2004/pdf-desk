"""Code is written in English: Japanese is allowed only in the strings shown to the user."""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLACES = ("pdf_desk/**/*.py", "tests/**/*.py", "scripts/**/*", "pdf_desk/ui/js/**/*.js", "pdf_desk/ui/style.css",
          "pdf_desk/ui/index.html", "*.bat", "*.toml")

# What JavaScript writes literally: strings, templates, and regular expressions (after a character no value ends with).
# A template is taken up to the next backtick, so one nested inside `${}` is not understood.
JS_PIECE = re.compile(r"""
    //[^\n]* | /\*.*?\*/
  | '(?:\\.|[^'\\\n])*' | "(?:\\.|[^"\\\n])*" | `(?:\\.|[^`\\])*`
  | (?<=[(,=:\[!&|?{};])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n])+/
""", re.S | re.X)
QUOTED = re.compile(r""""[^"\n]*"|'[^'\n]*'""")

Found = Iterator[tuple[int, str]]  # The number of a line that breaks the rule, and the line


def everything(text: str, first: int = 1) -> Found:
    """Find the lines that hold a character outside ASCII, numbering them from `first`."""
    for number, line in enumerate(text.split("\n"), start=first):
        if not line.isascii():
            yield number, line.strip()


def blank(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match[0])


def python(text: str) -> Found:
    """Look at comments, docstrings (any string that is a statement of its own) and names."""
    opening = True  # Whether the next token opens a statement
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type in (tokenize.COMMENT, tokenize.NAME) or (token.type == tokenize.STRING and opening):
            yield from everything(token.string, token.start[0])
        if token.type not in (tokenize.COMMENT, tokenize.NL):
            opening = token.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)


def javascript(text: str) -> Found:
    """Look at what is left without the literals: comments and names."""
    return everything(JS_PIECE.sub(lambda piece: piece[0] if piece[0].startswith(("//", "/*")) else blank(piece), text))


def html(text: str) -> Found:
    """Look at the comments."""
    for comment in re.finditer(r"<!--.*?-->", text, re.S):
        yield from everything(comment[0], text.count("\n", 0, comment.start()) + 1)


def unquoted(text: str) -> Found:
    """Look at what stands outside quotes."""
    return everything(QUOTED.sub(blank, text))


CHECKS = {".py": python, ".js": javascript, ".css": everything, ".html": html,
          ".ps1": unquoted, ".bat": unquoted, ".toml": unquoted}


def test_japanese_is_only_in_strings_shown_to_the_user():
    files = sorted({path for place in PLACES for path in ROOT.glob(place) if path.suffix in CHECKS})
    assert {path.suffix for path in files} == set(CHECKS)  # Every kind of file was found where it is expected.
    found = [f"{path.relative_to(ROOT).as_posix()}:{number}: {line}" for path in files  # A .ps1 file opens with a BOM.
             for number, line in CHECKS[path.suffix](path.read_text(encoding="utf-8-sig"))]
    assert not found, "Japanese outside the strings shown to the user:\n" + "\n".join(found)


A = "あ"  # A Japanese letter


@pytest.mark.parametrize(("check", "text", "lines"), [
    (python, f'x = "{A}"  # Fine\n# {A}\ndef f():\n    """Two lines.\n    {A}"""\n{A} = 1\n', [2, 5, 6]),
    (javascript, f'a = "{A}", b =`{A} ${{a}}`, c = /[{A}]/; // Fine\n// {A}\nlet {A} = 1; /*\n{A} */\n', [2, 3, 4]),
    (everything, f"a {{ color: red }}\na::after {{ content: '{A}' }}\n", [2]),
    (html, f"<p>{A}</p>\n<!-- Fine -->\n<!--\n{A} -->\n", [4]),
    (unquoted, f'echo "{A}"\nrem {A}\n', [2]),
])
def test_the_check_finds_japanese_where_it_must_not_be(check, text: str, lines: list[int]):
    assert [number for number, _ in check(text)] == lines
