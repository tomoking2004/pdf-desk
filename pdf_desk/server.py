"""The local HTTP server between the page and the service.

It serves the page's files, answers `POST /api/<action>` with JSON, and renders pages as images.
It listens on 127.0.0.1 (at a port chosen by Windows, unless one is given), and every /api request must carry the
token of this run: no other page in a browser, and no other program that merely finds the port, can make the app
read or write files.
The page's own files are served from a table made at the start, so no request can name a path outside it.
"""

from __future__ import annotations

import json
import logging
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .errors import UserError
from .service import Service

log = logging.getLogger(__name__)

UI_DIR = Path(__file__).with_name("ui")  # The page's files
TOKEN_HEADER = "X-Desk-Token"
MAX_BODY = 4 * 1024**2
PAGE_IMAGE = re.compile(r"/api/sources/(\w+)/pages/(\d+)")
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".ico": "image/x-icon"}
UNEXPECTED = "うまくいきませんでした。もう一度試してください"


class DeskServer(ThreadingHTTPServer):
    """The server of one run of the app, with what its requests need: the service, the token and the page's files."""

    daemon_threads = True

    def __init__(self, service: Service, token: str, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.service = service
        self.token = token
        # Every file of the page, by its address. A request is looked up here and never turned into a path.
        self.files = {f"/{file.relative_to(UI_DIR).as_posix()}": file for file in UI_DIR.rglob("*")
                      if file.is_file() and file.suffix in CONTENT_TYPES}

    @property
    def url(self) -> str:
        """The address of the page. The token rides in the fragment, so fetching the page itself does not send it."""
        return f"http://127.0.0.1:{self.server_port}/#{self.token}"


class Handler(BaseHTTPRequestHandler):
    """One connection of the page: its requests are answered one after another."""

    server: DeskServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # The signature is the base class's.
        log.debug(format, *args)

    # --- Routing ---------------------------------------------------------------------------------------------------

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        path = unquote(url.path)
        if not path.startswith("/api/"):
            self._static(path)
            return
        query = parse_qs(url.query)
        if not self._allowed(query.get("t", [""])[0]):
            return
        match = PAGE_IMAGE.fullmatch(path)
        width = query.get("w", ["320"])[0]
        if match and width.isascii() and width.isdigit():
            library = self.server.service.library
            self._answer(lambda: library.render(match[1], int(match[2]), int(width)), image=True)
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": UNEXPECTED})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        action = path.removeprefix("/api/") if path.startswith("/api/") else ""  # Nothing else is an action.
        given = self.headers.get("Content-Length") or "0"
        length = int(given) if given.isascii() and given.isdigit() else MAX_BODY + 1  # Not a length: refused unread.
        # A body of an ordinary size is read even when the request is refused: closing on unread bytes resets the
        # connection, and the refusal would not arrive.
        body = self.rfile.read(length) if length <= MAX_BODY else b""
        if not self._allowed(self.headers.get(TOKEN_HEADER, "")):
            return
        if action not in Service.ACTIONS or length > MAX_BODY:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": UNEXPECTED})
            return
        self._answer(lambda: getattr(self.server.service, action)(**(json.loads(body) if body else {})))

    def _allowed(self, token: str) -> bool:
        """Whether the request comes from this run's page: it names this server as its host and carries the token."""
        if self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}" and token == self.server.token:
            return True
        self._send_json(HTTPStatus.FORBIDDEN, {"error": UNEXPECTED})
        return False

    # --- Answers ---------------------------------------------------------------------------------------------------

    def _answer(self, work, *, image: bool = False) -> None:
        """Run the work and send its result. A UserError's sentence goes to the page; anything else goes to the log."""
        try:
            result = work()
        except UserError as error:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except Exception:  # The page gets a plain sentence; the details are in the log.
            log.exception("%s failed", self.path.split("?")[0])
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": UNEXPECTED})
        else:
            if image:  # A page of a source never changes, so the web view may keep its picture for good.
                self._send(HTTPStatus.OK, result, "image/png", "private, max-age=31536000, immutable")
            else:
                self._send_json(HTTPStatus.OK, result)

    def _static(self, path: str) -> None:
        file = self.server.files.get("/index.html" if path == "/" else path)
        if file is None:
            self._send(HTTPStatus.NOT_FOUND, b"", "text/plain", "no-store")
            return
        self._send(HTTPStatus.OK, file.read_bytes(), CONTENT_TYPES[file.suffix], "no-cache")

    def _send_json(self, status: HTTPStatus, value: dict) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json", "no-store")

    def _send(self, status: HTTPStatus, body: bytes, content_type: str, cache: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if status != HTTPStatus.OK:  # A refused request may not have been read to its end: the connection ends here.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)
