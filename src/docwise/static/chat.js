// Everything that comes back from the server is put on the page as text, never as HTML.
const talk = document.getElementById("talk");
const form = document.getElementById("ask");
const field = document.getElementById("question");
const button = form.querySelector("button");
const starters = document.getElementById("starters");
const contact = document.querySelector("main").dataset.contact;

function make(tag, className, ...children) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...children);
  return element;
}

function link(url, text) {
  const element = make("a", "", text);
  // Only pages of this app are ever linked.
  element.href = url.startsWith("/documents/") ? url : "#";
  element.target = "_blank";
  element.rel = "noopener";
  return element;
}

function place(source) {
  const section = source.section ? `${source.section}, in ` : "";
  return `${section}${source.title}${source.page ? `, page ${source.page}` : ""}`;
}

function facts(cells) {
  const list = make("dl", "facts");
  cells.filter(([, value]) => value).forEach(([name, value]) => list.append(make("dt", "", name), make("dd", "", value)));
  return list;
}

function rows(sentences) {
  const names = sentences[0].cells.map(([name]) => name);
  const head = make("tr", "", ...names.map((name) => make("th", "", name)));
  const body = sentences.map(({ cells }) => make("tr", "", ...cells.map(([, value]) => make("td", "", value))));
  return make("div", "scroll", make("table", "quoted", make("thead", "", head), make("tbody", "", ...body)));
}

function quote(citation) {
  const { sentences } = citation;
  const block = make("blockquote", "");
  if (sentences.every((sentence) => sentence.cells.length)) {
    block.append(sentences.length === 1 ? facts(sentences[0].cells) : rows(sentences));
    return block;
  }
  sentences.forEach((sentence, i) => {
    if (i) block.append(" ");
    block.append(sentence.key && sentences.length > 1 ? make("mark", "", sentence.text) : sentence.text);
  });
  return block;
}

function source(citation) {
  return make("p", "from", "From ", link(citation.url, place(citation)));
}

function worded(answer) {
  const text = make("p", "worded");
  answer.statements.forEach((statement, i) => {
    const reference = link(answer.citations[statement.citation - 1].url, `[${statement.citation}]`);
    reference.setAttribute("aria-label", `Source ${statement.citation}`);
    text.append(i ? " " : "", statement.text, reference);
  });
  const sources = make("ol", "sources", ...answer.citations.map((one) => make("li", "", quote(one), source(one))));
  return [text, sources];
}

function unknown(answer) {
  const parts = [make("p", "", "I couldn't find that in our documents, so I won't guess.")];
  if (contact) parts.push(make("p", "", `You can ask us directly: ${contact}`));
  if (answer.related.length) {
    parts.push(
      make("p", "from", "These parts come closest:"),
      make("ul", "related", ...answer.related.map((one) => make("li", "", link(one.url, place(one))))),
    );
  }
  return parts;
}

function rate(answer) {
  const box = make("div", "rate", "Did this help?");
  for (const [label, helpful] of [["Yes", true], ["No", false]]) {
    const choice = make("button", "plain", label);
    choice.type = "button";
    choice.addEventListener("click", async () => {
      box.replaceChildren("Thank you.");
      await send("/api/feedback", { id: answer.id, helpful }).catch(() => {});
    });
    box.append(choice);
  }
  return box;
}

async function send(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : "That question can't be sent. Try other words.");
  }
  return result;
}

const UNSURE = "I'm not sure this answers your question, but it's the closest passage I found.";
const UNCLEAR = "Ask me something about us, such as a price, a rule or a time, and I'll look it up.";

async function ask(question) {
  if (starters) starters.hidden = true;
  button.disabled = true;
  const reply = make("div", "answer", make("p", "waiting", "Looking through the documents"));
  talk.append(make("p", "asked", question), reply);
  reply.scrollIntoView({ block: "nearest" });
  try {
    const answer = await send("/api/ask", { question });
    if (answer.status === "unknown") reply.replaceChildren(...unknown(answer));
    else if (answer.status === "unclear") reply.replaceChildren(make("p", "", UNCLEAR));
    else if (answer.written_by === "model") reply.replaceChildren(...worded(answer));
    else {
      reply.replaceChildren(...answer.citations.flatMap((one) => [quote(one), source(one)]));
      if (!answer.sure) reply.prepend(make("p", "unsure", UNSURE));
    }
    if (answer.status === "answered") reply.append(rate(answer));
  } catch (problem) {
    const offline = problem instanceof TypeError;
    reply.replaceChildren(make("p", "problem", offline ? "There is no connection. Try again in a moment." : problem.message));
    field.value = question;
  }
  button.disabled = false;
  reply.previousElementSibling.scrollIntoView({ block: "start", behavior: "auto" });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = field.value.trim();
  if (question.length < 2 || button.disabled) return;
  field.value = "";
  ask(question);
});

starters?.addEventListener("click", (event) => {
  if (event.target.matches("button")) ask(event.target.textContent);
});
