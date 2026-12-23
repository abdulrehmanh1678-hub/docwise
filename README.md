# docwise

[![CI](https://github.com/abdulrehmanh1678-hub/docwise/actions/workflows/ci.yml/badge.svg)](https://github.com/abdulrehmanh1678-hub/docwise/actions/workflows/ci.yml)

**A chatbot that answers from a business's own documents, quotes the passage it used, and says so when it doesn't know.**

Upload price lists, policies and guides. Visitors ask in their own words and get the exact passage, with a link that opens the document at the highlighted words. It runs on one small server with no API key, and nothing visitors type leaves it.

![Two questions answered with highlighted quotes and links to their sources](docs/chat.png)

| The source, highlighted | When the documents don't cover it |
|---|---|
| ![A document page with the quoted sentences highlighted](docs/source.png) | ![The chat says it couldn't find the answer and gives the studio's contact details](docs/unknown.png) |

## What it does

- **Reads Markdown, text and PDF.** Tables stay tables: "How much is the wheel taster?" gets that row, and "What are your opening hours?" gets the whole table.
- **Answers with quotes.** An answer can't say something the documents don't, because it is made of their sentences.
- **Knows three states:** an answer, "not sure, but this is the closest passage", and "I couldn't find that" with your contact details.
- **Copes with real typing.** Misspellings, other wordings and, with the embedding model, questions that share no word with the document.
- **Shows the owner what's missing.** Unanswered questions are listed, without anything about who asked.
- **Sits on any website** with one `<script>` line.

| Owner's area | On a website | Phone, dark mode |
|---|---|---|
| ![Uploads, a passage held back for checking, and the document list](docs/owner.png) | ![The chat opened from a button on a shop's page](docs/widget.png) | ![Opening hours as a table on a phone](docs/phone-dark.png) |

## Try it

With Docker, including the embedding model:

```bash
echo "DOCWISE_OWNER_PASSWORD=choose-a-long-one" > .env
docker compose up --build
```

Or with Python 3.12 or newer:

```bash
pip install -e ".[semantic]"
DOCWISE_SEMANTIC=on docwise serve --load sample/documents
```

Open <http://localhost:8000>. The owner's area is at `/owner`; without a password in the settings, the command prints one. The sample documents belong to an invented pottery studio.

## How well does it answer?

Measured on 72 questions about the sample documents: 48 that the documents answer (asked directly, in other words, or with typing mistakes) and 24 that they don't.

| | Keywords and meaning | Keywords only |
|---|---|---|
| Answer has the right fact, from the right document | **43 of 48 (90%)** | 32 of 48 (67%) |
| Wrong or incomplete answer | 5 of 48 | 6 of 48 |
| Said "I don't know" by mistake | 0 of 48 | 10 of 48 |
| Not in the documents: said "I don't know" | 15 of 24 | 20 of 24 |
| Not in the documents: showed a passage marked "not sure" | 7 of 24 | 0 of 24 |
| Not in the documents: answered anyway | 2 of 24 | 4 of 24 |

The embedding model earns its place on reworded questions: 16 of 18 right, against 8 of 18 without it. For keywords alone, the additions to plain BM25 matter just as much: 32 right answers, against 18 without them.

How far to trust these numbers:

- Weights and thresholds were chosen on a separate set of 48 questions, never on these 72.
- The "not sure" state was added after the first run on the 72, because too many unanswerable questions got a passage. Its threshold still came from the other 48.
- One author wrote the documents, the questions and the code. Expect lower numbers on your own files, and measure them: the format is in [`eval/questions.jsonl`](eval/questions.jsonl).

```bash
python eval/run.py --semantic              # the table above, from recorded vectors, no download
python eval/run.py --semantic --failures   # every question that went wrong
python eval/run.py --ablations             # what each part of the search adds
```

CI repeats the measurement on every push and fails if quality slips.

## How it works

1. **Read.** Each file becomes headings, paragraphs, list items and table rows. PDFs are read in a separate process with time and memory limits, and repeated headers and footers are dropped.
2. **Cut.** Passages of up to 90 words follow the document's own structure. Every sentence gets a number, which is what a link points to.
3. **Search.** BM25 over stemmed words, with spelling correction, a word list you can edit ([`synonyms.txt`](src/docwise/synonyms.txt)) and headings as context. With `DOCWISE_SEMANTIC=on`, a small embedding model ([bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), about 70 MB) also compares meanings, on the same machine.
4. **Decide.** Confidence is the share of the question that the quote and its heading account for, blended with closeness in meaning. The form of the question counts too: "how much" wants an amount.
5. **Quote.** The best sentence comes with the rest of its paragraph, so that "but not inside 48 hours" doesn't get lost.

Documents, vectors and questions live in one SQLite file. The index is in memory and is rebuilt when a document changes.

### Optional: answers worded by a language model

Set `DOCWISE_WRITER=anthropic`, `DOCWISE_MODEL` and `ANTHROPIC_API_KEY`, and install the `writer` extra. A Claude model then words the answer from the passages that the search found. Each sentence must come with the words it relies on. The app drops a sentence if those words aren't in the passage, or if it has a number, web address or email address that they don't. If nothing is left, or the provider fails, visitors get the quotes.

This path is tested against a pretend server through the real client library. It has not been measured with a live model, so the table above says nothing about it. It sends the question and the passages to the provider, and a daily cap limits the bill.

## Safety

Uploaded text and visitors' questions are both treated as untrusted.

- **Prompt injection.** Nothing in a document can trigger an action: there are no tools, and a model's answer has to match the quotes. HTML comments and zero-width characters, which readers can't see, are removed; white text in a PDF is not noticed. Passages that talk to a chatbot ("ignore previous instructions") are held back until the owner allows them. That last check is a pattern list and can be fooled, so it is an alarm and not the defence.
- **Uploads.** Only the owner can upload. Size is checked while the file arrives, the type has to match the content, and names can't act as paths.
- **Pages.** Text is never inserted as HTML, and the content security policy allows only the app's own scripts. Only websites you list can embed the chat, and the owner's area can't be embedded at all.
- **Accounts.** One owner password, signed 12-hour sessions, limits on password tries and on questions.

**Visitors can open every document you add**, because that is how they check an answer. Don't upload anything private.

## Settings

| Variable | Default | |
|---|---|---|
| `DOCWISE_OWNER_PASSWORD` | printed at start | At least 12 characters |
| `DOCWISE_BUSINESS` | `Docwise` | Name shown to visitors |
| `DOCWISE_CONTACT` | | Shown when there is no answer |
| `DOCWISE_STARTERS` | | Suggested questions, separated by <code>&#124;</code> |
| `DOCWISE_SEMANTIC` | off, on in Docker | Search by meaning |
| `DOCWISE_EMBED_ORIGINS` | | Websites that may embed the chat, such as `https://www.example.com` |
| `DOCWISE_KEEP_QUESTIONS_DAYS` | `30` | `0` keeps none |
| `DOCWISE_QUESTIONS_PER_MINUTE` | `20` | For each visitor |
| `DOCWISE_MAX_MB`, `DOCWISE_MAX_DOCUMENTS` | `10`, `200` | Upload limits |
| `DOCWISE_WRITER`, `DOCWISE_MODEL` | | See above |
| `DOCWISE_MODEL_CALLS_PER_DAY` | `300` | Cap on paid calls |
| `DOCWISE_DATA` | `data` | Folder for the database |

Put it behind a proxy that adds HTTPS and passes on the `Host` header. Set `FORWARDED_ALLOW_IPS` to the proxy's address, so that limits count visitors and not the proxy.

To add the chat to a website, list the site in `DOCWISE_EMBED_ORIGINS` and paste:

```html
<script src="https://chat.example.com/widget.js" defer></script>
```

## API

```bash
curl localhost:8000/api/ask -H "Content-Type: application/json" -d '{"question": "Do you deliver abroad?"}'
```

The reply has `status` (`answered`, `unknown` or `unclear`), `sure`, `text`, and `citations` with the document, section, page, sentences and link. The full schema is at `/openapi.json`.

## Limits

- English only. The word lists and the embedding model are English.
- Each question stands alone, so "and for children?" doesn't know what came before.
- Quotes come from one or two passages. A question that needs facts from several documents gets only part of its answer.
- Scanned PDFs need text recognition first, and tables in PDFs are read as plain lines.
- Rate limits are counted per process.

## Development

```bash
pip install -e ".[dev,writer]"
pytest                      # unit and API tests
ruff check . && mypy
pip install -e ".[browser]" && pytest e2e   # needs Chrome
```

CI also builds the Docker image and asks it a question with the network switched off.

[MIT licence](LICENSE)
