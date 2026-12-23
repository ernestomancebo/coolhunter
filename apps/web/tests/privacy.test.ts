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

  it("says chats keep the fragrances they showed, not their notes", () => {
    const page = text();
    expect(page).toContain(
      "the fragrances shown in them (for each, its name, house and concentration, why it was picked, " +
        "where it clashes with scents you avoid or a fragrance-free preference, and which of your preferences the picks used, " +
        "but never its list of notes or its link)",
    );
    expect(page).toContain(
      "even if you later redo or clear the style or fragrance quiz or your saved scents.",
    );
    expect(page).not.toMatch(/(?:keep|keeps|store|stores|stored)[^.]*\bnotes\b[^.]*fragrance/i);
  });

  it("says the fragrance details shown come from 10ML, with credit", () => {
    expect(text()).toContain(
      "The notes and the link on a fragrance you open come from 10ML when you open it, are held for up to 5 minutes and are not kept in your chat. 10ML is credited wherever they appear.",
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
