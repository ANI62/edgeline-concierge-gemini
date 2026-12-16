if (new URLSearchParams(window.location.search).get("embed") === "1") {
  document.documentElement.classList.add("embed-mode");
}

const chatForm = document.querySelector("#chat-form");
const messageInput = document.querySelector("#message-input");
const sendButton = document.querySelector("#send-button");
const messages = document.querySelector("#chat-messages");
const suggestions = document.querySelector("#suggestions");
const newChatButton = document.querySelector("#new-chat-button");
const statusDot = document.querySelector("#status-dot");
const statusLabel = document.querySelector("#status-label");

let sessionId = createSessionId();
let requestPending = false;

function createSessionId() {
  const identifier = globalThis.crypto?.randomUUID?.()
    ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `web-${identifier}`;
}

function appendFormattedText(target, text) {
  const formattedPattern = /\*\*(.+?)\*\*|\[([^\]]+)\]\((https:\/\/(?:www\.)?edgelineexpo\.com(?:\/[^\s)]*)?)\)/g;
  let lastIndex = 0;
  let match;

  while ((match = formattedPattern.exec(text)) !== null) {
    target.append(document.createTextNode(text.slice(lastIndex, match.index)));
    if (match[1]) {
      const strong = document.createElement("strong");
      strong.textContent = match[1];
      target.append(strong);
    } else {
      const link = document.createElement("a");
      link.href = match[3];
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = match[2];
      target.append(link);
    }
    lastIndex = formattedPattern.lastIndex;
  }

  target.append(document.createTextNode(text.slice(lastIndex)));
}

function appendMessage(role, text, { isError = false } = {}) {
  const isAssistant = role === "assistant";
  const row = document.createElement("div");
  row.className = `message-row ${isAssistant ? "assistant-row" : "user-row"}`;

  if (isAssistant) {
    const avatar = document.createElement("span");
    avatar.className = "message-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = "E";
    row.append(avatar);
  }

  const content = document.createElement("div");
  content.className = "message-content";

  if (isAssistant) {
    const sender = document.createElement("span");
    sender.className = "message-sender";
    sender.textContent = "EDGELINE CONCIERGE";
    content.append(sender);
  }

  const bubble = document.createElement("div");
  bubble.className = `message-bubble ${isAssistant ? "assistant-bubble" : "user-bubble"}`;
  if (isError) {
    bubble.classList.add("error-bubble");
  }
  if (isAssistant && !isError) {
    appendFormattedText(bubble, text);
  } else {
    bubble.textContent = text;
  }
  content.append(bubble);

  const timestamp = document.createElement("time");
  timestamp.className = "message-time";
  timestamp.dateTime = new Date().toISOString();
  timestamp.textContent = new Intl.DateTimeFormat([], {
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date());
  content.append(timestamp);

  row.append(content);
  messages.append(row);
  messages.scrollTop = messages.scrollHeight;
}

function showTypingIndicator() {
  const row = document.createElement("div");
  row.className = "message-row assistant-row";
  row.setAttribute("aria-label", "Concierge is typing");

  const avatar = document.createElement("span");
  avatar.className = "message-avatar";
  avatar.setAttribute("aria-hidden", "true");
  avatar.textContent = "E";

  const content = document.createElement("div");
  content.className = "message-content";
  const bubble = document.createElement("div");
  bubble.className = "message-bubble assistant-bubble typing-bubble";
  bubble.setAttribute("aria-hidden", "true");
  bubble.append(document.createElement("span"), document.createElement("span"), document.createElement("span"));
  content.append(bubble);
  row.append(avatar, content);
  messages.append(row);
  messages.scrollTop = messages.scrollHeight;
  return row;
}

async function checkApiHealth() {
  try {
    const response = await fetch("/health", { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`Health check returned ${response.status}`);
    }

    const health = await response.json();
    const online = health.status === "healthy";
    statusDot.classList.toggle("is-online", online);
    statusDot.classList.toggle("is-offline", !online);
    statusLabel.textContent = online ? "Concierge online" : "Service unavailable";
  } catch (error) {
    statusDot.classList.remove("is-online");
    statusDot.classList.add("is-offline");
    statusLabel.textContent = "Service unavailable";
    console.error("Could not check the concierge API health.", error);
  }
}

async function sendMessage(message) {
  const text = message.trim();
  if (!text || requestPending) {
    return;
  }

  requestPending = true;
  sendButton.disabled = true;
  suggestions.hidden = true;
  appendMessage("user", text);
  messageInput.value = "";
  messageInput.style.height = "auto";
  messageInput.focus();
  const typingRow = showTypingIndicator();

  try {
    const response = await fetch("/chat/web", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message: text }),
    });

    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.detail || `The concierge returned ${response.status}.`);
    }
    if (typeof result.reply !== "string" || !result.reply.trim()) {
      throw new Error("The concierge returned an empty reply.");
    }

    appendMessage("assistant", result.reply);
  } catch (error) {
    console.error("The chat request failed.", error);
    appendMessage(
      "assistant",
      "I couldn't complete that request. Please try again in a moment or contact the event helpdesk if the issue continues.",
      { isError: true },
    );
  } finally {
    typingRow.remove();
    requestPending = false;
    sendButton.disabled = false;
    messageInput.focus();
  }
}

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  void sendMessage(messageInput.value);
});

messageInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

messageInput.addEventListener("input", () => {
  messageInput.style.height = "auto";
  messageInput.style.height = `${Math.min(messageInput.scrollHeight, 130)}px`;
});

suggestions.addEventListener("click", (event) => {
  const button = event.target.closest("[data-prompt]");
  if (button && !requestPending) {
    void sendMessage(button.dataset.prompt);
  }
});

newChatButton.addEventListener("click", () => {
  if (requestPending) {
    return;
  }
  sessionId = createSessionId();
  messages.replaceChildren();
  appendMessage(
    "assistant",
    "Welcome to Edgeline Expo 2027. Ask me about the published technology zones, visitor information, exhibitor options, and official event updates.",
  );
  suggestions.hidden = false;
  messageInput.focus();
});

void checkApiHealth();
window.setInterval(checkApiHealth, 30000);
