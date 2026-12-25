import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ChatDemo } from "@/components/landing/chat-demo";
import { ProfilePreview } from "@/components/landing/profile-preview";
import { TasteTest } from "@/components/landing/taste-test";

describe("landing components", () => {
  it("renders the example chat labelled as an example, with the first conversation settled", () => {
    const html = renderToStaticMarkup(createElement(ChatDemo));
    expect(html).toContain("Example");
    expect(html).toContain("conversation</span>");
    expect(html).toContain("Show me a jacket in my size.");
    expect(html).toContain("You like linen");
    // visible on first paint: nothing starts hidden
    expect(html).not.toContain("opacity:0");
    expect(html).toContain("Tell me your sizes, or ask for a colour study");
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
  });

  it("renders the taste test at zero picks and links to the waitlist", () => {
    const html = renderToStaticMarkup(createElement(TasteTest));
    expect(html).toContain("Your profile · 0 of 3 picked");
    expect(html).toContain("Warm autumn");
    expect(html).toContain('href="/waitlist"');
    expect(html).toContain('aria-valuenow="0"');
  });

  it("renders My Profile as a labelled example with 5 of 6 and the palette still open", () => {
    const html = renderToStaticMarkup(createElement(ProfilePreview));
    expect(html).toContain("Your profile · 5 of 6");
    expect(html).toContain("Example profile, not a real account.");
    expect(html).toContain("The colour palette is still to do");
  });
});
