const $ = (selector) => document.querySelector(selector);

const log = $("#log"),
  field = $("textarea");
let turns = [],
  pending;

function element(parent, tag, text, style) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (style) node.className = style;
  parent.append(node);
  return node;
}

function startChat() {
  pending?.abort();
  pending = null;
  turns = [];
  field.value = "";
  log.replaceChildren();
  element(log, "strong", "Hi! I'm OptiBot.");
  element(log, "p", "I can help with screen setup, apps and playlists. What would you like to do?");
  const prompts = sample
    ? [sample.question]
    : [
        "How do I pair my first screen?",
        "How do I add a YouTube video?",
        "How do I create a playlist?",
      ];
  for (const question of prompts) {
    element(log, "button", question).dataset.ask = question;
  }
  syncControls();
}
function syncControls() {
  $("#send").disabled = !!pending || !field.value.trim();
  document.querySelectorAll("[data-ask]").forEach((b) => (b.disabled = !!pending));
}
function openPanel() {
  document.body.classList.remove("closed");
  $("#launch").setAttribute("aria-expanded", "true");
  (field.disabled ? $("#reset") : field).focus();
}
function renderAnswer(container, answer) {
  // Use text nodes for generated content. Only Help Center articles become links.
  const sources = new Map();
  let list;
  for (let line of answer.split("\n")) {
    line = line
      .trim()
      .replace(/\[([^\]]+)\]\((https:\/\/support\.optisigns\.com\/[^)\s]+)\)/g, "$1 $2");
    line = line
      .replace(
        /https:\/\/support\.optisigns\.com\/hc\/(?:[\w-]+\/)?articles\/(\d+)(?:-[\w%-]+)?/gi,
        (url, id) => {
          if (sources.size < 3 && !sources.has(id)) sources.set(id, url);
          return "";
        },
      )
      .replace(/Article URL:\s*/gi, "")
      .trim();
    if (!line || /^(?:[-*#\s]|sources?:?|references?:?)*$/i.test(line)) continue;
    const marker = line.match(/^(\d+[.)]|[•*-])\s+/);
    let target;
    if (marker) {
      const tag = /^\d/.test(marker[1]) ? "ol" : "ul";
      if (list?.localName !== tag) list = element(container, tag, "");
      target = element(list, "li", "");
      line = line.slice(marker[0].length);
    } else {
      list = null;
      target = element(container, "p", "");
    }
    for (const part of line.split(/(\*\*[^*]+\*\*)/)) {
      if (part.startsWith("**") && part.endsWith("**")) element(target, "strong", part.slice(2, -2));
      else target.append(part);
    }
  }
  for (const url of sources.values()) {
    const a = element(container, "a", "Article URL: " + url, "source");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  element(container, "time", new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
}

async function ask(question) {
  if (!question || pending) return;
  openPanel();
  if (sample) {
    log.replaceChildren();
    element(log, "p", sample.question, "user");
    renderAnswer(element(log, "div", ""), sample.answer);
    log.scrollTop = log.scrollHeight;
    syncControls();
    return;
  }
  const request = new AbortController();
  pending = request;
  field.value = "";
  log.querySelectorAll("[data-ask]").forEach((node) => node.remove());
  element(log, "p", question, "user");
  const reply = element(log, "div", "Searching the Help Center…");
  syncControls();
  log.scrollTop = log.scrollHeight;
  const timeout = setTimeout(() => request.abort(), 120000);
  try {
    const response = await fetch("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history: turns.slice(-8) }),
      signal: request.signal,
    });
    const data = await response.json();
    if (pending !== request) return;
    if (!response.ok) throw new Error(data.error);
    turns.push(
      { role: "user", content: question },
      { role: "assistant", content: data.answer.slice(0, 4000) },
    );
    reply.replaceChildren();
    renderAnswer(reply, data.answer);
  } catch (error) {
    if (pending !== request) return;
    reply.className = "error";
    reply.textContent = request.signal.aborted ? "Request timed out." : "Could not get an answer.";
    element(reply, "button", "Try again").onclick = () => ask(question);
  } finally {
    clearTimeout(timeout);
    if (pending === request) {
      pending = null;
      syncControls();
      log.scrollTop = Math.min(reply.offsetTop - log.offsetTop, log.scrollHeight);
    }
  }
}
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-ask]");
  if (button) ask(button.dataset.ask);
});
$("#reset").onclick = () => {
  startChat();
  field.focus();
};
$("#expand").onclick = () =>
  $("#expand").setAttribute("aria-pressed", document.body.classList.toggle("wide"));
$("#close").onclick = () => {
  document.body.classList.remove("wide");
  $("#expand").setAttribute("aria-pressed", "false");
  document.body.classList.add("closed");
  $("#launch").setAttribute("aria-expanded", "false");
  $("#launch").focus();
};
$("#launch").onclick = openPanel;
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !document.body.classList.contains("closed")) $("#close").click();
});
field.oninput = syncControls;
field.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    ask(field.value.trim());
  }
};
$("form").onsubmit = (e) => {
  e.preventDefault();
  ask(field.value.trim());
};
if (sample) {
  $("nav small").textContent = "Offline replay · Saved Gemini response";
  $("footer small").textContent = "Saved response · No API calls";
  field.placeholder = "Replay mode · Use New chat to restart";
  field.disabled = true;
  $("#setup").textContent = "Replay YouTube example";
  $("#setup").dataset.ask = sample.question;
  $("section > small").textContent = "Run without --replay to ask your own questions.";
  for (const step of document.querySelectorAll(".step")) {
    step.removeAttribute("data-ask");
    step.disabled = true;
    step.style.opacity = 1;
  }
}
startChat();
if (location.protocol === "file:") {
  log.replaceChildren();
  element(log, "p", "Start the local server, then open OptiBot at the link below.");
  element(log, "a", "Open local OptiBot").href = "http://127.0.0.1:8765/";
  field.disabled = true;
  document.querySelectorAll("[data-ask]").forEach((b) => (b.disabled = true));
}
