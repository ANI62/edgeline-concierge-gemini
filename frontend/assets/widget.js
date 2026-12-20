(() => {
  const script = document.currentScript;
  if (!script || !script.src || document.getElementById("edgeline-concierge-widget")) {
    return;
  }

  const scriptUrl = new URL(script.src);
  const appBaseUrl = new URL(script.dataset.baseUrl || "/", scriptUrl);
  const appUrl = new URL("/", appBaseUrl);
  appUrl.searchParams.set("embed", "1");

  const stylesheet = document.createElement("link");
  stylesheet.rel = "stylesheet";
  stylesheet.href = new URL("widget.css", scriptUrl).href;
  document.head.append(stylesheet);

  const root = document.createElement("div");
  root.id = "edgeline-concierge-widget";
  root.className = script.dataset.position === "left"
    ? "edgeline-widget-left"
    : "edgeline-widget-right";

  const launcher = document.createElement("button");
  launcher.type = "button";
  launcher.className = "edgeline-widget-launcher";
  launcher.setAttribute("aria-label", "Open Edgeline Concierge");
  launcher.setAttribute("aria-haspopup", "dialog");
  launcher.setAttribute("aria-expanded", "false");
  launcher.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.5h16A2.5 2.5 0 0 1 22.5 8v8a2.5 2.5 0 0 1-2.5 2.5h-5l-4.5 3v-3H4A2.5 2.5 0 0 1 1.5 16V8A2.5 2.5 0 0 1 4 5.5Z"></path><path d="M7.5 12h.01M12 12h.01M16.5 12h.01"></path></svg>';

  const panel = document.createElement("section");
  panel.className = "edgeline-widget-panel";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "Edgeline Concierge");
  panel.hidden = true;

  const heading = document.createElement("div");
  heading.className = "edgeline-widget-heading";

  const title = document.createElement("strong");
  title.textContent = "Edgeline Concierge";

  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "edgeline-widget-close";
  closeButton.setAttribute("aria-label", "Close Edgeline Concierge");
  closeButton.textContent = "×";

  const frame = document.createElement("iframe");
  frame.className = "edgeline-widget-frame";
  frame.title = "Chat with the Edgeline Concierge";
  frame.loading = "lazy";
  frame.referrerPolicy = "strict-origin-when-cross-origin";
  frame.setAttribute("allow", "clipboard-write");
  frame.setAttribute(
    "sandbox",
    "allow-forms allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox",
  );

  heading.append(title, closeButton);
  panel.append(heading, frame);
  root.append(panel, launcher);
  document.body.append(root);

  let frameLoaded = false;

  function openWidget() {
    panel.hidden = false;
    launcher.setAttribute("aria-expanded", "true");
    launcher.setAttribute("aria-label", "Close Edgeline Concierge");
    if (!frameLoaded) {
      frame.src = appUrl.href;
      frameLoaded = true;
    }
    closeButton.focus();
  }

  function closeWidget() {
    panel.hidden = true;
    launcher.setAttribute("aria-expanded", "false");
    launcher.setAttribute("aria-label", "Open Edgeline Concierge");
    launcher.focus();
  }

  launcher.addEventListener("click", () => {
    if (panel.hidden) {
      openWidget();
    } else {
      closeWidget();
    }
  });
  closeButton.addEventListener("click", closeWidget);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) {
      closeWidget();
    }
  });
})();
