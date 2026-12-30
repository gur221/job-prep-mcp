// 회사 카드와, 카드가 두 장 이상일 때 회사들을 견주는 그래프를 그린다.
// job은 공고에서 그대로 온 사실이고, 나머지는 Claude가 공고를 읽고 적은 것이다. 글자는 모두 글자로만 넣는다.

import { el, link } from "./markdown.js";

const STATUS = { 충족: ["met", "✓"], 일부: ["part", "△"], 모름: ["unknown", "?"], 부족: ["lack", "✕"] };
const WORDS = { 충족: "충족", 일부: "일부 충족", 모름: "확인 필요", 부족: "부족" }; // 화면에 보여줄 말
const ORDER = Object.keys(STATUS);
const GROUPS = { "지금 지원해볼 만함": "met", "조금만 올리면 가능": "part", 하향지원: "safe", "확인이 더 필요함": "unknown", "아직 준비가 더 필요함": "lack" };

// 값이 없는 항목(null, 0, "")은 그리지 않는다
function box(className, ...children) {
  const node = el("div", ...children.filter(Boolean));
  node.className = className;
  return node;
}

const met = (items) => items.filter((item) => item.status === "충족").length;
const count = (items) => (items.length ? `${met(items)}/${items.length}` : "–");

// ---------- 마감일 ----------
function due(job) {
  if (!job.deadline) return { label: "마감일 없음", date: "공고에 날짜가 없어요", days: null, level: "" };
  const day = new Date(`${job.deadline}T00:00`);
  const days = Math.round((day - new Date().setHours(0, 0, 0, 0)) / 86400000);
  return {
    label: days < 0 ? "마감 지남" : days === 0 ? "오늘 마감" : `D-${days}`,
    date: day.toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short" }),
    days, level: days <= 3 ? "lack" : days <= 7 ? "part" : "",
  };
}

// "충족 2 · 확인 필요 1"처럼 나온 상태만 센다
const summary = (items) => ORDER.map((s) => [WORDS[s], items.filter((i) => i.status === s).length]).filter(([, n]) => n).map(([word, n]) => `${word} ${n}`).join(" · ");

// ---------- 요건 막대: 요건 하나가 한 칸 ----------
function bar(name, items) {
  const sorted = [...items].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  const node = box("bar", ...sorted.map((item) => {
    const cell = box(`cell ${STATUS[item.status][0]}`);
    cell.title = `${WORDS[item.status]}: ${item.need}`;
    return cell;
  }));
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", items.length ? `${name} ${items.length}개: ${summary(items)}` : `${name} 정보 없음`);
  return node;
}

function requirement({ need, status, mine }) {
  const [name, mark] = STATUS[status];
  const icon = box(`mark ${name}`, mark);
  icon.setAttribute("aria-hidden", "true"); // 바로 옆에 같은 뜻의 글자가 있다
  return el("li", icon, box("", need, box("mine", el("b", WORDS[status]), mine && ` · ${mine}`)));
}

function requirements(name, items, empty) {
  const head = box("match-head", el("h5", name), el("b", summary(items)));
  if (!items.length) return box("match", head, box("mine", empty));
  return box("match", head, bar(name, items), el("ul", ...items.map(requirement)));
}

// ---------- 카드 ----------
const list = (text) => text.split(",").map((t) => t.trim()).join(", ");

function facts(job) {
  const regions = (job.region ?? "").split(",").filter(Boolean);
  const career = job.career === "확인 필요" ? "신입 여부 확인 필요" : job.career;
  const rows = {
    지역: regions.length > 5 ? `전국 ${regions.length}개 지역` : regions.join(", "),
    "고용 형태": job.hire_type && list(job.hire_type),
    경력: career && career + (job.min_years ? ` (${job.min_years}년 이상 언급)` : ""),
    학력: job.degree && list(job.degree),
    "뽑는 인원": job.headcount && `${job.headcount}명`,
    "회사 규모": job.source === "민간" && job.size,
  };
  return el("dl", ...Object.entries(rows).filter(([, v]) => v).map(([k, v]) => box("", el("dt", k), el("dd", v))));
}

