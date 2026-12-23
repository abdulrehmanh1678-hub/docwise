from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import A5
from reportlab.pdfgen.canvas import Canvas

from docwise.app import create_app
from docwise.config import Settings
from docwise.documents import read
from docwise.store import Document, Store

PASSWORD = "a-long-test-password"
SAMPLE = Path(__file__).parent.parent / "sample" / "documents"

SHOP = """\
# Bean There coffee

## Prices

| Drink | Small | Large |
|---|---|---|
| Espresso | £2.10 | |
| Latte | £3.20 | £3.90 |

## Delivery

We deliver beans on Tuesdays and Fridays. Delivery costs £4. Orders over £30 go free.

## Returns

Unopened bags can be returned within 14 days. Send a photo if a bag arrives damaged.
"""


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "docwise.db")


@pytest.fixture
def add(store: Store) -> Callable[..., Document]:
    def add(text: str = SHOP, name: str = "shop.md") -> Document:
        return store.add(read(name, text.encode()), text.encode())

    return add


@pytest.fixture
def make_client(tmp_path: Path) -> Iterator[Callable[..., TestClient]]:
    opened: list[TestClient] = []

    def make(model: object = None, embedder: object = None, **settings: object) -> TestClient:
        values = {"data": tmp_path, "owner_password": PASSWORD, "business": "Bean There", **settings}
        app = create_app(Settings(**values), model, embedder)  # type: ignore[arg-type]
        client = TestClient(app, base_url="http://docwise.test")
        client.__enter__()
        opened.append(client)
        return client

    yield make
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@pytest.fixture
def owner(client: TestClient) -> TestClient:
    assert client.post("/api/owner/session", json={"password": PASSWORD}).status_code == 204
    return client


def make_pdf(*pages: list[str], title: str = "", password: str | None = None) -> bytes:
    out = BytesIO()
    canvas = Canvas(out, pagesize=A5, encrypt=password)
    canvas.setTitle(title)
    for lines in pages:
        y = 540
        for line in lines:
            canvas.drawString(40, y, line)
            y -= 16
        canvas.showPage()
    canvas.save()
    return out.getvalue()
