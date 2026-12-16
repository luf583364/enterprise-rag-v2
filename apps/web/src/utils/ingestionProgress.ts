export interface IngestionProgressInput {
  status?: string | null;
  stage?: string | null;
  progress?: number | null;
  chunk_count?: number | null;
}

export function ingestionDisplayStatus(input: IngestionProgressInput): string {
  if (hasCompletedChunks(input)) return "ready";
  const normalized = normalizeIngestionStatus(input.status);
  return normalized || normalizeIngestionStatus(input.stage);
}

export function ingestionDisplayStage(input: IngestionProgressInput): string {
  if (hasCompletedChunks(input)) return "ready";
  const normalized = normalizeIngestionStatus(input.stage);
  return normalized || normalizeIngestionStatus(input.status);
}

export function ingestionProgressValue(input: IngestionProgressInput): number {
  const status = ingestionDisplayStatus(input);
  const stage = ingestionDisplayStage(input);

  if (isTerminalIngestionStatus(status)) return 100;
  if (typeof input.progress === "number" && input.progress > 0) return clampPercent(input.progress);
  if (status.includes("fail") || status.includes("error")) return 100;

  return progressFromStage(stage || status);
}

export function ingestionStatusLabel(value: string | null | undefined, enabled = true): string {
  if (!enabled) return "已停用";
  const normalized = normalizeIngestionStatus(value);
  if (normalized === "ready" || normalized === "completed" || normalized === "complete") return "已解析";
  if (normalized === "succeeded") return "已完成";
  if (normalized === "failed" || normalized.includes("fail") || normalized.includes("error")) return "失败";
  if (normalized === "cancelled" || normalized === "canceled") return "已取消";
  if (normalized === "needs_ocr") return "需 OCR";
  if (normalized === "pending_activation") return "待激活";
  if (normalized.includes("pending") || normalized.includes("queue")) return "排队中";
  if (normalized.includes("pars") || normalized.includes("extract")) return "解析中";
  if (normalized.includes("chunk")) return "切片中";
  if (normalized.includes("embed") || normalized.includes("index")) return "向量化中";
  if (normalized.includes("process")) return "处理中";
  if (normalized.includes("upload")) return "已上传";
  return value || "未知";
}

export function ingestionStageLabel(value: string | null | undefined): string {
  const normalized = normalizeIngestionStatus(value);
  if (!normalized) return "待确认";
  if (normalized === "current_release") return "已发布";
  if (normalized.includes("upload")) return "上传";
  if (normalized.includes("pars") || normalized.includes("extract")) return "解析";
  if (normalized.includes("chunk")) return "切片";
  if (normalized.includes("embed") || normalized.includes("index")) return "向量化";
  if (normalized === "ready" || normalized === "completed" || normalized === "complete") return "已解析";
  if (normalized === "failed" || normalized.includes("fail") || normalized.includes("error")) return "失败";
  if (normalized === "needs_ocr") return "等待 OCR";
  if (normalized === "pending_activation") return "等待索引激活";
  return value ?? "待确认";
}

export function ingestionStatusClass(value: string | null | undefined): "danger" | "neutral" | "success" | "warning" {
  const normalized = normalizeIngestionStatus(value);
  if (normalized.includes("fail") || normalized.includes("error")) return "danger";
  if (normalized === "cancelled" || normalized === "canceled") return "neutral";
  if (
    normalized.includes("ocr") ||
    normalized.includes("pending") ||
    normalized.includes("queue") ||
    normalized.includes("process") ||
    normalized.includes("pars") ||
    normalized.includes("chunk") ||
    normalized.includes("embed") ||
    normalized.includes("index")
  ) {
    return "warning";
  }
  if (isTerminalIngestionStatus(normalized)) return "success";
  return "neutral";
}

export function isTerminalIngestionStatus(value: string | null | undefined): boolean {
  const normalized = normalizeIngestionStatus(value);
  return (
    normalized === "ready" ||
    normalized === "completed" ||
    normalized === "complete" ||
    normalized === "succeeded" ||
    normalized === "failed" ||
    normalized === "cancelled" ||
    normalized === "canceled" ||
    normalized === "needs_ocr" ||
    normalized === "pending_activation"
  );
}

export function normalizeIngestionStatus(value: string | null | undefined): string {
  return (value ?? "").trim().toLowerCase();
}

function progressFromStage(value: string): number {
  const normalized = normalizeIngestionStatus(value);
  if (!normalized) return 0;
  if (normalized.includes("pending") || normalized.includes("queue")) return 10;
  if (normalized.includes("upload")) return 5;
  if (normalized.includes("pars") || normalized.includes("extract")) return 25;
  if (normalized.includes("chunk")) return 50;
  if (normalized.includes("embed") || normalized.includes("index")) return 80;
  if (normalized.includes("process")) return 45;
  return 0;
}

function hasCompletedChunks(input: IngestionProgressInput): boolean {
  const chunks = input.chunk_count ?? 0;
  if (chunks <= 0) return false;
  const status = normalizeIngestionStatus(input.status);
  const stage = normalizeIngestionStatus(input.stage);
  return (!status && !stage) || status.includes("upload") || stage.includes("upload");
}

function clampPercent(value: number): number {
  return Math.max(0, Math.min(100, Math.round(value)));
}
