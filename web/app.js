import { drawCard, drawCompare } from "./cards.js";
import { render } from "./markdown.js";

const $ = (id) => document.getElementById(id);
const log = $("log"), messages = $("messages"), input = $("input"), send = $("send"), stop = $("stop");
const CHOICES = /\n*^[ *]*선택지(\(여러 개\))?[ *]*:[ *]*(.*)$\n*(?![\s\S])/m; // 답의 맨 마지막 줄
const ALONE = ["없음", "건너뛰기", "어디든 좋아요", "아직 못 정했어요"]; // 여러 개를 고르는 질문에서도 누르면 바로 답이 되는 말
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
    this.choices = null; // 마지막 줄에 적힌 선택지
    this.cards = new Map(); // 회사 카드. 그리는 중이면 card가 없다
    this.compare = null;
    this.scrolled = null; // 카드를 보여주려고 옮긴 위치
    this.waiting = add(this.root, "waiting", "생각하는 중");
  }

  text(piece) {
    this.block ??= { text: "", node: add(this.root, "text") };
    this.block.text += piece;
    this.root.append(this.waiting);
    this.block.frame ??= requestAnimationFrame(() => this.draw(this.block));
  }

  draw(block) {
    block.frame = null;
    this.choices = block.text.match(CHOICES);
    follow(() => block.node.replaceChildren(render(block.text.replace(CHOICES, ""))));
  }

  tool({ id, title, status }) {
    this.flush();
    this.choices = null;
    follow(() => {
      this.tools.set(id, add(this.root, `tool ${status}`, title));
      this.root.append(this.waiting);
    });
  }

  card({ id, status, card }) {
    this.flush();
    this.choices = null;
    const entry = this.cards.get(id) ?? { node: null };
    this.cards.set(id, entry);
    if (status === "running") {
      follow(() => {
        entry.node = add(this.root, "card loading", "회사 카드를 그리는 중");
        this.root.append(this.waiting);
      });
      return;
    }
    if (status === "error") {
      entry.node?.remove();
      this.cards.delete(id);
      return;
    }
    const node = drawCard(card, ask);
    if (entry.node) entry.node.replaceWith(node);
    else this.waiting.before(node);
    Object.assign(entry, { node, card });
    this.arrange();
  }

  // 카드가 두 장부터는 맨 앞에 비교 그래프를 붙이고, 읽기 시작할 곳이 보이게 한다. 사용자가 화면을 움직였으면 그대로 둔다
  arrange() {
    const drawn = [...this.cards.values()].filter((entry) => entry.card);
    const untouched = this.scrolled === null || Math.abs(log.scrollTop - this.scrolled) < 4;
    this.compare?.remove();
    this.compare = drawn.length > 1 ? drawCompare(drawn) : null;
    if (this.compare) drawn[0].node.before(this.compare);
    if (untouched) {
      (this.compare ?? drawn[0].node).scrollIntoView({ block: "start" });
      this.scrolled = log.scrollTop;
    }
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
    for (const { node, card } of this.cards.values()) if (!card) node.remove();
    clearChoices();
    follow(() => {
      if (this.choices) showChoices(this.root, this.choices[2].split("|"), Boolean(this.choices[1]));
      if (note) add(this.root, "note", note);
    });
  }

  error(text) {
    this.flush();
    this.choices = null;
    this.finish();
    follow(() => add(this.root, "error", text).setAttribute("role", "alert"));
  }

  handle(event) {
    if (event.type === "text") this.text(event.text);
    else if (event.type === "tool") this.tool(event);
    else if (event.type === "card") this.card(event);
    else if (event.type === "tool_done") this.tools.get(event.id).className = `tool ${event.status}`;
    else if (event.type === "error") this.error(event.text);
    else if (event.type === "done") this.finish(usageNote(event));
  }
}

// ---------- 고를 수 있는 답 ----------
const clearChoices = () => document.querySelectorAll(".choices").forEach((node) => node.remove());

