import { Unzip, UnzipInflate } from "fflate";

export interface SheetSuggestion {
  sheet: string;
  range: { header: number; firstRow: number; lastRow: number; firstColumn: number; lastColumn: number } | null;
  headers: string[];
  warning: string;
}
export type WorkbookSuggestions = Record<string, SheetSuggestion[]>;
type Cell = { row: number; column: number; value: string; text: boolean };
const LIMIT = 16 * 1024 * 1024;
const decode = (bytes: Uint8Array) => new TextDecoder("utf-8", { fatal: true }).decode(bytes);

function xml(bytes?: Uint8Array): Document {
  if (!bytes) throw new Error("工作簿结构不完整，请手动填写范围。");
  const text = decode(bytes);
  if (/<!DOCTYPE|<!ENTITY/i.test(text)) throw new Error("不支持含外部实体的工作簿。");
  const document = new DOMParser().parseFromString(text, "application/xml");
  if (document.getElementsByTagName("parsererror").length) throw new Error("工作簿结构无法读取，请手动填写范围。");
  return document;
}
const tags = (node: Document | Element, name: string) => [...node.getElementsByTagNameNS("*", name)];

function workbookEntries(bytes: Uint8Array): Record<string, Uint8Array> {
  const entries: Record<string, Uint8Array> = Object.create(null);
  let expanded = 0, count = 0, started = 0, completed = 0;
  const unzip = new Unzip(file => {
    if (++count > 1024) throw new Error("工作簿包含过多内部文件，请手动填写范围。");
    if (!/^xl\/(workbook\.xml|_rels\/workbook\.xml\.rels|sharedStrings\.xml|worksheets\/[^/]+\.xml)$/.test(file.name)) return;
    if (entries[file.name] || (file.originalSize ?? 0) > LIMIT) throw new Error("工作簿结构重复或超过本地识别预算。");
    entries[file.name] = new Uint8Array();
    started++;
    const chunks: Uint8Array[] = [];
    let size = 0;
    file.ondata = (error, chunk, final) => {
      if (error) throw error;
      expanded += chunk.length; size += chunk.length;
      if (expanded > LIMIT) throw new Error("工作簿展开内容过大，请手动填写范围。");
      chunks.push(chunk);
      if (final) {
        const result = new Uint8Array(size); let offset = 0;
        for (const part of chunks) { result.set(part, offset); offset += part.length; }
        entries[file.name] = result; completed++;
      }
    };
    file.start();
  });
  unzip.register(UnzipInflate);
  // Bound output between checks even when a compressed entry misreports its size.
  for (let offset = 0; offset < bytes.length; offset += 256) unzip.push(bytes.subarray(offset, offset + 256), offset + 256 >= bytes.length);
  if (started !== completed) throw new Error("工作簿文件不完整，请重新选择文件。");
  return entries;
}

function suggest(sheet: string, cells: Cell[], warning = ""): SheetSuggestion {
  const result: SheetSuggestion = { sheet, range: null, headers: [], warning };
  if (!cells.length) return { ...result, warning: warning || "空工作表，请选择其他工作表。" };
  let top = 10001, bottom = 0, left = 129, right = 0;
  for (const cell of cells) {
    top = Math.min(top, cell.row); bottom = Math.max(bottom, cell.row);
    left = Math.min(left, cell.column); right = Math.max(right, cell.column);
  }
  if (bottom > 10000 || right > 128 || cells.length > 100000) return { ...result, warning: "数据超出支持范围，请手动选择较小的选区。" };
  const header = cells.filter(cell => cell.row === top).sort((a, b) => a.column - b.column);
  result.headers = header.map(cell => cell.value);
  if (warning) return result;
  if (bottom === top || header.length !== right - left + 1 || header.some(cell => !cell.text || !cell.value.trim()) || new Set(result.headers).size !== header.length) {
    return { ...result, warning: "表头或数据边界不明确，请核对并手动填写范围。" };
  }
  const rows = new Set(cells.map(cell => cell.row));
  if (rows.size !== bottom - top + 1 || cells.some(cell => cell.row > top && /^(合计|总计|小计|subtotal|total)$/i.test(cell.value.trim()))) {
    return { ...result, warning: "发现空行分区或汇总行，请确认要处理的连续数据范围。" };
  }
  result.range = { header: top, firstRow: top + 1, lastRow: bottom, firstColumn: left, lastColumn: right };
  return result;
}

