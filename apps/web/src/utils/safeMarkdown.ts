export type InlineToken =
  | { type: "text"; content: string }
  | { type: "strong"; content: string }
  | { type: "code"; content: string }
  | { type: "citation"; content: string }
  | { type: "math"; content: string; source: string; display: boolean }
  | { type: "link"; content: string; href: string };

export interface MarkdownListItem {
  text: string;
  children?: MarkdownListBlock[];
}

export type MarkdownListBlock = { type: "list"; ordered: boolean; start?: number; items: MarkdownListItem[] };

export type SafeMarkdownBlock =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph"; text: string }
  | { type: "blockquote"; text: string }
  | MarkdownListBlock
  | { type: "table"; columns: string[]; rows: string[][] }
  | { type: "math"; text: string; source: string }
  | { type: "code"; text: string }
  | { type: "diagram"; text: string }
  | { type: "rule" };

const LIST_RE = /^(\s*)([-+*]|\d{1,9}[.)])\s+(.+)$/;
const HEADING_RE = /^(#{1,3})\s+(.+)$/;
const SOURCE_HEADING_RE = /^(#{1,6})\s+(.+)$/;
const STANDALONE_STRONG_RE = /^\*\*(.+?)\*\*\s*[:：]?$/;
const RULE_RE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const MATH_START_RE = /^\s*(\$\$|\\\[)/;
const FENCE_RE = /^\s{0,3}(`{3,}|~{3,})/;
const CITATION_TAIL_RE = /^(?:〔\d{1,3}〕\s*)+$/;
const REPORT_ARTIFACT_LINK_RE = /^\/api\/reports\/goal-artifacts\/goal-report-[0-9a-f]{32}\/(?:preview|export\?format=html)$/;
const AGENT_ARTIFACT_LINK_RE = /^\/api\/chat\/agent-runs\/[0-9a-f]{64}\/files\/(?:analysis|extracted|query-[0-9a-f]{24})$/;

export function parseSafeMarkdown(content: string, streaming = false, verifiedSource = false): SafeMarkdownBlock[] {
  const lines = String(content || "").split(/\r?\n/);
  const blocks: SafeMarkdownBlock[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    // A partial marker must not create a paragraph that disappears on the next tick.
    if (streaming && index === lines.length - 1 && isPendingBlockLine(line)) break;

    const trimmed = line.trim();
    if (verifiedSource && CITATION_TAIL_RE.test(trimmed)
      && attachCitationTail(blocks.at(-1), trimmed)) {
      index += 1;
      continue;
    }

    const fence = line.match(FENCE_RE);
    if (fence) {
      const body: string[] = [];
      index += 1;
      const end = new RegExp(`^\\s{0,3}${fence[1][0]}{${fence[1].length},}\\s*$`);
      while (index < lines.length && !end.test(lines[index])) body.push(lines[index++]);
      const closed = index < lines.length;
      if (closed) index += 1;
      const language = line.slice(fence[0].length).trim().toLowerCase();
      blocks.push({ type: closed && language === "mermaid" ? "diagram" : "code", text: body.join("\n") });
      continue;
    }

    const math = line.match(MATH_START_RE);
    if (math) {
      const closing = math[1] === "$$" ? "$$" : "\\]";
      let body = line.slice(math[0].length);
      const end = closing === "$$" ? /(?<!\\)\$\$/ : /(?<!\\)\\\]/;
      index += 1;
      while (!end.test(body) && index < lines.length) {
        body += "\n" + lines[index++];
      }
      const matched = end.exec(body);
      if (matched) {
        const offset = matched.index + closing.length;
        blocks.push({ type: "math", text: body.slice(0, matched.index).trim(), source: math[1] + body.slice(0, offset) });
        if (body.slice(offset).trim()) lines.splice(index, 0, body.slice(offset));
      } else {
        // Keep an unfinished streaming formula inert until its closing delimiter arrives.
        if (!streaming) blocks.push({ type: "code", text: math[1] + body });
      }
      continue;
    }

    if (isMarkdownTableStart(lines, index)) {
      const cells = (row: string) => verifiedSource ? splitTableRow(row) : splitTableRow(row).map(plainTextFromMarkdown);
      const columns = cells(line);
      index += 2;
      const rows: string[][] = [];
      while (index < lines.length && isPipeRow(lines[index])) {
        if (streaming && index === lines.length - 1) {
          index += 1;
          break;
        }
        rows.push(cells(lines[index]));
        index += 1;
      }
      blocks.push({ type: "table", columns, rows });
      continue;
    }

    if (streaming && line.trimStart().startsWith("|") && lines.slice(index).every(value => !value.trim() || isPipeRow(value))) {
      break;
    }

    const heading = line.trim().match(verifiedSource ? SOURCE_HEADING_RE : HEADING_RE);
    if (heading) {
      blocks.push({
        type: "heading",
        level: verifiedSource ? heading[1].length : Math.max(2, heading[1].length),
        text: verifiedSource ? heading[2] : normalizeHeading(heading[2]),
      });
      index += 1;
      continue;
    }

    const standaloneStrong = !verifiedSource && line.trim().match(STANDALONE_STRONG_RE);
    if (standaloneStrong) {
      blocks.push({ type: "heading", level: 2, text: normalizeHeading(standaloneStrong[1]) });
      index += 1;
      continue;
    }

    if (RULE_RE.test(line)) {
      blocks.push({ type: "rule" });
      index += 1;
      continue;
    }

    if (line.trimStart().startsWith(">")) {
      const quote: string[] = [];
      while (index < lines.length && lines[index].trimStart().startsWith(">")) {
        quote.push(lines[index].trimStart().replace(/^>\s?/, ""));
        index += 1;
      }
      blocks.push({ type: "blockquote", text: quote.join(" ").trim() });
      continue;
    }

    const listItem = line.match(LIST_RE);
    if (listItem) {
      const [block, next] = parseList(lines, index, listItem);
      blocks.push(block);
      index = next;
      continue;
    }

    const paragraph: string[] = [line.trim()];
    index += 1;
    while (index < lines.length && lines[index].trim() && !startsBlock(lines, index, verifiedSource)
      && !(streaming && index === lines.length - 1 && isPendingBlockLine(lines[index]))) {
      paragraph.push(lines[index].trim());
      index += 1;
    }
    blocks.push({ type: "paragraph", text: paragraph.join(" ") });
  }

  return blocks;
}

function attachCitationTail(block: SafeMarkdownBlock | undefined, refs: string): boolean {
  // Keep the reference with the preceding text when the line wraps.
  const tail = "\u2060" + refs.replace(/〕\s*〔/g, "〕\u2060〔");
  if (block?.type === "paragraph" || block?.type === "blockquote") {
    block.text += tail;
    return true;
  }
  if (block?.type === "table") {
    const cells = block.rows.at(-1) ?? block.columns;
    if (!cells.length) return false;
    cells[cells.length - 1] += tail;
    return true;
  }
  if (block?.type === "list") {
    const item = block.items.at(-1);
    if (!item) return false;
    const nested = item.children?.at(-1);
    if (nested) return attachCitationTail(nested, refs);
    item.text += tail;
    return true;
  }
  return false;
}

function parseList(lines: string[], index: number, first: RegExpMatchArray, depth = 0): [MarkdownListBlock, number] {
  const indent = (match: RegExpMatchArray) => match[1].replace(/\t/g, "  ").length;
  const base = indent(first);
  const ordered = /^\d/.test(first[2]);
  const start = ordered ? Number.parseInt(first[2], 10) : 1;
  const items: MarkdownListItem[] = [];
  while (index < lines.length) {
    const match = lines[index].match(LIST_RE);
    if (!match || indent(match) < base) break;
    if (indent(match) > base && items.length && depth < 3) {
      const [child, next] = parseList(lines, index, match, depth + 1);
      const parent = items[items.length - 1];
      (parent.children ??= []).push(child);
      index = next;
      continue;
    }
    if (/^\d/.test(match[2]) !== ordered) break;
    items.push({ text: match[3].trim() });
    index += 1;
  }
  return [{ type: "list", ordered, items, ...(start !== 1 ? { start } : {}) }, index];
}

function isPendingBlockLine(line: string): boolean {
  const text = line.trim();
  if (/^(?:#{1,3}|[-+*](?:\s*[-*]){0,2}|\d+[.)]?|`{1,2}|~{1,2}|\\|\$)$/.test(text)) return true;
  if (!text.startsWith("**")) return false;
  const closing = text.indexOf("**", 2);
  // A standalone bold line becomes a heading only once the line is complete.
  return closing < 0 || /^[:：]?$/.test(text.slice(closing + 2).trim());
}

const INLINE_MARKER = /(`+)([^`\n]+)\1|(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$|\\\[([\s\S]+?)\\\]|(?<![\\$])\$(?![\s$])([^$\n]*?\S)(?<!\\)\$(?![\d$])|\\\(([\s\S]+?)\\\)|(\*\*[^*\n]+\*\*|(?<!!)\[[^\]\n]+\]\([^\s()]+\))|〔\d{1,3}〕/g;

