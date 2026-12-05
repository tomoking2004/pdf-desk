"""What the app remembers between runs: the page's preferences, the folders last used, the exe put in "Send to"."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def data_dir() -> Path:
    """Return the folder of the settings and the log (%LOCALAPPDATA%\\PDFDesk, or PDF_DESK_DATA when set)."""
    override = os.environ.get("PDF_DESK_DATA")
    folder = Path(override) if override else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PDFDesk"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class Settings:
    """A small dictionary kept in settings.json. A file that cannot be read counts as empty."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or data_dir() / "settings.json"
        self._lock = threading.Lock()
        try:
            loaded = json.loads(self._path.read_text(encoding="utf-8"))
            self._values: dict = loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            self._values = {}

    def get(self, key: str, default: Any = None) -> Any:
        """Return a remembered value, or the default when there is none."""
        return self._values.get(key, default)

    def preferences(self) -> dict:
        """Return the page's preferences, or none when the file holds something else under their key."""
        page = self._values.get("page")
        return page if isinstance(page, dict) else {}

    def update(self, values: dict) -> None:
        """Merge the values in and save. A failure to save is logged: forgetting a preference must not stop the work."""
        with self._lock:
            self._values.update(values)
            try:
                temporary = self._path.with_suffix(".tmp")
                temporary.write_text(json.dumps(self._values, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary.replace(self._path)
            except OSError:
                log.exception("cannot save the settings")