export function inspectCsv(text: string): SheetSuggestion[] {
  text = text.replace(/^\uFEFF/, "");
  const cells: Cell[] = [];
  let row = 1, column = 1, value = "", quoted = false, closed = false;
  function cell() {
    if (value !== "") cells.push({ row, column, value, text: true });
    if (row > 10000 || column > 128 || cells.length > 100000) throw new Error("CSV 超出识别范围，请手动填写较小选区。");
    value = ""; closed = false; column++;
  }
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (quoted) {
      if (char === '"' && text[i + 1] === '"') { value += '"'; i++; }
      else if (char === '"') { quoted = false; closed = true; }
      else value += char;
    } else if (char === '"' && !value && !closed) quoted = true;
    else if (char === ",") cell();
    else if (char === "\r" || char === "\n") { cell(); row++; column = 1; if (char === "\r" && text[i + 1] === "\n") i++; }
    else { if (closed || char === '"') throw new Error("CSV 引号格式异常，请检查原文件。"); value += char; }
  }
  if (quoted) throw new Error("CSV 引号未闭合，请检查原文件。");
  if (value || closed || column > 1) cell();
  return [suggest("CSV", cells, cells.some(cell => /[\t;]/.test(cell.value) && cell.row === 1) && !cells.some(cell => cell.column > 1) ? "未识别到逗号分隔表头；仅支持 UTF-8、逗号分隔 CSV。" : "")];
}

export function validateWorkbookFile(file: File): void {
  if (!/\.(xlsx|csv)$/i.test(file.name) || file.size > 8 * 1024 * 1024) throw new Error("请选择不超过 8 MiB 的 XLSX 或 CSV 文件。");
  if (!file.size) throw new Error("文件内容为空。");
}

export async function inspectWorkbook(file: File): Promise<SheetSuggestion[]> {
  validateWorkbookFile(file);
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (/\.csv$/i.test(file.name)) return inspectCsv(decode(bytes));
  const entries = workbookEntries(bytes);
  const workbook = xml(entries["xl/workbook.xml"]), relations = xml(entries["xl/_rels/workbook.xml.rels"]);
  const shared = entries["xl/sharedStrings.xml"] ? tags(xml(entries["xl/sharedStrings.xml"]), "si").map(node => tags(node, "t").map(t => t.textContent ?? "").join("")) : [];
  const sheets = tags(workbook, "sheet");
  if (!sheets.length || sheets.length > 32) throw new Error("工作表数量超出本地识别范围，请手动填写。");
  return sheets.map(sheet => {
    const name = sheet.getAttribute("name") ?? "";
    const relationId = [...sheet.attributes].find(attr => attr.localName === "id")?.value;
    const relation = tags(relations, "Relationship").find(item => item.getAttribute("Id") === relationId);
    const target = relation?.getAttribute("Target") ?? "";
    const path = target.startsWith("/xl/") ? target.slice(1) : `xl/${target.replace(/^\.\//, "")}`;
    if (relation?.getAttribute("TargetMode") === "External" || !/^xl\/worksheets\/[^/]+\.xml$/.test(path)) return { sheet: name, range: null, headers: [], warning: "此工作表结构暂不支持自动识别，请手动填写。" };
    const document = xml(entries[path]);
    const hidden = sheet.getAttribute("state") && sheet.getAttribute("state") !== "visible" || [...tags(document, "row"), ...tags(document, "col")].some(item => /^(1|true)$/.test(item.getAttribute("hidden") ?? ""));
    const complex = tags(document, "mergeCell").length || tags(document, "f").length || tags(document, "tablePart").length;
    const cells: Cell[] = [];
    for (const node of tags(document, "c")) {
      const address = /^([A-Z]+)([1-9]\d*)$/.exec(node.getAttribute("r") ?? "");
      if (!address) throw new Error("存在无法识别的单元格地址，请手动填写范围。");
      const type = node.getAttribute("t"), raw = tags(node, "v")[0]?.textContent ?? "";
      const value = type === "s" ? shared[Number(raw)] : type === "inlineStr" ? tags(node, "t").map(t => t.textContent ?? "").join("") : raw;
      if (value === undefined) throw new Error("工作簿共享文本不完整，请检查文件。");
      if (value !== "" || tags(node, "f").length) cells.push({ row: Number(address[2]), column: [...address[1]].reduce((n, char) => n * 26 + char.charCodeAt(0) - 64, 0), value, text: type === "s" || type === "inlineStr" || type === "str" });
    }
    return suggest(name, cells, hidden ? "含隐藏工作表、行或列，不自动纳入；请手动确认可处理范围。" : complex ? "含合并单元格、公式或结构化表格，请手动核对表头与范围；识别不会执行公式。" : "");
  });
}
