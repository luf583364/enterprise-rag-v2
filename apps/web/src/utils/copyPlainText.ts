import { citationSourceTitle, citationWebUrl, type SourceCitation } from "./citationSources";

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

/** Read the existing render, including collapsed limitations, without changing its layout. */
export function renderedAnswerText(element: HTMLElement | null, citations: SourceCitation[] = []): string {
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
  clone.querySelectorAll("details").forEach(details => { details.open = true; });
  clone.querySelectorAll("button, [role='dialog'], [role='status'], [data-copy-omit]").forEach(control => control.remove());
  clone.querySelectorAll<HTMLElement>("[data-copy-value]").forEach(node => { node.textContent = node.dataset.copyValue ?? node.textContent; });
  element.ownerDocument.body.appendChild(clone);
  try {
    const sources = citations.map(citation => `[${citation.citation_id}] ${citationSourceTitle(citation)}${citationWebUrl(citation) ? ` ${citationWebUrl(citation)}` : ""}`);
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
