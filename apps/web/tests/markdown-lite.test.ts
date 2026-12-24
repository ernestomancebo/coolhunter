import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Markdown } from "@/components/ui/markdown";
import { parseBlocks, parseInline } from "@/lib/markdown-lite";

describe("markdown-lite", () => {
  it("splits bold from plain text", () => {
    expect(parseInline("a **b** c")).toEqual([
      { text: "a ", bold: false },
      { text: "b", bold: true },
      { text: " c", bold: false },
    ]);
  });

  it("keeps an unclosed ** as plain text while streaming", () => {
    expect(parseInline("half **done")).toEqual([{ text: "half **done", bold: false }]);
  });

  it("groups bullets into one list and separates paragraphs", () => {
    const blocks = parseBlocks("Intro\n\n- one\n- **two**\n\nOutro");
    expect(blocks.map((b) => b.kind)).toEqual(["p", "ul", "p"]);
  });

  it("renders strong and list items without asterisks", () => {
    const html = renderToStaticMarkup(
      createElement(Markdown, { text: "- **Dark Aoud** (Montale)" }),
    );
    expect(html).toContain("<li><strong>Dark Aoud</strong> (Montale)</li>");
    expect(html).not.toContain("**");
  });

  it("never passes HTML through", () => {
    const html = renderToStaticMarkup(createElement(Markdown, { text: "<img src=x onerror=1>" }));
    expect(html).toContain("&lt;img");
    expect(html).not.toContain("<img");
  });
});
