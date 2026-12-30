import { render } from "./markdown.js";

const $ = (id) => document.getElementById(id);
const log = $("log"), messages = $("messages"), input = $("input"), send = $("send"), stop = $("stop");
let running = null; // 답을 받는 중이면 AbortController

function add(parent, className, text = "") {
  const node = document.createElement("div");
  node.className = className;
  node.textContent = text;
  parent.append(node);
  return node;
}

// 맨 아래를 보고 있을 때만 새 내용을 따라 내려간다. 위로 올려 읽는 중이면 그대로 둔다
function follow(change) {
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
  change();
  if (atBottom) log.scrollTop = log.scrollHeight;
}

// ---------- 답 하나를 그리는 곳 ----------
class Answer {
  constructor() {
    this.root = add(messages, "answer");
    this.tools = new Map();
    this.block = null; // 지금 글자가 붙고 있는 덩어리
    this.waiting = add(this.root, "waiting", "생각하는 중");
  }

  text(kind, piece) {
    if (this.block?.kind !== kind) this.block = { kind, text: "", node: add(this.root, kind === "text" ? "text" : "progress") };
    this.block.text += piece;
    this.root.append(this.waiting);
    this.block.frame ??= requestAnimationFrame(() => this.draw(this.block));
  }

  draw(block) {
    block.frame = null;
    follow(() => block.node.replaceChildren(block.kind === "text" ? render(block.text) : block.text.trim()));
  }

  tool({ id, title, status }) {
    this.flush();
    follow(() => {
      this.tools.set(id, add(this.root, `tool ${status}`, title));
      this.root.append(this.waiting);
    });
  }

  flush() {
    if (this.block) {
      cancelAnimationFrame(this.block.frame);
      this.draw(this.block);
    }
    this.block = null;
  }

  finish(note) {
    this.flush();
    this.waiting.remove();
    for (const node of this.tools.values()) if (node.classList.contains("running")) node.className = "tool error";
    if (note) follow(() => add(this.root, "note", note));
  }

  error(text) {
    this.finish();
    follow(() => add(this.root, "error", text).setAttribute("role", "alert"));
  }

  handle(event) {
    if (event.type === "text" || event.type === "progress") this.text(event.type, event.text);
    else if (event.type === "tool") this.tool(event);
    else if (event.type === "tool_done") this.tools.get(event.id).className = `tool ${event.status}`;
    else if (event.type === "error") this.error(event.text);
    else if (event.type === "done") this.finish(costNote(event));
  }
}

const costNote = ({ cost, tokens }) => `약 $${cost.toFixed(3)} · ${tokens.toLocaleString("ko-KR")} 토큰`;

// ---------- 서버와 주고받기 ----------
async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop();
    for (const chunk of chunks) yield JSON.parse(chunk.slice("data: ".length));
  }
}

const post = (url, body, signal) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });

function setRunning(controller) {
  running = controller;
  send.hidden = Boolean(controller);
  stop.hidden = !controller;
  $("new").disabled = Boolean(controller);
}

async function ask(text) {
  $("empty").hidden = true;
  add(messages, "question", text);
  const answer = new Answer();
  log.scrollTop = log.scrollHeight;
  setRunning(new AbortController());
  let ended = false;
  try {
    const response = await post("/api/chat", { message: text }, running.signal);
    if (!response.ok) {
      answer.error((await response.json()).error);
      return;
    }
    for await (const event of readEvents(response)) {
      answer.handle(event);
      ended ||= event.type === "done" || event.type === "error";
    }
    if (!ended) answer.error("답을 받다가 연결이 끊겼어요. 다시 보내 주세요.");
  } catch (e) {
    if (e.name === "AbortError") answer.finish("멈췄어요. 이 질문은 대화에 남지 않아요.");
    else answer.error("웹 서버에 연결하지 못했어요. 터미널에서 web.py가 켜져 있는지 확인해 주세요.");
  } finally {
    setRunning(null);
    input.focus();
  }
}

// ---------- 화면 동작 ----------
function resize() {
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight + input.offsetHeight - input.clientHeight}px`; // 테두리 두께까지
}

$("form").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text || running) return;
  input.value = "";
  resize();
  ask(text);
});

input.addEventListener("input", resize);
input.addEventListener("keydown", (e) => {
  // 한글을 조합하는 중에 누른 Enter는 글자를 확정하는 것이라 보내지 않는다
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
    e.preventDefault();
    $("form").requestSubmit();
  }
});

stop.addEventListener("click", () => running?.abort());

$("examples").addEventListener("click", (e) => {
  if (e.target.matches("button") && !running) ask(e.target.textContent);
});

$("new").addEventListener("click", async () => {
  const response = await post("/api/new", {}).catch(() => null);
  if (!response?.ok) return;
  messages.replaceChildren();
  $("empty").hidden = false;
  input.focus();
});

// 새로고침해도 하던 대화를 다시 보여준다
const { turns } = await (await fetch("/api/history")).json();
$("empty").hidden = turns.length > 0;
for (const turn of turns) {
  add(messages, "question", turn.user);
  const answer = new Answer();
  turn.parts.forEach((part) => answer.handle(part));
  answer.finish(costNote(turn));
}
log.scrollTop = log.scrollHeight;
