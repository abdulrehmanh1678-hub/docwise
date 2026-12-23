const byId = (id) => document.getElementById(id);

function make(tag, className, ...children) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...children);
  return element;
}

function button(text, action) {
  const element = make("button", "plain", text);
  element.type = "button";
  element.addEventListener("click", action);
  return element;
}

async function call(method, url, body) {
  const options = { method };
  if (body instanceof Blob) options.body = body;
  else if (body) {
    options.body = JSON.stringify(body);
    options.headers = { "Content-Type": "application/json" };
  }
  const response = await fetch(url, options);
  if (response.status === 401 && !url.endsWith("/session")) location.reload();
  if (response.status === 204) return null;
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "That didn't work. Try again.");
  return result;
}

const login = byId("login");
login?.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await call("POST", "/api/owner/session", { password: byId("password").value });
    location.reload();
  } catch (problem) {
    byId("login-problem").textContent = problem.message;
  }
});

const day = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
let asked = [];

async function showDocuments() {
  const documents = await call("GET", "/api/owner/documents");
  const rows = documents.map((one) => {
    const link = make("a", "", one.title);
    link.href = `/documents/${one.id}`;
    const remove = button("Remove", async () => {
      if (remove.dataset.sure) {
        await call("DELETE", `/api/owner/documents/${one.id}`);
        await refresh();
        return;
      }
      remove.dataset.sure = "yes";
      remove.textContent = "Remove for good?";
      setTimeout(() => {
        delete remove.dataset.sure;
        remove.textContent = "Remove";
      }, 4000);
    });
    remove.setAttribute("aria-label", `Remove ${one.title}`);
    return make(
      "tr", "",
      make("td", "", link, make("small", "", one.pages ? `${one.name}, ${one.pages} pages` : one.name)),
      make("td", "", one.held ? `${one.passages - one.held}, and ${one.held} held back` : String(one.passages)),
      make("td", "", day.format(new Date(one.added * 1000))),
      make("td", "", remove),
    );
  });
  if (!rows.length) {
    const cell = make("td", "", "Nothing yet. Add your price list, policies or common questions to start.");
    cell.colSpan = 4;
    rows.push(make("tr", "", cell));
  }
  byId("documents").replaceChildren(...rows);
}

async function showHeld() {
  const held = await call("GET", "/api/owner/held");
  byId("held-section").hidden = !held.length;
  byId("held").replaceChildren(...held.map((one) => make(
    "li", "",
    make("strong", "", one.section ? `${one.title}: ${one.section}` : one.title),
    make("blockquote", "", one.text),
    button("Allow this passage", async () => {
      await call("POST", `/api/owner/held/${one.id}/release`);
      await refresh();
    }),
  )));
}

function showQuestions() {
  const list = byId("questions");
  if (!list) return;
  const open = byId("only-open").checked;
  const shown = asked.filter((one) => !open || !one.answered || one.helpful === false);
  list.replaceChildren(...shown.map((one) => {
    const state = !one.answered ? "No answer" : one.helpful === false ? "Not helpful" : one.helpful ? "Helpful" : "Answered";
    return make("li", "", make("div", "", one.question), make("span", "", `${state}, ${day.format(new Date(one.asked * 1000))}`));
  }));
  if (!shown.length) list.append(make("li", "", open ? "Nothing needs your attention." : "No questions yet."));
}

async function refresh() {
  await Promise.all([showDocuments(), showHeld()]);
  if (byId("questions")) {
    asked = await call("GET", "/api/owner/questions");
    showQuestions();
  }
}

async function upload(files) {
  for (const file of files) {
    const line = make("li", "", `Reading ${file.name}`);
    byId("uploads").append(line);
    try {
      if (file.size > Number(document.querySelector("main").dataset.max)) throw new Error("This file is too large.");
      const added = await call("PUT", `/api/owner/documents?name=${encodeURIComponent(file.name)}`, file);
      line.textContent = `Added ${added.name}`;
    } catch (problem) {
      line.className = "failed";
      line.textContent = `${file.name}: ${problem.message}`;
    }
  }
  await refresh();
}

if (!login && byId("drop")) {
  const drop = byId("drop");
  const files = byId("files");
  files.addEventListener("change", async () => {
    await upload([...files.files]);
    files.value = "";
  });
  for (const type of ["dragenter", "dragover"]) {
    drop.addEventListener(type, (event) => {
      event.preventDefault();
      drop.classList.add("over");
    });
  }
  for (const type of ["dragleave", "drop"]) drop.addEventListener(type, () => drop.classList.remove("over"));
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    upload([...event.dataTransfer.files]);
  });
  byId("logout").addEventListener("click", async () => {
    await call("DELETE", "/api/owner/session");
    location.reload();
  });
  byId("only-open")?.addEventListener("change", showQuestions);
  byId("forget")?.addEventListener("click", async () => {
    await call("DELETE", "/api/owner/questions");
    await refresh();
  });
  byId("snippet").textContent = `<script src="${location.origin}/widget.js" defer></script>`;
  refresh();
}