const section = (title, ...children) => box("part-of-card", el("h5", title), ...children);

export function drawCard({ job, group, verdict, about, work, required, preferred, bonuses, process, todo, deadline_note }, ask) {
  const { label, date, level } = due(job);
  const name = job.company.replace(/재단법인|주식회사|\(주\)|㈜/g, "").trim();
  const plan = el("button", "준비 계획 짜줘");
  plan.type = "button";
  plan.addEventListener("click", () => ask(`${job.company} '${job.title}' 공고를 준비할 계획을 마감 전까지 날짜별로 짜줘`));
  const open = link(job.url, "공고 원문 보기 ↗");
  open.className = "button";

  const card = box("",
    box("card-head",
      box(`logo ${job.source === "공공" ? "public" : ""}`, name[0]),
      box("card-title", box("company", el("b", job.company), box("tag", job.source), job.industry && job.industry !== job.source && box("tag", job.industry)), el("h4", job.title)),
      box(`due ${level}`, el("b", label), box("", date))),
    box(`verdict ${GROUPS[group]}`, el("b", group), box("", verdict)),
    deadline_note && box("mine", `마감 참고: ${deadline_note}`),
    facts(job),
    box("matches",
      requirements("필수 요건", required, "공고에서 확인할 수 없어요. 원문이나 첨부파일을 봐 주세요."),
      requirements("우대 사항", preferred, "따로 적힌 우대 스펙이 없어요.")),
    bonuses.length && section("대상이면 받는 가점", box("bonuses", ...bonuses.map(bonus))),
    section("어떤 곳인가요", box("", about)),
    work.length && section("맡을 일", el("ul", ...work.map((w) => el("li", w)))),
    process.length && section("전형 순서", steps(process)),
    todo.length && section("지원 전에 할 일", el("ol", ...todo.map((t) => el("li", t)))),
    box("actions", open, plan));
  card.className = "card";
  card.setAttribute("role", "article");
  card.setAttribute("aria-label", `${job.company} ${job.title}`);
  return card;
}

const bonus = ({ name, applies }) => box(`tag ${applies ? "applies" : ""}`, applies && el("b", "✓ 해당 "), name);

function steps(names) {
  const node = el("ol", ...names.map((n) => el("li", n)));
  node.className = "steps";
  return node;
}

// ---------- 한눈에 비교 ----------
export function drawCompare(entries) {
  const longest = Math.max(...entries.map(({ card }) => due(card.job).days ?? 0), 1);
  const rows = entries.map(({ card, node }) => {
    const { label, date, days, level } = due(card.job);
    const go = el("button", el("b", card.job.company), box("", card.job.title));
    go.type = "button";
    go.title = "이 회사 카드로 이동";
    go.addEventListener("click", () => node.scrollIntoView({ behavior: "smooth", block: "start" }));
    const time = box("time", box(`fill ${level}`));
    time.firstChild.style.width = `${days === null ? 0 : Math.max((days / longest) * 100, 3)}%`;
    time.title = `${date} 마감까지 ${label}`;
    return el("tr",
      el("th", go),
      el("td", box("value", count(card.required)), bar("필수 요건", card.required)),
      el("td", box("value", count(card.preferred)), bar("우대 사항", card.preferred)),
      el("td", box("value", label), days !== null && days >= 0 ? time : ""));
  });
  const legend = box("legend", ...ORDER.map((s) => box("", box(`mark ${STATUS[s][0]}`, STATUS[s][1]), WORDS[s])));
  const table = el("table", el("thead", el("tr", ...["회사", "필수 충족", "우대 충족", "남은 날"].map((t) => el("th", t)))), el("tbody", ...rows));
  return box("compare", box("compare-head", el("h4", "한눈에 비교"), legend), table);
}
