// Adds a chat button to any website: <script src="https://your-docwise/widget.js" defer></script>
(() => {
  const home = new URL(document.currentScript.src).origin;
  const host = document.createElement("div");
  // A shadow root keeps the website's styles and these ones apart.
  const root = host.attachShadow({ mode: "closed" });
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(`
    :host { all: initial; }
    button { position: fixed; right: 20px; bottom: 20px; z-index: 2147483000; font: 600 16px/1.2 system-ui, sans-serif;
      color: #fff; background: #17403a; border: 2px solid #ffdf6b; border-radius: 8px; padding: 12px 18px; cursor: pointer; }
    button:focus-visible { outline: 3px solid #ffdf6b; outline-offset: 3px; }
    iframe { position: fixed; right: 20px; bottom: 80px; z-index: 2147483000; width: min(400px, calc(100vw - 40px));
      height: min(620px, calc(100vh - 110px)); border: 1px solid #8a9790; border-radius: 8px; background: #eef1ec;
      box-shadow: 0 12px 40px rgb(0 0 0 / .22); }
    iframe[hidden] { display: none; }
  `);
  root.adoptedStyleSheets = [sheet];

  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Ask a question";
  button.setAttribute("aria-expanded", "false");
  let frame;
  const toggle = () => {
    if (!frame) {
      frame = document.createElement("iframe");
      frame.src = `${home}/?embed=true`;
      frame.title = "Ask a question";
      frame.hidden = true;
      root.append(frame);
    }
    frame.hidden = !frame.hidden;
    button.textContent = frame.hidden ? "Ask a question" : "Close";
    button.setAttribute("aria-expanded", String(!frame.hidden));
  };
  button.addEventListener("click", toggle);
  root.append(button);
  document.body.append(host);
})();
