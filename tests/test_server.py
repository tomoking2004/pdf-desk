"""The local server and the service behind it: what is served without the token, what is refused, what is kept."""

from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest

from conftest import make_pdf
from pdf_desk.app import NoShell
from pdf_desk.server import TOKEN_HEADER, DeskServer
from pdf_desk.service import Service
from pdf_desk.settings import Settings
from pdf_desk.sources import Library

TOKEN = "token-of-this-run"


@pytest.fixture
def server(tmp_path: Path):
    service = Service(Library(), Settings(tmp_path / "settings.json"), NoShell())
    server = DeskServer(service, TOKEN)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def ask(server: DeskServer, method: str, path: str, body: str = "", token: str = "") -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        connection.request(method, path, body.encode(), {TOKEN_HEADER: token} if token else {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_the_page_is_served_without_the_token(server: DeskServer):
    assert ask(server, "GET", "/")[0] == 200
    assert ask(server, "GET", "/js/main.js")[0] == 200


@pytest.mark.parametrize("path", [
    "/../service.py", "/%2e%2e/service.py", "/..%5cservice.py", "/js/../../service.py", "/C:/Windows/win.ini",
    "/%5C%5C127.0.0.1%5Cshare%5Cx.js",  # A network path: it must not even be looked at.
    "/nothing.js",
])
def test_only_the_files_of_the_page_are_served(server: DeskServer, path: str):
    assert ask(server, "GET", path)[0] == 404


def test_requests_need_the_token(server: DeskServer, tmp_path: Path):
    body = f'{{"paths": ["{make_pdf(tmp_path / "a.pdf").as_posix()}"]}}'
    assert ask(server, "POST", "/api/open", body)[0] == 403
    assert ask(server, "POST", "/api/open", body, "another")[0] == 403
    status, answer = ask(server, "POST", "/api/open", body, TOKEN)
    assert status == 200 and b'"a.pdf"' in answer
    assert ask(server, "GET", "/api/sources/s1/pages/0?w=64")[0] == 403
    assert ask(server, "GET", f"/api/sources/s1/pages/0?w=64&t={TOKEN}")[0] == 200
    assert ask(server, "GET", f"/api/sources/s1/pages/0?w=wide&t={TOKEN}")[0] == 404


@pytest.mark.parametrize("path", ["state", "/state", "/js/state", "/apistate"])
def test_actions_are_answered_only_under_api(server: DeskServer, path: str):
    assert ask(server, "POST", "/api/state", "", TOKEN)[0] == 200
    assert ask(server, "POST", path, "", TOKEN)[0] == 404


@pytest.mark.parametrize("length", ["-1", "many"])
def test_a_body_length_that_is_not_one_is_refused_without_waiting(server: DeskServer, length: str):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        connection.putrequest("POST", "/api/state")
        connection.putheader("Content-Length", length)
        connection.putheader(TOKEN_HEADER, TOKEN)
        connection.endheaders()
        assert connection.getresponse().status == 404
    finally:
        connection.close()


def test_preferences_that_are_not_a_dictionary_are_forgotten(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text('{"page": [1, 2]}', encoding="utf-8")
    service = Service(Library(), Settings(path), NoShell())
    assert service.state()["preferences"] == {}
    service.remember({"zoom": 200})
    assert Settings(path).preferences() == {"zoom": 200}
