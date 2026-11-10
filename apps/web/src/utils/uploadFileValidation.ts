const SUPPORTED_UPLOAD_SUFFIX_LIST = [
  ".png",
  ".jpg",
  ".jpeg",
  ".pdf",
  ".docx",
  ".xlsx",
  ".txt",
  ".md",
];
const SUPPORTED_UPLOAD_SUFFIXES = new Set(SUPPORTED_UPLOAD_SUFFIX_LIST);
const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

export const UPLOAD_FILE_ACCEPT = SUPPORTED_UPLOAD_SUFFIX_LIST.join(",");

export function validateUploadFile(file: File, options: { allowCsv?: boolean } = {}): string | null {
  const suffixIndex = file.name.lastIndexOf(".");
  const suffix = suffixIndex >= 0 ? file.name.slice(suffixIndex).toLowerCase() : "";
  if (!SUPPORTED_UPLOAD_SUFFIXES.has(suffix) && !(options.allowCsv && suffix === ".csv")) {
    return "仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD";
  }
  if (file.size === 0) return "文件内容为空";
  if (file.size > MAX_UPLOAD_BYTES) return "文件不能超过 50 MB";
  return null;
}
