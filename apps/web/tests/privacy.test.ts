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

  it("words the closet for those who use it", () => {
    expect(text()).toContain(
      "The closet is not open to everyone yet. This part applies only if you use it.",
    );
  });

  it("says each garment is kept as a written description", () => {
    expect(text()).toContain("We keep a written description of each garment");
  });

  it("says photos are deleted after reading", () => {
    expect(text()).toContain(
      "The photo you upload waits in private storage until our server has read it, and is then deleted.",
    );
  });

  it("says pictures are kept only if the person agrees, and for two days unanswered", () => {
    const page = text();
    expect(page).toContain(
      "We keep these pictures for longer than about two days only if you agree.",
    );
    expect(page).toContain(
      "If you have not answered, the first daily cleanup after a picture is a day old deletes it, so within about two days.",
    );
  });

  it("says a cut-out goes to a hosted model with zero retention", () => {
    expect(text()).toContain(
      "sends that cut-out, on a plain grey background, to a hosted AI model through Vercel’s AI Gateway with zero data retention.",
    );
  });

  it("says the person check can miss, and can be skipped for a print", () => {
    const page = text();
    expect(page).toContain("This is a strong filter, not a guarantee.");
    expect(page).toContain(
      "If it misses someone, or you tell us a face is a print, a picture of a person can be stored and sent to the AI model in the cut-out.",
    );
    expect(page).toContain(
      "that check is skipped for the new photo and any later retake of that garment.",
    );
  });

  it("says what can outlast forget me", () => {
    const page = text();
    expect(page).toContain(
      "Two things can outlast it for a short time. One is the count of closet photos you added that day",
    );
    expect(page).toContain("a photo or cut-out still being uploaded or read when you asked");
  });
});