function showChoices(parent, words, multiple) {
  const box = add(parent, "choices");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", multiple ? "여러 개 고를 수 있는 답" : "고를 수 있는 답");
  for (const word of words.map((w) => w.replaceAll("*", "").trim()).filter(Boolean)) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = word;
    if (multiple && !ALONE.includes(word)) {
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => toggle(button, word));
    } else button.addEventListener("click", () => ask(word));
    box.append(button);
  }
  if (multiple) add(box, "hint", "여러 개 고른 뒤 보내기를 누르세요. 직접 적어도 돼요.");
}

// 고른 답은 입력창에 쉼표로 모은다. 직접 적은 말은 그대로 둔다
function toggle(button, word) {
  const words = input.value.split(",").map((w) => w.trim()).filter(Boolean);
  const on = !words.includes(word);
  input.value = (on ? [...words, word] : words.filter((w) => w !== word)).join(", ");
  button.setAttribute("aria-pressed", String(on));
  resize();
}

// ---------- 스펙을 얼마나 채웠는지 ----------
function showProgress(progress) {
  if (!progress) return;
  const { answered, total } = progress, box = $("progress"), done = answered === total;
  box.hidden = false;
  box.firstElementChild.textContent = done ? "스펙 완성" : `스펙 ${answered}/${total}`;
  Object.assign(box.lastElementChild, { max: total, value: answered });
  $("start").hidden = done;
  $("examples").hidden = !done;
  $("start").querySelector("button").textContent = answered ? "이어서 채우기" : "시작하기";
}

// 공고를 언제 모았는지. 서버가 준 때는 이 컴퓨터의 시각이다
function showCollected(at) {
  const label = $("collected").querySelector("span");
  if (!at) {
    label.textContent = "아직 모은 공고가 없어요";
    return;
  }
  const time = new Date(at), midnight = new Date().setHours(0, 0, 0, 0);
  const day = time >= midnight ? "오늘" : time >= midnight - 86400000 ? "어제" : `${time.getMonth() + 1}월 ${time.getDate()}일`;
  label.textContent = `공고 ${day} ${time.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })} 기준`;
}

function showStatus({ progress, collected_at }) {
  showProgress(progress);
  showCollected(collected_at);
}

const usageNote = ({ tokens }) => `${tokens.toLocaleString("ko-KR")} 토큰 사용`;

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
  if (running) return;
  $("empty").hidden = true;
  clearChoices();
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
      if (event.type === "done") showStatus(event);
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
  if (e.target.matches("button")) ask(e.target.textContent);
});
$("start").querySelector("button").addEventListener("click", () => ask("내 스펙을 채울게. 하나씩 물어봐줘."));

$("collected").querySelector("button").addEventListener("click", async ({ target: button }) => {
  const label = $("collected").querySelector("span");
  button.disabled = true;
  label.textContent = "공고를 모으는 중…";
  const result = await post("/api/collect", {}).then((r) => r.json()).catch(() => ({ error: "웹 서버에 연결하지 못했어요." }));
  button.disabled = false;
  if (result.error) {
    label.textContent = result.error;
    return;
  }
  showStatus(result);
  label.textContent += ` · 새 공고 ${result.added}개`;
});

$("new").addEventListener("click", async () => {
  const response = await post("/api/new", {}).catch(() => null);
  if (!response?.ok) return;
  messages.replaceChildren();
  $("empty").hidden = false;
  input.focus();
});

// 새로고침해도 하던 대화를 다시 보여준다
const { turns, ...status } = await (await fetch("/api/history")).json();
showStatus(status);
if (!status.progress) $("examples").hidden = false;
$("empty").hidden = turns.length > 0;
for (const turn of turns) {
  add(messages, "question", turn.user);
  const answer = new Answer();
  turn.parts.forEach((part) => answer.handle(part));
  answer.finish(usageNote(turn));
}
log.scrollTop = log.scrollHeight;
