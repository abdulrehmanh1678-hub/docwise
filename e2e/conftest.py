import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

ROOT = Path(__file__).parent.parent
PASSWORD = "a-long-test-password"
SITES: dict[str, dict[str, str]] = {}  # The shop's address to the app that its widget loads from.


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture(scope="session")
def shop() -> Iterator[str]:
    """A made-up shop's website that carries the widget. It is on another port, so another origin."""
    app: dict[str, str] = {}

    class Site(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            page = (
                (ROOT / "sample" / "website.html")
                .read_text("utf-8")
                .replace("http://localhost:8000", app["url"])
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

        def log_message(self, *_: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    SITES[url] = app
    yield url
    server.shutdown()


@pytest.fixture(scope="session")
def app(shop: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    SITES[shop]["url"] = url
    environment = {
        **os.environ,
        "DOCWISE_DATA": str(tmp_path_factory.mktemp("data")),
        "DOCWISE_OWNER_PASSWORD": PASSWORD,
        "DOCWISE_BUSINESS": "Larkspur Pottery Studio",
        "DOCWISE_CONTACT": "hello@larkspurpottery.example or 01632 960142",
        "DOCWISE_STARTERS": "What are your opening hours?|How much is the wheel taster?|Can I put a mug in the dishwasher?",
        "DOCWISE_EMBED_ORIGINS": shop,
        "DOCWISE_QUESTIONS_PER_MINUTE": "1000",
    }
    command = [
        sys.executable,
        "-m",
        "docwise.cli",
        "serve",
        "--port",
        str(port),
        "--load",
        "sample/documents",
    ]
    server = subprocess.Popen(command, cwd=ROOT, env=environment)
    for _ in range(240):
        try:
            urllib.request.urlopen(f"{url}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    yield url
    server.terminate()
    server.wait(10)


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch(channel="chrome")
        yield chrome
        chrome.close()


@pytest.fixture
def context(browser: Browser) -> Iterator[BrowserContext]:
    context = browser.new_context(viewport={"width": 1100, "height": 800}, locale="en-GB")
    yield context
    context.close()


@pytest.fixture
def page(context: BrowserContext) -> Iterator[Page]:
    """A page that fails the test on any script error or anything the security policy blocks."""
    page = context.new_page()
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("console", lambda line: problems.append(line.text) if line.type == "error" else None)
    yield page
    expected = ("401", "422")  # The browser also logs refusals that a test asks for.
    assert [problem for problem in problems if not any(code in problem for code in expected)] == []
