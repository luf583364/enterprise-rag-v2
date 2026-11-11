import { ATTACHMENT_DEMAND_OUTPUT_CAPABILITY, type AnswerViewModel } from "@shared/answer-view-model";

/** Select the reading layout from the delivered blocks, without interpreting their text. */
export function attachmentReadingTitle(view?: AnswerViewModel | null): string {
  if (!view?.capabilities.some(c => c.enabled && c.capability_id === ATTACHMENT_DEMAND_OUTPUT_CAPABILITY)) return "";
  const sections = view.blocks.filter(b => b.visibility !== "details" && ["summary", "key_findings", "data_table"].includes(b.kind));
  if (sections.length < 3 || sections[0].kind !== "summary") return "";
  const files = new Set(view.citations.flatMap(c =>
    c.source_type === "temporary_attachment" && "file_name" in c && c.file_name ? [c.file_name] : []));
  return files.size === 1 ? `《${[...files][0]}》总结` : "附件总结";
}
