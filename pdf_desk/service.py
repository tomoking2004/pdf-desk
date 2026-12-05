"""What the page can ask for. Each action (Service.ACTIONS) is one request: it takes and returns plain JSON values."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from . import figures, windows
from .cutout import cut
from .errors import Conflict, UserError
from .export import Plan, export, write_file
from .settings import Settings
from .sources import Library, PageRef, Source

log = logging.getLogger(__name__)

# The endings a file of each format may carry; a name with another ending gets the format's own added.
SUFFIXES_OF = {"pdf": {".pdf"}, "png": {".png"}, "jpg": {".jpg", ".jpeg"}, "svg": {".svg"}}


class Shell(Protocol):
    """The window around the page: its file dialogs and its frame."""

    def pick_files(self, folder: Path | None) -> list[Path]:
        """Ask for PDFs and images to open. Empty when cancelled."""

    def pick_save(self, name: str, suffix: str, folder: Path | None) -> Path | None:
        """Ask where to save a file of the given suffix. None when cancelled."""

    def dress(self, caption: str, text: str, dark: bool) -> None:
        """Colour the window's frame like the page."""

    def guard(self, unsaved: bool) -> None:
        """Note whether closing the window now would lose work."""

    def answer_close(self, sure: bool) -> None:
        """Take the user's answer to "close and lose the work?": close the window, or leave it open."""


class Service:
    """The requests of the page, answered with the library of sources, the settings, and the window."""

    # The methods a request may name (see server.py).
    ACTIONS = frozenset({
        "state", "open", "unlock", "export", "figures", "cutout", "reveal", "remember", "theme", "guard", "close"})

    def __init__(self, library: Library, settings: Settings, shell: Shell,
                 launch_paths: list[Path] | None = None) -> None:
        self.library = library
        self._settings = settings
        self._shell = shell
        self._launch_paths = launch_paths or []
        self._written: set[Path] = set()  # Only files this run wrote can be revealed.

    # --- Opening ---------------------------------------------------------------------------------------------------

    def state(self) -> dict:
        """What the page needs when it starts: the remembered preferences, and the files the app was started with."""
        paths, self._launch_paths = self._launch_paths, []
        return {"preferences": self._settings.preferences(), **self._opened(paths)}

    def open(self, paths: list[str] | None = None) -> dict:
        """Lay files on the desk: the given ones, or the ones chosen in the file dialog."""
        chosen = [Path(path) for path in paths] if paths else self._shell.pick_files(self._folder("opened"))
        return self._opened(chosen)

    def _opened(self, paths: list[Path]) -> dict:
        if not paths:
            return {"sources": [], "skipped": []}
        sources, skipped = self.library.open(paths)
        if sources:
            self._settings.update({"opened": str(sources[-1].path.parent)})
        return {"sources": [source.describe() for source in sources], "skipped": skipped}

    def unlock(self, id: str, password: str) -> dict:  # The name is the one in the request.
        """Open a password-protected file with the password the user typed."""
        return {"source": self.library.unlock(id, password).describe()}

    # --- Writing ---------------------------------------------------------------------------------------------------

    def export(self, name: str = "", path: str | None = None, overwrite: bool = False, **raw_plan: object) -> dict:
        """Write pages out. Without a path, the save dialog asks for one.

        Returns the files written; {"cancelled": true} when the dialog was dismissed; or the names that would be
        replaced without having been asked about ({"conflict": [...], "path": ...}), to ask and send again.
        """
        plan = Plan.parse(raw_plan)
        target = self._target(path, name, plan.format, self.library.get(plan.pages[0].source))
        if target is None:
            return {"cancelled": True}
        try:
            written = export(self.library, plan, target, overwrite=overwrite)
        except Conflict as conflict:
            return {"conflict": conflict.names, "path": str(target)}
        return self._saved(written.files) | {"oversized": written.oversized}

    def figures(self, page: dict) -> dict:
        """Find the figures on a page, as boxes in fractions of the displayed page: each can be cut out as it is."""
        return {"figures": figures.find(self.library, PageRef.parse(page))}

    def cutout(self, page: dict, box: list[float], format: str, name: str = "",
               path: str | None = None) -> dict:
        """Cut a region out of a page and save it. Without a path, the save dialog asks for one."""
        ref = PageRef.parse(page)
        if len(box) != 4:
            raise UserError("範囲が正しくありません")
        data = cut(self.library, ref, tuple(float(value) for value in box), format)  # Fails before the dialog opens.
        target = self._target(path, name, format, self.library.get(ref.source))
        if target is None:
            return {"cancelled": True}
        write_file(target, data)
        return self._saved([target])

    def _target(self, path: str | None, name: str, suffix: str, source: Source) -> Path | None:
        """Return where to write: the given path, or the answer of the save dialog (None when dismissed)."""
        target = Path(path) if path else self._shell.pick_save(
            name or source.path.stem, suffix, self._folder("saved") or source.path.parent)
        if target is not None and target.suffix.lower() not in SUFFIXES_OF[suffix]:
            target = target.with_name(f"{target.name}.{suffix}")
            if target.exists():  # The dialog asked about the name as typed, not about this one.
                raise UserError(f"「{target.name}」が既にあります。別の名前で保存してください")
        return target

    def _saved(self, files: list[Path]) -> dict:
        self._written.update(files)
        self._settings.update({"saved": str(files[0].parent)})
        return {"files": [str(file) for file in files]}

    def reveal(self, path: str) -> dict:
        """Show a file this run wrote in Explorer."""
        target = Path(path)
        if target not in self._written or not target.exists():
            raise UserError("ファイルが見つかりません。移動したか、削除されています")
        windows.reveal(target)
        return {}

    # --- Preferences and the window --------------------------------------------------------------------------------

    def remember(self, preferences: dict) -> dict:
        """Keep the page's preferences (the pages' size, the look, the export and cut-out options) for the next run."""
        self._settings.update({"page": self._settings.preferences() | preferences})
        return {}

    def keep_in_sendto(self) -> None:
        """Keep the app in Explorer's "Send to" menu: add it when it is not there, or when the exe has moved."""
        target = windows.sendto_target()
        if target is None or (self._settings.get("sendto") == target and not windows.sendto_is_missing()):
            return
        try:
            windows.add_to_sendto(target)
        except Exception:  # PowerShell or the script host may be blocked on this PC; the app works without.
            log.exception("cannot add the app to the Send to menu")
        else:
            self._settings.update({"sendto": target})

    def theme(self, caption: str, text: str, dark: bool) -> dict:
        """Colour the window's frame in the page's colours (sent whenever the page's look changes)."""
        self._shell.dress(caption, text, bool(dark))
        return {}

    def guard(self, unsaved: bool) -> dict:
        """Note whether the desk holds work that closing the window would lose (sent whenever that changes)."""
        self._shell.guard(bool(unsaved))
        return {}

    def close(self, sure: bool) -> dict:
        """Take the user's answer to the page's "close and lose the work?"."""
        self._shell.answer_close(bool(sure))
        return {}

    def _folder(self, key: str) -> Path | None:
        """Return a remembered folder, if it still exists."""
        folder = self._settings.get(key)
        return Path(folder) if folder and Path(folder).is_dir() else None
