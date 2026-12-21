import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import Privacy from "@/app/privacy/page";

/** The page's text, with the markup and the line breaks of the source gone. */
function text(): string {
  return renderToStaticMarkup(createElement(Privacy))
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;|&rsquo;/g, "'")
    .replace(/\s+/g, " ");
}

describe("privacy page", () => {
  it("says what the fragrance index is sent", () => {
    expect(text()).toContain(
      "10ML Fragrance Index " +
        "Fragrance search terms, scent and occasion tags and fragrance references for discovery. " +
        "In the chat, the search terms taken from what you say (notes, occasion, season, audience and the words you describe it with), " +
        "the notes you like or avoid, the names and houses of fragrances you mention or saved as favourites, and fragrance ids. " +
        "No account or complete profile is sent.",
    );
  });

  it("says the model providers see the scents, never the quiz answers or scores", () => {
    expect(text()).toContain(
      "They see the scents you told Coolhunter you like or avoid or, once you complete the " +
        "fragrance quiz, the notes and occasions it found and whether you prefer fragrance-free. " +
        "They never see your style or fragrance quiz answers or scores.",
    );
  });
});
