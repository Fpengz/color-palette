import { html, nothing, render } from "lit-html";

// A small Markdown subset for assistant answers. Text only ever becomes text nodes, so
// markup in a reply stays inert. Links show their address and images are never loaded.

const inline = new RegExp([
  "(?<ticks>`+)(?<code>.+?)\\k<ticks>(?!`)",
  "\\*\\*(?=\\S)(?<bold>(?:(?!\\*\\*).)*?\\S\\*?)\\*\\*(?!\\*)",
  // L*, a* and b* are color axes. Emphasis cannot open after a letter or close before one.
  "(?<![\\p{L}\\p{N}*])\\*(?=[^\\s*])(?<italic>[^*]*[^\\s*])\\*(?![\\p{L}\\p{N}*])",
  "!?\\[(?<label>[^\\]]+)\\]\\((?<url>[^()\\s]+)\\)",
  "\\\\(?<escaped>[\\\\`*_#|\\[\\]()>.-])",
].join("|"), "gu");

export function parseInline(text) {
  const parts = [];
  let end = 0;
  const add = value => {
    if (typeof value === "string" && typeof parts.at(-1) === "string") parts[parts.length - 1] += value;
    else if (value) parts.push(value);
  };
  for (const match of text.matchAll(inline)) {
    const { code, bold, italic, label, url, escaped } = match.groups;
    add(text.slice(end, match.index));
    if (code !== undefined) add({ type: "code", text: code });
    else if (bold !== undefined) add({ type: "bold", parts: parseInline(bold) });
    else if (italic !== undefined) add({ type: "italic", parts: parseInline(italic) });
    else if (label !== undefined) add(label === url ? url : label + " (" + url + ")");
    else add(escaped);
    end = match.index + match[0].length;
  }
  add(text.slice(end));
  return parts;
}

const bullet = /^(\s*)(?:([-*+•])|(\d{1,3})[.)])\s+(.*)$/;
const divider = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(cell => parseInline(cell.trim()));

export function parseMarkdown(text) {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let paragraph = [];
  const flush = () => {
    if (paragraph.length) blocks.push({ type: "paragraph", parts: parseInline(paragraph.join("\n")) });
    paragraph = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^\s*(`{3,})/);
    const heading = line.match(/^#{1,6}\s+(.+?)\s*#*$/);
    if (fence) {
      flush();
      const code = [];
      // An unfinished block stays code while the rest is still arriving.
      while (++i < lines.length && !lines[i].trim().startsWith(fence[1])) code.push(lines[i]);
      blocks.push({ type: "code", text: code.join("\n") });
    } else if (heading) {
      flush();
      blocks.push({ type: "heading", parts: parseInline(heading[1]) });
    } else if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
      flush();
      blocks.push({ type: "rule" });
    } else if (line.includes("|") && divider.test(lines[i + 1] || "") && lines[i + 1].includes("|")) {
      flush();
      const block = { type: "table", head: cells(line), rows: [] };
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) block.rows.push(cells(lines[i]));
      i--;
      blocks.push(block);
    } else if (bullet.test(line)) {
      flush();
      i = readList(lines, i, blocks) - 1;
    } else if (line.trim()) paragraph.push(line.trim());
    else flush();
  }
  flush();
  return blocks;
}

// Reads one list and the lists nested in it. Returns the first line after it.
function readList(lines, start, blocks) {
  const [, indent, , number] = lines[start].match(bullet);
  const list = { type: "list", ordered: number !== undefined, start: Number(number) || 1, items: [] };
  blocks.push(list);
  let i = start;
  while (i < lines.length) {
    const match = lines[i].match(bullet);
    if (match && match[1].length > indent.length + 1) {
      i = readList(lines, i, list.items.at(-1).blocks);
    } else if (match) {
      if (match[1].length < indent.length || (match[3] !== undefined) !== list.ordered) break;
      list.items.push({ parts: parseInline(match[4]), blocks: [] });
      i++;
    } else if (!lines[i].trim() && bullet.test(lines[i + 1] || "")) i++;
    else if (/^\s+\S/.test(lines[i])) {
      list.items.at(-1).parts.push("\n", ...parseInline(lines[i].trim()));
      i++;
    } else break;
  }
  return i;
}

const spans = parts => parts.map(part => {
  if (typeof part === "string") return part;
  if (part.type === "code") return html`<code>${part.text}</code>`;
  return part.type === "bold" ? html`<b>${spans(part.parts)}</b>` : html`<em>${spans(part.parts)}</em>`;
});

const templates = {
  paragraph: ({ parts }) => html`<p>${spans(parts)}</p>`,
  heading: ({ parts }) => html`<h3>${spans(parts)}</h3>`,
  rule: () => html`<hr>`,
  code: ({ text }) => html`<pre><code>${text}</code></pre>`,
  list({ ordered, start, items }) {
    const rows = items.map(item => html`<li>${spans(item.parts)}${blocks(item.blocks)}</li>`);
    return ordered ? html`<ol start=${start}>${rows}</ol>` : html`<ul>${rows}</ul>`;
  },
  table: ({ head, rows }) => html`<div class="reply-table"><table>
    <thead><tr>${head.map(cell => html`<th>${spans(cell)}</th>`)}</tr></thead>
    <tbody>${rows.map(row => html`<tr>${head.map((_, i) => html`<td>${row[i] ? spans(row[i]) : nothing}</td>`)}</tr>`)}</tbody>
  </table></div>`,
};
const blocks = list => list.map(block => templates[block.type](block));

export function renderMarkdown(node, text) {
  render(blocks(parseMarkdown(text)), node);
}
