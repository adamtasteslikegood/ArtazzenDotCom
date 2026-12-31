"use strict";

const $ = (selector) => document.querySelector(selector);
const gallery = "https://artazzen.com";
const previewOrigin = "http://127.0.0.1:8743";
const maxMessageLength = 32768; // Match the relay's limit in Unicode code points.
const input = $("#query");
const form = $("#composer");
const send = $("#send");
const statusLine = $("#status");

function card({ title, href, image, alt, opening = false }) {
  const link = $("#card").content.firstElementChild.cloneNode(true);
  link.href = href;
  link.querySelector(".caption span").textContent = title;
  const img = link.querySelector("img");
  img.alt = alt || title;
  const unavailable = () => {
    if (opening) {
      const message = document.createElement("span");
      message.textContent = "Artwork unavailable";
      link.replaceWith(message);
    } else {
      img.replaceWith("Image unavailable");
    }
  };
  img.onerror = unavailable;
  if (image) img.src = image;
  else unavailable();
  return link;
}

const shuffle = $("#shuffle");
async function loadPicks() {
  if (shuffle.getAttribute("aria-disabled") === "true") return;
  const grid = $("#picks .works");
  shuffle.setAttribute("aria-disabled", "true");
  grid.replaceChildren();
  grid.setAttribute("aria-busy", "true");
  try {
    const response = await fetch("/picks", {
      headers: { "X-Find-Preview": "1" },
      credentials: "omit",
      cache: "no-store",
      signal: AbortSignal.timeout(12000),
    });
    if (!response.ok) throw new Error("Gallery unavailable");
    const picks = await response.json();
    if (!picks.length) throw new Error("Empty gallery");
    grid.replaceChildren(...picks.map((work) => card({ ...work, opening: true })));
  } catch {
    const message = document.createElement("p");
    message.textContent = "No picks available. Try Shuffle again or visit the gallery.";
    grid.replaceChildren(message);
  } finally {
    grid.removeAttribute("aria-busy");
    shuffle.removeAttribute("aria-disabled");
  }
}
shuffle.onclick = loadPicks;

let chat = false;
let pending = null;
let searched = false;
let messages = [];
const drafts = { search: "", chat: "" };
const small = matchMedia("(max-width: 600px)");

function changeTheme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  $("#theme use").setAttribute("href", dark ? "#sun" : "#moon");
  $("#theme").ariaLabel = dark ? "Switch to light mode" : "Switch to dark mode";
}
changeTheme(matchMedia("(prefers-color-scheme: dark)").matches);
$("#theme").onclick = () => changeTheme(!document.documentElement.classList.contains("dark"));

function suggestions() {
  const prompts = chat
    ? ["Which works feature tulips?", "Which works feel calm?"]
    : ["Golden blooms", "Deep blues", "Geometric forms"];
  $("#suggestions").replaceChildren(...prompts.map((prompt) => {
    const button = document.createElement("button");
    button.textContent = prompt;
    button.onclick = () => {
      input.value = prompt;
      input.focus();
      form.requestSubmit();
    };
    return button;
  }));
}

function updateInput() {
  $("#clear").hidden = !input.value || !!pending;
  input.placeholder = chat
    ? (messages.length ? "Ask a follow-up…" : "Ask about the artwork…")
    : (small.matches ? "Color, subject, or mood…" : "Describe a subject, color, or mood…");
}
small.addEventListener("change", updateInput);
input.oninput = updateInput;

function render() {
  const talking = chat && messages.length > 0;
  const results = !chat && searched;
  document.body.classList.toggle("chat", chat);
  document.body.classList.toggle("talking", talking);
  document.body.classList.toggle("searched", results);
  $("#search-mode").setAttribute("aria-pressed", String(!chat));
  $("#chat-mode").setAttribute("aria-pressed", String(chat));
  $("#title").hidden = talking;
  $("#title").firstChild.nodeValue = chat ? "Ask Artazzen" : "Find art";
  $("#thread").hidden = !talking;
  $("#results").hidden = !results;
  $("#picks").hidden = location.origin !== previewOrigin || talking || results || !!pending;
  $("#suggestions").hidden = talking || results || !!pending;
  $("#composer label use").setAttribute("href", chat ? "#bubble" : "#magnifier");
  $("#composer label span").textContent = chat ? "Ask Artazzen" : "Search the gallery";
  send.type = pending ? "button" : "submit";
  send.ariaLabel = pending ? "Stop" : (chat ? "Send question" : "Search");
  input.enterKeyHint = chat ? "send" : "search";
  input.readOnly = !!pending;
  form.classList.toggle("busy", !!pending);
  form.setAttribute("aria-busy", String(!!pending));
  updateInput();
}
suggestions();
render();
// Announce search completion in the persistent status region, not the hidden results.
$("#result-title").removeAttribute("aria-live");

function notice(text = "", error = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle("error", error);
}

function cancel() {
  pending?.abort();
  pending = null;
  notice();
}

send.onkeydown = (event) => {
  if (pending && event.repeat && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
  }
};

send.onclick = (event) => {
  if (!pending) return;
  // Restoring the submit type below must not submit the same click.
  event.preventDefault();
  if (event.detail > 1) return;
  cancel();
  render();
  notice(chat ? "Question stopped." : "Search stopped.");
  input.focus();
};

function switchMode(toChat) {
  if (toChat === chat) return;
  cancel();
  drafts[chat ? "chat" : "search"] = input.value;
  chat = toChat;
  input.value = drafts[chat ? "chat" : "search"];
  suggestions();
  render();
  if (chat && messages.length > 2) form.scrollIntoView({ block: "end" });
  else window.scrollTo(0, 0);
}
$("#search-mode").onclick = () => switchMode(false);
$("#chat-mode").onclick = () => switchMode(true);

