"""The web app: a chat page for visitors, the documents behind the answers, and an area for the owner."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from docwise import __version__, documents, writer
from docwise.answers import Answerer, Citation, Writer
from docwise.config import Settings
from docwise.security import SESSION_SECONDS, Guard, RateLimit, Sessions
from docwise.semantic import Embedder, LocalEmbedder
from docwise.store import Document, LoggedQuestion, Store
from docwise.text import clean

HERE = Path(__file__).parent
COOKIE = "docwise_owner"


class Ask(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]


class SentenceOut(BaseModel):
    text: str
    cells: list[tuple[str, str]]
    key: bool


class CitationOut(BaseModel):
    title: str
    file: str
    section: str
    page: int | None
    url: str
    sentences: list[SentenceOut]


class StatementOut(BaseModel):
    text: str
    citation: int


class RelatedOut(BaseModel):
    title: str
    section: str
    page: int | None
    url: str


class AnswerOut(BaseModel):
    id: str
    status: Literal["answered", "unknown", "unclear"]
    sure: bool
    text: str
    written_by: Literal["quotes", "model"]
    statements: list[StatementOut]
    citations: list[CitationOut]
    related: list[RelatedOut]


class Rating(BaseModel):
    id: str = Field(max_length=40)
    helpful: bool


class Login(BaseModel):
    password: str = Field(max_length=500)


class HeldOut(BaseModel):
    id: int
    title: str
    section: str
    text: str


def _cited(citation: Citation) -> CitationOut:
    return CitationOut(
        title=citation.title,
        file=citation.name,
        section=citation.section,
        page=citation.page,
        url=citation.url,
        sentences=[
            SentenceOut(text=sentence.text, cells=sentence.cells, key=sentence.number == citation.key)
            for sentence in citation.sentences
        ],
    )


def _related(citation: Citation) -> RelatedOut:
    return RelatedOut(title=citation.title, section=citation.section, page=citation.page, url=citation.url)


def create_app(
    settings: Settings | None = None, model: Writer | None = None, embedder: Embedder | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    store = Store(settings.data / "docwise.db")
    if model is None and settings.writer == "anthropic":
        model = writer.AnthropicWriter(
            settings.model, allowed=lambda: store.take_model_call(settings.model_calls_per_day)
        )
    if embedder is None and settings.semantic:
        embedder = LocalEmbedder(str(settings.data / "models"))
    answerer = Answerer(store, model, embedder)
    sessions = Sessions(store.secret, settings.owner_password)
    asking = RateLimit(settings.questions_per_minute, 60)
    logging_in = RateLimit(8, 300)
    pages = Jinja2Templates(HERE / "templates")

    app = FastAPI(title="docwise", version=__version__, docs_url=None, redoc_url=None)
    app.add_middleware(Guard, upload_bytes=settings.max_bytes, embed_origins=settings.embed_origins)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.state.store, app.state.answerer = store, answerer

    def page(request: Request, template: str, status: int = 200, **values: Any) -> HTMLResponse:
        return pages.TemplateResponse(
            request, template, {"settings": settings, "version": __version__, **values}, status_code=status
        )

    def limited(limit: RateLimit, request: Request) -> None:
        wait = limit.wait(request.client.host if request.client else "unknown")
        if wait:
            raise HTTPException(
                429, f"Too many tries. Wait {wait} seconds and try again.", {"Retry-After": str(wait)}
            )

    @app.middleware("http")
    async def same_site_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Other websites may not send changes on a signed-in owner's behalf."""
        origin = request.headers.get("origin")
        if request.method not in {"GET", "HEAD"} and origin and origin != "null":
            if urlsplit(origin).netloc != request.headers.get("host"):
                return Response("Cross-site request refused", 403)
        elif request.method not in {"GET", "HEAD"} and origin == "null":
            return Response("Cross-site request refused", 403)
        return await call_next(request)

    # Visitors

    @app.get("/", response_class=HTMLResponse)
    def chat(request: Request, embed: bool = False) -> HTMLResponse:
        return page(request, "chat.html", embed=embed, empty=not store.documents())

    @app.post("/api/ask")
    def ask(body: Ask, request: Request) -> AnswerOut:
        limited(asking, request)
        question = clean(body.question)
        answer = answerer.answer(question)
        key = ""
        if answer.status != "unclear":
            answered = answer.status == "answered"
            key = store.log(question, answered=answered, keep_days=settings.keep_questions_days)
        return AnswerOut(
            id=key,
            status=answer.status,
            sure=answer.sure,
            text=answer.text,
            written_by=answer.written_by,
            statements=[StatementOut(text=item.text, citation=item.citation) for item in answer.statements],
            citations=[_cited(citation) for citation in answer.citations],
            related=[_related(citation) for citation in answer.related],
        )

    @app.post("/api/feedback", status_code=204)
    def feedback(body: Rating, request: Request) -> None:
        limited(asking, request)
        if not store.rate(body.id, body.helpful):
            raise HTTPException(404, "That answer is no longer on record.")

    @app.get("/documents/{document}", response_class=HTMLResponse)
    def document(
        request: Request,
        document: int,
        first: Annotated[int, Query(alias="from")] = 0,
        last: Annotated[int, Query(alias="to")] = 0,
    ) -> HTMLResponse:
        found = store.open_document(document)
        if found is None:
            return page(request, "missing.html", 404)
        name, title, blocks = found
        held = store.held_sentences(document)
        number = 0
        shown: list[dict[str, Any]] = []
        for block in blocks:
            sentences = []
            for text in block.sentences():
                number += 1
                if number not in held:
                    sentences.append((number, text, first <= number <= last))
            repeats = block.kind == "heading" and not shown and block.text.casefold() == title.casefold()
            if (sentences or block.kind == "heading") and not repeats:
                shown.append({"block": block, "sentences": sentences})
        return page(request, "document.html", title=title, name=name, blocks=shown)

    @app.get("/widget.js", include_in_schema=False)
    def widget() -> FileResponse:
        return FileResponse(HERE / "static" / "widget.js", media_type="text/javascript")

    @app.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "index": str(store.version)}

    # Owner

    def owner(request: Request) -> None:
        if not sessions.valid(request.cookies.get(COOKIE)):
            raise HTTPException(401, "Sign in first.")

    signed_in = [Depends(owner)]

    @app.get("/owner", response_class=HTMLResponse)
    def owner_page(request: Request) -> HTMLResponse:
        return page(
            request,
            "owner.html",
            signed_in=sessions.valid(request.cookies.get(COOKIE)),
            ready=bool(settings.owner_password),
            writer=settings.model if settings.writer else "",
        )

    @app.post("/api/owner/session", status_code=204)
    def log_in(body: Login, request: Request, response: Response) -> None:
        limited(logging_in, request)
        if not settings.owner_password:
            raise HTTPException(503, "Set DOCWISE_OWNER_PASSWORD to use the owner's area.")
        if not sessions.check_password(body.password):
            raise HTTPException(401, "That password is not right.")
        response.set_cookie(
            COOKIE,
            sessions.start(),
            max_age=SESSION_SECONDS,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )

    @app.delete("/api/owner/session", status_code=204)
    def log_out(response: Response) -> None:
        response.delete_cookie(COOKIE, httponly=True, samesite="strict")

    @app.get("/api/owner/documents", dependencies=signed_in)
    def list_documents() -> list[Document]:
        return store.documents()

    @app.put("/api/owner/documents", dependencies=signed_in)
    async def add_document(
        request: Request, name: Annotated[str, Query(min_length=1, max_length=300)]
    ) -> Document:
        data = await request.body()

        def save() -> Document:
            known = {document.name for document in store.documents()}
            parsed = documents.read(name, data)
            if parsed.name not in known and len(known) >= settings.max_documents:
                raise documents.UnreadableDocument(f"The limit is {settings.max_documents} documents.")
            return store.add(parsed, data)

        try:
            return await run_in_threadpool(save)
        except documents.UnreadableDocument as problem:
            raise HTTPException(422, str(problem)) from None

    @app.delete("/api/owner/documents/{document}", status_code=204, dependencies=signed_in)
    def remove_document(document: int) -> None:
        if not store.remove(document):
            raise HTTPException(404, "That document is already gone.")

    @app.get("/api/owner/held", dependencies=signed_in)
    def held_passages() -> list[HeldOut]:
        return [
            HeldOut(
                id=stored.id, title=stored.title, section=stored.passage.section, text=stored.passage.text
            )
            for stored in store.passages(held=True)
        ]

    @app.post("/api/owner/held/{passage}/release", status_code=204, dependencies=signed_in)
    def release_passage(passage: int) -> None:
        if not store.release(passage):
            raise HTTPException(404, "That passage is not being held back.")

    @app.get("/api/owner/questions", dependencies=signed_in)
    def list_questions() -> list[LoggedQuestion]:
        return store.questions()

    @app.delete("/api/owner/questions", status_code=204, dependencies=signed_in)
    def forget_questions() -> None:
        store.forget_questions()

    return app
