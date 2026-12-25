import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ResultCard } from "@/components/ui/result-card";

const action = createElement("a", { href: "#" }, "Open it");

const render = (props: Partial<Parameters<typeof ResultCard>[0]> = {}) =>
  renderToStaticMarkup(createElement(ResultCard, { index: 0, title: "Oud Wood", ...props }));

const whyItems = (html: string) => {
  const list = html.match(/<ul aria-label="Why it fits"[^>]*>(.*?)<\/ul>/s);
  const body = list?.[1];
  return body === undefined ? null : [...body.matchAll(/<li[\s>]/g)].length;
};

describe("ResultCard reasons", () => {
  it("renders at most three reasons", () => {
    const html = render({ reasons: ["one", "two", "three", "four", "five"] });
    expect(whyItems(html)).toBe(3);
    expect(html).toContain("one");
    expect(html).toContain("three");
    expect(html).not.toContain("four");
  });

  it("renders no Why it fits list without reasons", () => {
    const html = render({ reasons: [] });
    expect(html).not.toContain("Why it fits");
  });

  it("renders the action once, as the last child of the card body", () => {
    const html = render({ action });
    expect(html.split("Open it").length - 1).toBe(1);
    expect(html).toMatch(/<div class="mt-auto pt-2"><a href="#">Open it<\/a><\/div><\/div><\/li>$/);
  });
});