function clearInput() {
  cancel();
  input.value = "";
  if (!chat) {
    searched = false;
    $("#results .works").replaceChildren();
  }
  render();
  input.focus();
}
$("#clear").onclick = clearInput;
$("#reset").onclick = clearInput;
$("#new-chat").onclick = () => {
  messages = [];
  $("#conversation").replaceChildren();
  clearInput();
};

// Cloudflare indexes whole pages in chunks. Use the page metadata once,
// never raw crawler Markdown, navigation fragments or model-provided HTML.
function galleryURL(value, prefix) {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value, gallery);
    if (url.origin === gallery && !url.username && !url.password &&
        url.pathname.startsWith(prefix) && url.pathname.length > prefix.length) {
      return url.origin + url.pathname;
    }
  } catch {
    // A malformed chunk must not suppress other works.
  }
  return null;
}

function artworks(chunks) {
  const works = new Map();
  for (const chunk of chunks) {
    const item = chunk?.item;
    const href = galleryURL(item?.key, "/artwork/");
    const metadata = item?.metadata;
    if (!href || works.has(href) || typeof metadata?.title !== "string") continue;
    const title = metadata.title.replace(/\s*—\s*Artazzen\s*$/i, "").trim();
    if (!title) continue;
    works.set(href, {
      href, title,
      image: galleryURL(metadata.image, "/images/"),
      alt: typeof metadata.description === "string" ? metadata.description : title,
    });
  }
  return [...works.values()];
}

function showResults(works, searchTerm) {
  searched = true;
  const grid = $("#results .works");
  const heading = works.length === 1 ? "1 artwork" : works.length + " artworks";
  $("#result-title").textContent = (works.length ? heading : "No matches") + " for “" + searchTerm + "”";
  grid.replaceChildren(...works.map(card));
  if (!works.length) {
    const tip = document.createElement("p");
    tip.textContent = "Try a different color, subject, or artwork title.";
    grid.append(tip);
  }
}

function showTurn(question, answer, works) {
  messages.push(question, { role: "assistant", content: answer });
  const turn = $("#exchange").content.firstElementChild.cloneNode(true);
  turn.querySelector(".question").textContent = question.content;
  turn.querySelector(".answer").textContent = answer;
  const related = turn.querySelector(".sources");
  related.hidden = !works.length;
  related.querySelector(".works").append(...works.map(card));
  const more = related.querySelector("button");
  more.hidden = works.length <= 3;
  const label = "Show all " + works.length;
  more.textContent = label;
  more.onclick = () => {
    const expanded = related.classList.toggle("expanded");
    more.setAttribute("aria-expanded", String(expanded));
    more.textContent = expanded ? "Show fewer" : label;
  };
  $("#conversation").append(turn);
  input.value = "";
  return turn;
}

form.onsubmit = async (event) => {
  event.preventDefault();
  if (pending) return;
  if (location.origin !== previewOrigin) {
    const link = document.createElement("a");
    link.href = previewOrigin + "/";
    link.textContent = "Open the local preview to search and chat";
    notice();
    statusLine.replaceChildren(link);
    return;
  }
  const text = input.value.trim();
  if (!text) {
    input.focus();
    return;
  }

  const question = { role: "user", content: text };
  // Keep chat context in this tab only. Ordinary searches are independent.
  const context = chat ? messages.slice(-12).map((message) => (
    message.content.length > maxMessageLength
      ? { ...message, content: Array.from(message.content).slice(0, maxMessageLength).join("") }
      : message
  )) : [];
  const controller = new AbortController();
  pending = controller;
  const timeout = setTimeout(() => controller.abort(), 30000);
  notice(chat ? "Looking through the gallery…" : "Searching the gallery…");
  render();
  let turn;
  try {
    const response = await fetch(chat ? "/chat/completions" : "/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: [...context, question] }),
      credentials: "omit",
      signal: controller.signal,
    });
    if (pending !== controller) return;
    if (response.status === 429) {
      notice("Too many requests. Please try again in a moment.", true);
      return;
    }
    if (!response.ok) throw new Error("Service unavailable");
    const data = await response.json();
    if (pending !== controller) return;

    // Public search is enveloped. Public chat uses the OpenAI response shape.
    const result = data.result ?? data;
    if (data.success === false || (!chat && !Array.isArray(result.chunks))) {
      throw new Error("Invalid response");
    }
    const works = artworks(Array.isArray(result.chunks) ? result.chunks : []);
    if (chat) {
      const answer = result.choices?.[0]?.message?.content;
      if (typeof answer !== "string" || !answer.trim()) throw new Error("No answer");
      const firstTurn = messages.length === 0;
      turn = showTurn(question, answer.trim(), works);
      // The log was hidden when the first turn was appended.
      notice(firstTurn ? "Answer ready. See the conversation above." : "");
    } else {
      showResults(works, text);
      notice(works.length ? `${works.length} artwork${works.length === 1 ? "" : "s"} found.` : "No matches.");
    }
  } catch {
    if (pending === controller) {
      notice(controller.signal.aborted
        ? "That took too long. Please try again."
        : "Couldn’t reach the gallery. Please try again.", true);
    }
  } finally {
    clearTimeout(timeout);
    if (pending === controller) {
      pending = null;
      render();
      if (turn?.previousElementSibling) turn.scrollIntoView({ block: "start" });
      else if (turn || !chat) window.scrollTo(0, 0);
    }
  }
};

// A missing or failed script must not leave a form that falls back to GET.
for (const control of document.querySelectorAll("[data-preview-control]")) {
  control.disabled = false;
}
const fallback = $("#preview-fallback");
if (fallback) fallback.hidden = true;
if (location.origin === previewOrigin) loadPicks();
