// Claude의 답(마크다운)을 화면 요소로 바꾼다.
// 공고 글 같은 외부 내용이 섞일 수 있어서 innerHTML을 쓰지 않고, 글자는 모두 글자로만 넣는다.

const INLINE = /`(?<code>[^`]+)`|(?<br><[bB][rR]\s*\/?>)|\*\*(?<bold>.+?)\*\*|\*(?<italic>[^*\s][^*]*?)\*|\[(?<label>[^\]]+)\]\((?<url>https?:\/\/(?:[^\s()]|\([^\s()]*\))+)\)|(?<bare>https?:\/\/[^\s<>()|]+[^\s<>()|.,!?:;'"])/g;
const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const SPECIAL = /^(#{1,6}\s|```|>\s?|\s*([-*+]|\d+[.)])\s|(-{3,}|\*{3,})\s*$)/;

export function el(tag, ...children) {
  const node = document.createElement(tag);
  node.append(...children);
  return node;
}

export function link(url, ...children) {
  const node = el("a", ...children);
  node.href = url;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}

function inline(text) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    out.push(text.slice(last, m.index));
    const { code, br, bold, italic, label, url, bare } = m.groups;
    if (code) out.push(el("code", code));
    else if (br) out.push(el("br")); // 표 칸 안에서 줄을 바꿀 때 Claude가 쓰는 태그. 다른 태그는 글자로 둔다
    else if (bold) out.push(el("strong", ...inline(bold)));
    else if (italic) out.push(el("em", ...inline(italic)));
    else if (label) out.push(link(url, ...inline(label)));
    else out.push(link(bare, bare));
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return out;
}

const cells = (line) => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim().replaceAll("\\|", "|"));
const isTable = (lines, i) => lines[i].includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] ?? "") && lines[i + 1].includes("-");

function table(lines, start) {
  let i = start + 2;
  const head = el("tr", ...cells(lines[start]).map((c) => el("th", ...inline(c))));
  const body = el("tbody");
  for (; i < lines.length && lines[i].includes("|"); i++) {
    body.append(el("tr", ...cells(lines[i]).map((c) => el("td", ...inline(c)))));
  }
  const wrap = el("div", el("table", el("thead", head), body));
  wrap.className = "table";
  return [wrap, i];
}

function list(lines, start) {
  const [, indent, marker] = lines[start].match(ITEM);
  const node = el(/\d/.test(marker) ? "ol" : "ul");
  if (/\d/.test(marker)) node.start = parseInt(marker, 10);
  let i = start;
  while (i < lines.length) {
    const m = lines[i].match(ITEM);
    if (m && m[1].length < indent.length) break;
    if (m && m[1].length > indent.length && node.lastChild) {
      const [child, next] = list(lines, i);
      node.lastChild.append(child);
      i = next;
    } else if (m) {
      if (/\d/.test(m[2]) !== /\d/.test(marker)) break;
      node.append(el("li", ...inline(m[3])));
      i++;
    } else if (lines[i].trim() && /^\s+/.test(lines[i])) {
      node.lastChild.append(el("br"), ...inline(lines[i].trim()));
      i++;
    } else if (!lines[i].trim() && ITEM.test(lines[i + 1] ?? "")) {
      i++;
    } else break;
  }
  return [node, i];
}

export function render(text) {
  const lines = text.split("\n");
  const out = document.createDocumentFragment();
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
    } else if (line.startsWith("```")) {
      const code = [];
      for (i++; i < lines.length && !lines[i].startsWith("```"); i++) code.push(lines[i]);
      i++;
      out.append(el("pre", el("code", code.join("\n"))));
    } else if (/^#{1,6}\s/.test(line)) {
      const [, marks, title] = line.match(/^(#{1,6})\s+(.*)$/) ?? [null, "#", line];
      out.append(el(marks.length <= 2 ? "h3" : "h4", ...inline(title)));
      i++;
    } else if (/^(-{3,}|\*{3,})\s*$/.test(line)) {
      out.append(el("hr"));
      i++;
    } else if (isTable(lines, i)) {
      const [node, next] = table(lines, i);
      out.append(node);
      i = next;
    } else if (ITEM.test(line)) {
      const [node, next] = list(lines, i);
      out.append(node);
      i = next;
    } else if (/^>/.test(line)) {
      const quote = [];
      for (; i < lines.length && /^>/.test(lines[i]); i++) quote.push(lines[i].replace(/^>\s?/, ""));
      out.append(el("blockquote", render(quote.join("\n"))));
    } else {
      const p = el("p", ...inline(line));
      for (i++; i < lines.length && lines[i].trim() && !SPECIAL.test(lines[i]) && !isTable(lines, i); i++) {
        p.append(el("br"), ...inline(lines[i]));
      }
      out.append(p);
    }
  }
  return out;
}
