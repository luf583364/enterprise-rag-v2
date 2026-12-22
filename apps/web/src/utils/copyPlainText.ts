import type { AnswerBlockV1, AnswerBlockV2 } from "@shared/answer-view-model";
import { citationSourceLabel, citationWebUrl, type SourceCitation } from "./citationSources";

const renderedMarkdown = new WeakMap<HTMLElement, string>();

export function rememberRenderedMarkdown(element: HTMLElement, content: string): void {
  renderedMarkdown.set(element, content);
}

export interface ClipboardWriter {
  writeText(value: string): Promise<void>;
}

export interface ClipboardFallbackDocument {
  body: {
    appendChild(node: HTMLTextAreaElement): unknown;
  };
  createElement(tagName: "textarea"): HTMLTextAreaElement;
  execCommand(commandId: string): boolean;
}

interface AnswerCopyContext {
  viewId: string;
  citations: SourceCitation[];
  blocks: Pick<AnswerBlockV1 | AnswerBlockV2, "block_id" | "kind" | "citation_ids">[];
  hasFinalReportSummary: boolean;
}

/** Only copy delivered blocks. Expand limitations on the clone, never on the reader's page. */
export function renderedAnswerText(
  element: HTMLElement | null,
  { viewId, citations, blocks, hasFinalReportSummary }: AnswerCopyContext,
): string {
  if (!element) return "";
  const clone = element.cloneNode(true) as HTMLElement;
  clone.setAttribute("aria-hidden", "true");
  clone.style.cssText = `position:fixed;left:-10000px;top:0;opacity:0;pointer-events:none;width:${element.getBoundingClientRect().width}px`;
  const markdownClones = clone.querySelectorAll<HTMLElement>(".safe-markdown");
  element.querySelectorAll<HTMLElement>(".safe-markdown").forEach((node, index) => {
    const source = renderedMarkdown.get(node);
    if (source === undefined) return;
    const target = markdownClones[index];
    target.textContent = source;
    target.style.whiteSpace = "pre-wrap";
  });
  clone.querySelectorAll("button, [role='dialog'], [role='status']:not([data-copy-keep]), [data-copy-omit]").forEach(control => control.remove());
  const byId = new Map(blocks.map(block => [block.block_id, block]));
  clone.querySelectorAll<HTMLDetailsElement>("details:not([open])").forEach(details => {
    const id = details.closest<HTMLElement>("[data-copy-block]")?.dataset.copyBlock;
    if (id && byId.get(id)?.kind === "limitations") details.open = true;
    else if (details.hasAttribute("data-copy-block")) details.remove();
  });
  const cited = new Set<string>();
  clone.querySelectorAll<HTMLElement>("[data-copy-block]").forEach(node => {
    const block = byId.get(node.dataset.copyBlock!);
    if (!block) return;
    if (node.querySelector("[data-copy-cell-sources]")) {
      // Table filtering and masking have already selected the visible cell references.
      const cells = new Set(Array.from(node.querySelectorAll<HTMLElement>("[data-copy-citation]"),
        cell => cell.dataset.copyCitation));
      for (const id of block.citation_ids) if (cells.has(id)) cited.add(id);
    } else if (!node.hasAttribute("data-copy-incomplete")) {
      // An unfinished block header may announce sources of content not yet received.
      for (const id of block.citation_ids) cited.add(id);
    }
  });
  clone.querySelectorAll<HTMLElement>("[data-copy-value]").forEach(node => { node.textContent = node.dataset.copyValue ?? node.textContent; });
  element.ownerDocument.body.appendChild(clone);
  try {
    // A standalone report summary carries its sources at view level only.
    const reportOnly = hasFinalReportSummary && !blocks.some(block =>
      block.kind !== "citations" && block.kind !== "actions" && block.citation_ids.length);
    const numbered = viewId.startsWith("goal-answer-");
    const sources = citations.flatMap((citation, index) => {
      if (!reportOnly && !cited.has(citation.citation_id)) return [];
      const url = citationWebUrl(citation);
      return [`[${numbered ? index + 1 : citation.citation_id}] ${citationSourceLabel(citation)}${url ? ` ${url}` : ""}`];
    });
    return [clone.innerText, ...(sources.length ? ["依据", ...sources] : [])].join("\n");
  } finally {
    clone.remove();
  }
}

export async function copyPlainText(
  value: string,
  clipboard: ClipboardWriter | undefined = globalThis.navigator?.clipboard,
  documentRef: ClipboardFallbackDocument | undefined = globalThis.document,
): Promise<boolean> {
  const text = String(value || "");
  if (!text.trim()) return false;

  if (clipboard?.writeText) {
    try {
      await clipboard.writeText(text);
      return true;
    } catch {
      // Some embedded or non-secure browser contexts reject Clipboard API access.
    }
  }

  return copyWithSelection(text, documentRef);
}

function copyWithSelection(
  value: string,
  documentRef: ClipboardFallbackDocument | undefined,
): boolean {
  if (!documentRef?.body || !documentRef.execCommand) return false;

  const textarea = documentRef.createElement("textarea");
  textarea.value = value;
  textarea.setAttribute("readonly", "");
  textarea.setAttribute("aria-hidden", "true");
  textarea.style.position = "fixed";
  textarea.style.top = "0";
  textarea.style.left = "0";
  textarea.style.opacity = "0";
  textarea.style.pointerEvents = "none";
  documentRef.body.appendChild(textarea);
  textarea.select();

  try {
    return documentRef.execCommand("copy");
  } catch {
    return false;
  } finally {
    textarea.remove();
  }
}
