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
