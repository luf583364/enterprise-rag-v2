export function canPreviewAttachment(item: { source_type: string; content_type: string }): boolean {
  return (
    item.source_type === "image" ||
    item.content_type === "application/pdf" ||
    item.content_type.startsWith("text/")
  );
}

export function formatAttachmentSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatAttachmentTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "上传时间未知";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
const formats = {
  word: ["Word 文档", "#185ABD"], sheet: ["Excel 表格", "#107C41"], csv: ["CSV 表格", "#107C41"],
  pdf: ["PDF 文档", "#D93025"], slides: ["PPT 演示文稿", "#D24726"], text: ["文本文件", "#78716C"],
  markdown: ["Markdown 文档", "#475569"], log: ["日志文件", "#78716C"], image: ["图片", "#7C5CC4"],
  archive: ["压缩文件", "#92734E"], other: ["其他文件", "#64748B"],
} as const;
type Format = keyof typeof formats;
const extensions: Record<string, Format> = {
  doc: "word", docx: "word", xls: "sheet", xlsx: "sheet", csv: "csv", pdf: "pdf", ppt: "slides",
  pptx: "slides", txt: "text", md: "markdown", markdown: "markdown", log: "log",
  png: "image", jpg: "image", jpeg: "image", webp: "image", gif: "image", svg: "image", bmp: "image",
  zip: "archive", "7z": "archive", rar: "archive", tar: "archive", gz: "archive",
};
const mimeExtension: Record<string, string> = {
  "application/msword": "doc", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
  "application/vnd.ms-excel": "xls", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
  "application/vnd.ms-powerpoint": "ppt", "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
  "application/pdf": "pdf", "text/csv": "csv", "text/markdown": "md", "application/zip": "zip",
  "application/x-7z-compressed": "7z", "application/vnd.rar": "rar",
  "image/png": "png", "image/jpeg": "jpeg", "image/webp": "webp", "image/gif": "gif", "image/svg+xml": "svg",
};

export function attachmentFormat(name: string, contentType = "", sourceType?: "image" | "document") {
  const ext = /[^.]\.([a-z0-9]+)$/i.exec(name.trim())?.[1]?.toLowerCase() ?? "";
  const mime = contentType.split(";")[0].trim().toLowerCase();
  const canonical = Object.hasOwn(mimeExtension, mime) ? mimeExtension[mime] : "";
  const extensionKind = Object.hasOwn(extensions, ext) ? extensions[ext] : undefined;
  let kind = extensions[canonical] ?? extensionKind ?? (mime === "text/plain" ? "text" : "other");
  if (sourceType === "image" || (sourceType !== "document" && mime.startsWith("image/"))) kind = "image";
  else if (sourceType === "document" && kind === "image") kind = "other";
  const formatExt = extensionKind === kind || kind === "other" || (!canonical && ext) ? ext : extensions[canonical] === kind ? canonical : "";
  const badge = kind === "markdown" ? "MD" : (formatExt || (kind === "text" ? "txt" : "file")).toUpperCase();
  const [label, color] = formats[kind];
  return { kind, badge, label: ["image", "archive"].includes(kind) && badge !== "FILE" ? badge + " " + label : label, color };
}

export function saveAttachmentBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

