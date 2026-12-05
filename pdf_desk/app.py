"""The app itself: the local server, and a native window (WebView2) that shows its page."""

from __future__ import annotations

import argparse
import json
import logging
import secrets
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import APP_NAME, __version__, windows
from .server import UI_DIR, DeskServer
from .service import Service
from .settings import Settings, data_dir
from .sources import IMAGE_SUFFIXES, Library

log = logging.getLogger(__name__)

SIZE, MIN_SIZE = (1120, 680), (720, 580)  # Logical pixels
ICON = UI_DIR / "icon.ico"
# What the window shows until the page paints: the page's --desk, light and dark (ui/style.css).
GROUND = {False: "#f5f5f7", True: "#1c1c1e"}
SAVE_TYPES = {"pdf": "PDF (*.pdf)", "png": "PNG (*.png)", "jpg": "JPEG (*.jpg)", "svg": "SVG (*.svg)"}
OPEN_TYPES = (
    f"PDF と画像 (*.pdf;{';'.join(f'*{suffix}' for suffix in sorted(IMAGE_SUFFIXES))})", "すべてのファイル (*.*)")


def setup_logging() -> None:
    """Log to app.log in the data folder, uncaught exceptions included (those of threads too)."""
    handler = RotatingFileHandler(data_dir() / "app.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    sys.excepthook = lambda *exc: log.critical("uncaught", exc_info=exc)
    threading.excepthook = lambda args: log.critical(
        "uncaught in a thread", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


class WindowShell:
    """The native window, as the service sees it."""

    def __init__(self, dark: bool) -> None:
        self.window = None
        self._dark = dark  # The look the window opens in, until the page says what it shows.
        self._hwnd: int | None = None
        self._unsaved = False
        self._asking = False  # The page is asking the user whether to close.
        self._sure = False  # The user has agreed to close.

    def attach(self) -> None:
        """Take the window's handle, and give the window its icon and colours.

        Called on the window's own thread, before it first appears.
        """
        try:
            self._hwnd = self.window.native.Handle.ToInt64()
            windows.set_window_icon(self._hwnd, ICON)
            self.dress(GROUND[self._dark], GROUND[not self._dark], self._dark)
        except Exception:  # Purely cosmetic, so a failure does not stop the launch.
            log.exception("cannot dress the window")

    def pick_files(self, folder: Path | None) -> list[Path]:
        import webview

        chosen = self.window.create_file_dialog(
            webview.FileDialog.OPEN, directory=str(folder or ""), allow_multiple=True, file_types=OPEN_TYPES)
        return [Path(path) for path in chosen or ()]

    def pick_save(self, name: str, suffix: str, folder: Path | None) -> Path | None:
        import webview

        chosen = self.window.create_file_dialog(
            webview.FileDialog.SAVE, directory=str(folder or ""), save_filename=f"{name}.{suffix}",
            file_types=(SAVE_TYPES[suffix],))
        if not chosen:
            return None
        return Path(chosen if isinstance(chosen, str) else chosen[0])

    def dress(self, caption: str, text: str, dark: bool) -> None:
        if self._hwnd is not None:
            windows.dress_window(self._hwnd, caption, text, dark)

    def guard(self, unsaved: bool) -> None:
        self._unsaved = unsaved

    def may_close(self) -> bool:
        """Answer the window's wish to close. When work would be lost, it stays open and the page asks the user.

        Called on the window's own thread, which must not wait for the page: the page is told from another thread.
        A second wish while the page is asking closes the window, so a page that cannot answer never locks it.
        """
        if self._sure or self._asking or not self._unsaved:
            return True
        self._asking = True
        threading.Thread(target=self.window.evaluate_js, args=("window.desk?.askToClose()",), daemon=True).start()
        return False

    def answer_close(self, sure: bool) -> None:
        self._asking = False
        if sure:
            self._sure = True
            threading.Thread(target=self.window.destroy, daemon=True).start()  # Not on the thread of the request


class NoShell:
    """No window (the server alone, for development): there are no dialogs, so requests must name their paths."""

    def pick_files(self, folder: Path | None) -> list[Path]:
        return []

    def pick_save(self, name: str, suffix: str, folder: Path | None) -> Path | None:
        return None

    def dress(self, caption: str, text: str, dark: bool) -> None:
        pass

    def guard(self, unsaved: bool) -> None:
        pass

    def answer_close(self, sure: bool) -> None:
        pass


def window_place() -> dict[str, int]:
    """Return where the window opens: the default size, shrunk to fit a small screen, in the middle of the screen.

    The place is given, not left to Windows, which steps each new window down until its foot is under the taskbar.
    """
    area = windows.work_area()
    if area is None:
        return dict(zip(("width", "height"), SIZE, strict=True))
    left, top, *room = area
    fitted = zip(SIZE, MIN_SIZE, room, strict=True)
    width, height = (round(max(low, min(size, space * .92))) for size, low, space in fitted)
    return {"width": width, "height": height,
            "x": round(left + max(0, room[0] - width) / 2), "y": round(top + max(0, room[1] - height) / 2)}


def opens_dark(settings: Settings) -> bool:
    """Whether the window opens dark: the look the user chose on the page, or else the one Windows is set to."""
    theme = settings.preferences().get("theme")
    return theme == "dark" if theme in ("light", "dark") else windows.system_is_dark()


def main() -> None:
    """Run the app until its window is closed."""
    parser = argparse.ArgumentParser(prog="pdf-desk", description=f"{APP_NAME} {__version__}")
    parser.add_argument("files", nargs="*", type=Path, help="PDFs and images to lay on the desk")
    parser.add_argument("--serve", action="store_true", help="run the server without a window and print its address")
    parser.add_argument("--port", type=int, default=0, help="port of the server (default: any free port)")
    parser.add_argument("--token", default="", help="token of the server (default: a random one)")
    args = parser.parse_args()

    setup_logging()
    log.info("%s %s starting", APP_NAME, __version__)
    settings = Settings()
    dark = opens_dark(settings)
    shell = NoShell() if args.serve else WindowShell(dark)
    service = Service(Library(), settings, shell, args.files)
    server = DeskServer(service, args.token or secrets.token_urlsafe(16), args.port)
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()

    if args.serve:
        print(server.url, flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            return

    import webview
    from webview.dom import DOMEventHandler

    threading.Thread(target=service.keep_in_sendto, name="sendto", daemon=True).start()

    window = shell.window = webview.create_window(
        APP_NAME, server.url, **window_place(), min_size=MIN_SIZE, background_color=GROUND[dark])

    def on_drop(event: dict) -> None:
        """Lay the dropped files on the desk. Only the window knows their full paths, so the page is told the result."""
        files = event.get("dataTransfer", {}).get("files", [])
        paths = [file["pywebviewFullPath"] for file in files if file.get("pywebviewFullPath")]
        if paths:
            result = service.open(paths)
            window.evaluate_js(f"window.desk?.receive({json.dumps(result)})")

    bound = threading.Event()

    def on_loaded() -> None:
        if not bound.is_set():  # Once: the listener lives on the document, and the page never navigates away.
            bound.set()
            window.dom.document.events.drop += DOMEventHandler(on_drop, True, False)

    window.events.before_show += shell.attach
    window.events.closing += shell.may_close
    window.events.loaded += on_loaded
    try:
        webview.start()
    finally:
        log.info("shutting down")
        server.shutdown()