/** Insert reading breaks only between complete sentences, never inside an inline object or quotation. */
export function topicParagraphs(text: string): string[] {
  if (text.length < 120 || typeof Intl.Segmenter !== "function") return [text];
  const protectedRanges = [
    ...text.matchAll(INLINE_MARKER),
    ...text.matchAll(/“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"/gu),
  ].map(match => [match.index!, match.index! + match[0].length]);
  const paragraphs: string[] = [];
  let start = 0;
  for (const sentence of new Intl.Segmenter(undefined, { granularity: "sentence" }).segment(text)) {
    const end = sentence.index + sentence.segment.length;
    if (end - start < 60 || end === text.length || protectedRanges.some(([a, b]) => a < end && end < b)) continue;
    paragraphs.push(text.slice(start, end));
    start = end;
  }
  paragraphs.push(text.slice(start));
  return paragraphs;
}

export function parseInlineMarkdown(content: string): InlineToken[] {
  const source = String(content || "");
  const tokens: InlineToken[] = [];
  let cursor = 0;
  for (const match of source.matchAll(INLINE_MARKER)) {
    const offset = match.index ?? 0;
    if (offset > cursor) tokens.push({ type: "text", content: source.slice(cursor, offset) });
    const value = match[0];
    const mathContent = match[3] ?? match[4] ?? match[5] ?? match[6];
    if (value.startsWith("〔")) {
      tokens.push({ type: "citation", content: value });
    } else if (mathContent !== undefined) {
      tokens.push({ type: "math", content: mathContent, source: value, display: match[3] !== undefined || match[4] !== undefined });
    } else if (value.startsWith("**")) {
      tokens.push({ type: "strong", content: value.slice(2, -2) });
    } else if (value.startsWith("`")) {
      tokens.push({ type: "code", content: match[2] });
    } else {
      const labelEnd = value.indexOf("](");
      const href = value.slice(labelEnd + 2, -1);
      tokens.push((REPORT_ARTIFACT_LINK_RE.test(href) || AGENT_ARTIFACT_LINK_RE.test(href))
        ? { type: "link", content: value.slice(1, labelEnd), href }
        : { type: "text", content: value });
    }
    cursor = offset + value.length;
  }
  if (cursor < source.length) tokens.push({ type: "text", content: source.slice(cursor) });
  return tokens.length ? tokens : [{ type: "text", content: source }];
}

export function plainTextFromMarkdown(content: string): string {
  return parseInlineMarkdown(content)
    .map((token) => token.type === "math" ? token.source : token.content)
    .join("")
    .trim();
}

function startsBlock(lines: string[], index: number, verifiedSource: boolean): boolean {
  const value = lines[index];
  return (
    (verifiedSource && CITATION_TAIL_RE.test(value.trim())) ||
    isMarkdownTableStart(lines, index) ||
    (verifiedSource ? SOURCE_HEADING_RE : HEADING_RE).test(value.trim()) ||
    (!verifiedSource && STANDALONE_STRONG_RE.test(value.trim())) ||
    RULE_RE.test(value) ||
    value.trimStart().startsWith(">") ||
    LIST_RE.test(value) ||
    MATH_START_RE.test(value) ||
    FENCE_RE.test(value)
  );
}

function normalizeHeading(value: string): string {
  return plainTextFromMarkdown(value)
    .replace(/^【(.+)】$/, "$1")
    .replace(/^\[(.+)]$/, "$1")
    .trim();
}

function isMarkdownTableStart(lines: string[], index: number): boolean {
  return isPipeRow(lines[index]) && index + 1 < lines.length && isSeparatorRow(lines[index + 1]);
}

function isPipeRow(line: string): boolean {
  return line.trim().includes("|");
}

function isSeparatorRow(line: string): boolean {
  const cells = splitTableRow(line);
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell.trim()));
}

function splitTableRow(line: string): string[] {
  const source = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
  const cells = [""];
  for (let index = 0; index < source.length; index += 1) {
    const char = source[index];
    if (char === "\\" && (source[index + 1] === "|" || source[index + 1] === "\\")) {
      cells[cells.length - 1] += source[++index];
    } else if (char === "|") cells.push("");
    else cells[cells.length - 1] += char;
  }
  return cells.map((cell) => cell.trim());
}
