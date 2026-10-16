import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import SafeMath from "./SafeMath.vue";
import SafeMarkdownContent from "./SafeMarkdownContent.vue";

describe("safe formula presentation", () => {
  it("renders inline, display, aligned math and the historical Gauss formula through shared Markdown", async () => {
    const content = String.raw`区域 $\Omega$ 和 \(\Sigma\)。**$F=ma$**。金额公式：$\text{销售额}=q\times p$。

$$ \iiint_{\Omega} (\nabla \cdot \mathbf{F})\,dV = \require{enclose}\mathop{\vcenter{\hbox{$\oiint_{\Sigma}$}}} \mathbf{F}\cdot\mathbf{n}\,dS $$

\[
\begin{aligned} F &= ma \\ E &= mc^2 \end{aligned}
\]`;
    const html = await renderToString(h(SafeMarkdownContent, { content }));
    expect(html.match(/class="katex"/g)).toHaveLength(6);
    expect(html.match(/class="katex-display"/g)).toHaveLength(2);
    expect(html).toContain("<math");
    expect(html).toContain('encoding="application/x-tex"');
    expect(html).not.toContain("math-expression__notice");
  });

  it("preserves malformed or oversized formulas and prevents macro definitions leaking between messages", async () => {
    for (const text of [String.raw`\frac{a}{`, String.raw`\unknownCommand{x}`, "x".repeat(12001), String.raw`\def\loop{\loop}\loop`]) {
      const html = await renderToString(h(SafeMath, { text, source: text, display: true }));
      expect(html).toContain("公式暂无法排版");
      expect(html).not.toContain('class="katex"');
    }
    await renderToString(h(SafeMath, { text: String.raw`\gdef\custom{a}\custom`, source: "original" }));
    expect(await renderToString(h(SafeMath, { text: String.raw`\custom`, source: "original" }))).toContain("公式暂无法排版");
  });

  it("does not turn untrusted TeX, raw HTML, code or incomplete delimiters into executable content", async () => {
    const content = [
      String.raw`$\href{javascript:alert(1)}{click}$ $\includegraphics{https://example.com/a.png}$ $\htmlStyle{position:fixed}{x}$`,
      "<img src=x onerror=alert(1)>", "`$x$`", "```latex\n$$x^2$$\n```", "$$\n\\frac{x}{",
    ].join("\n\n");
    const html = await renderToString(h(SafeMarkdownContent, { content }));
    expect(html).not.toMatch(/<(?:script|img|a)\b/);
    expect(html).not.toContain('style="position:fixed');
    expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(html).toContain("$$x^2$$");
    expect(html).toContain("\\frac{x}{");
  });
});
