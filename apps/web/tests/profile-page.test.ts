import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { FragranceRowActions } from "@/components/profile/fragrance-row-actions";
import { StatedScents } from "@/components/profile/stated-scents";
import { ProfileBody } from "@/components/profile/profile-page";
import type { ProfileView } from "@/lib/profile";
import type { ProfileState } from "@/lib/profile-controller";
import { fromProfile } from "@/lib/sizes";
import { result } from "./fragrance-quiz-fixture";
import type { ScentsView } from "@/lib/scents";
import { profile } from "./profile-fixture";

// The shell's UserButton needs Clerk context, which a static render has none of.
vi.mock("@clerk/nextjs", () => ({ UserButton: () => null }));

const noop = () => {};
const actions = {
  pickGender: noop,
  setSizes: noop,
  setLocation: noop,
};

function render(view: ProfileView = profile(), error: string | null = null) {
  const state: ProfileState = { profile: view, sizes: fromProfile(view.sizes), error };
  return renderToStaticMarkup(
    createElement(ProfileBody, {
      state,
      actions,
      colourAction: createElement("button", null, "colour action slot"),
      styleActions: createElement("button", null, "style action slot"),
      fragranceActions: createElement(FragranceRowActions, {
        hasResult: view.fragrance !== null || view.scents !== null,
        hasQuiz: view.fragrance !== null,
        refresh: async () => {},
      }),
      footer: createElement("p", null, "footer slot"),
      refresh: async () => {},
    }),
  );
}

const filled = profile({
  gender: "female",
  sizes: [
    { garment_class: "top", notation: "letter", value: "M" },
    { garment_class: "top", notation: "number", value: "18" },
  ],
  colour: { season: "Soft Autumn", palette: ["olive", "camel"], neutrals: ["cream", "taupe"] },
  country: "ES",
  currency: "EUR",
  fragrance: { version: 1, confirmed_at: "2026-12-19T00:00:00Z", preferences: result.preferences },
  personal_style: {
    affinities: [],
    primary: ["classic", "elegant"],
    secondary: ["romantic"],
    liked: ["colours.pastel"],
    avoided: ["aesthetics.quiet-luxury"],
    version: 1,
    confirmed_at: "2026-12-19T00:00:00Z",
  },
});

describe("My Profile page body", () => {
  it("has the six rows in order, all open, and never says My Measures", () => {
    const html = render();
    const titles = [
      "Gender",
      "Sizes",
      "Colour palette",
      "My Style",
      "My Fragrance",
      "Country and currency",
    ];
    const at = titles.map((t) => html.indexOf(`>${t}<`));
    expect(at.every((i) => i >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    const toggles = html.match(/<button[^>]*data-row-toggle[^>]*>/g)!;
    expect(toggles).toHaveLength(6);
    expect(toggles.every((t) => t.includes('aria-expanded="true"'))).toBe(true);
    expect(html).not.toContain("My Measures");
  });

  it("shows None and an Add tag on the empty plain rows", () => {
    const html = render();
    expect(html.match(/data-add-tag/g)).toHaveLength(3);
    expect(html.match(/>None</g)!.length).toBeGreaterThanOrEqual(3);
    expect(html).toContain(">Add<");
  });

  it("calls the missing colour study and both quizzes with a dot and a hook, not an Add tag", () => {
    const html = render();
    expect(html.match(/data-todo-dot/g)).toHaveLength(3);
    expect(html.match(/data-todo-hook/g)).toHaveLength(3);
    expect(html).toContain("One selfie, deleted right after");
    expect(html).toContain("Your profile · 0 of 6");
  });

  it("shows no dots and a complete strip when everything is filled", () => {
    const html = render(filled);
    expect(html).not.toContain("data-todo-dot");
    expect(html).toContain("Your profile · complete");
  });

  it("shows no Add tag and the values on filled rows", () => {
    const html = render(filled);
    expect(html).not.toContain("data-add-tag");
    expect(html).toContain(">Female<");
    expect(html).toContain("M, 18");
    expect(html).toContain(">Soft Autumn<");
    expect(html).toContain('data-swatch="olive"');
    expect(html).toContain('data-swatch="taupe"');
    expect(html).toContain(">Your colours<");
    expect(html).toContain(">Your neutrals<");
    expect(html).toMatch(/<img[^>]*src="\/flags\/es\.svg"[^>]*alt=""/);
    expect(html).toContain("Classic · Elegant");
    expect(html).toContain(">Also leaning toward<");
    expect(html).toContain(">You like<");
    expect(html).toContain(">You avoid<");
    expect(html).toContain(">Quiet luxury<");
    expect(html).toContain("EUR");
    expect(html).toContain("Spain");
  });

  it("marks only the missing rows", () => {
    const html = render(profile({ gender: "male", country: "ES", currency: "EUR" }));
    expect(html.match(/data-add-tag/g)).toHaveLength(1);
    expect(html.match(/data-todo-hook/g)).toHaveLength(3);
  });

  it("has the slots for the colour action and the danger zone", () => {
    const html = render();
    expect(html).toContain("colour action slot");
    expect(html).toContain("style action slot");
    expect(html).toContain("footer slot");
  });

  it("shows fragrance preferences and actions", () => {
    expect(render()).toContain("/profile/fragrance-quiz");
    expect(render()).toContain("Take the fragrance quiz");
    expect(render(filled)).toContain("Woody");
    expect(render(filled)).toContain("Fruit");
    expect(render(filled)).toContain("Everyday");
    expect(render(filled)).toContain("Clear my fragrance");
    expect(render(filled)).toContain("Retake the quiz");
    expect(
      render(
        profile({
          fragrance: {
            version: 1,
            confirmed_at: "2026-12-19",
            preferences: { ...result.preferences, title: "Fragrance-free" },
          },
        }),
      ),
    ).toContain("Fragrance-free");
  });

  it("has no clothing preferences row any more", () => {
    const html = render(filled);
    expect(html).not.toContain("Clothing preferences");
    expect(html).not.toContain("Clear preferences");
    // the My Style quiz summary and its own controls stay
    expect(html).toContain("Classic · Elegant");
    expect(html).toContain("style action slot");
  });

  it("shows a save error as an alert", () => {
    expect(render(filled, "Could not save.")).toMatch(/role="alert"[^>]*>Could not save\./);
    expect(render()).not.toContain('role="alert"');
  });

  it("shows no emoji", () => {
    expect(render(filled)).not.toMatch(/\p{Extended_Pictographic}/u);
  });
});

describe("My Profile load error", () => {
  it("says the profile could not be read and offers a retry, with no dot", async () => {
    const { ProfileLoadError } = await import("@/components/profile/profile-error");
    const html = renderToStaticMarkup(createElement(ProfileLoadError, { onRetry: noop }));
    expect(html).toMatch(/role="alert"[^>]*>We couldn&#x27;t load your profile/);
    expect(html).toContain(">Try again<");
    expect(html).not.toContain("data-incomplete-dot");
  });
});

describe("My Fragrance row", () => {
  describe("stated scents", () => {
    const scents: ScentsView = {
      liked: [
        { note: "oud", scent_class: "woods", guessed: false },
        { note: "tuberose", scent_class: "floral", guessed: true },
      ],
      avoided: [{ note: "patchouli", scent_class: null, guessed: false }],
      confirmed_at: "2026-12-22T00:00:00Z",
    };
    const stated = profile({ scents });

    it("lists liked and avoided notes as stored, the row no longer empty", () => {
      const html = render(stated);
      expect(html).toContain("Scents you like");
      expect(html).toContain("Scents you avoid");
      expect(html).toContain("oud");
      expect(html).toContain("tuberose");
      expect(html).toContain("patchouli");
      expect(html).not.toContain("Occasions");
      expect(html.match(/data-add-tag/g)).toHaveLength(3);
      // the quiz itself is still missing, so the dot stays; the hook only replaces an empty row
      expect(html.match(/data-todo-dot/g)).toHaveLength(3);
      expect(html.match(/data-todo-hook/g)).toHaveLength(2);
    });

    it("says Still exploring in the summary", () => {
      expect(render(stated)).toContain("Still exploring");
      expect(render(filled)).not.toContain("Still exploring");
    });

    it("shows a known class beside the note, never a guessed or missing one", () => {
      const html = render(stated);
      expect(html).toContain("Woods");
      expect(html).not.toContain("Flowers");
    });

    it("gives each tag a remove button of at least 36px named after the note", () => {
      const html = render(stated);
      expect(html).toContain('aria-label="Remove oud"');
      expect(html).toContain('aria-label="Remove tuberose"');
      expect(html).toContain('aria-label="Remove patchouli"');
      expect(
        html.match(/data-remove-scent[^>]*>|class="-my-1 flex size-9/g)?.length,
      ).toBeGreaterThanOrEqual(3);
      expect(html.match(/flex size-9 items-center/g)).toHaveLength(3);
      expect(html).not.toContain("×");
    });

    it("has no input field: adding is by chat", () => {
      const html = renderToStaticMarkup(
        createElement(StatedScents, { scents, refresh: async () => {} }),
      );
      expect(html).not.toContain("<input");
      expect(html).toContain("Remove oud");
    });

    it("offers clear, and the quiz as a first take", () => {
      const html = render(stated);
      expect(html).toContain("Clear my fragrance");
      expect(html).toContain("Take the fragrance quiz");
    });

    it("shows the quiz tags alone once a quiz exists", () => {
      const html = render({ ...filled, scents });
      expect(html).toContain("Woody");
      expect(html).not.toContain("Remove oud");
      expect(html).not.toContain("Still exploring");
    });

    it("keeps the neutral empty copy, since the shopper cannot save scents yet", () => {
      const html = render();
      expect(html).toContain("Discover the scent families and notes you gravitate towards.");
      expect(html).not.toContain("Tell the shopper");
    });
  });

  describe("preferred projection", () => {
    const withProjection = (projection: string) =>
      profile({
        fragrance: {
          version: 1,
          confirmed_at: "2026-12-19",
          preferences: {
            ...result.preferences,
            answers: { ...result.preferences.answers, projection },
          },
        },
      });

    it("shows the quiz's choice as a plain word", () => {
      expect(render(withProjection("close"))).toContain("Close to skin");
      expect(render(withProjection("moderate"))).toContain("Moderate");
      expect(render(withProjection("prominent"))).toContain("Prominent");
    });

    it("shows nothing when unsure or unknown", () => {
      expect(render(withProjection("unsure"))).not.toContain("Preferred presence");
      expect(render(withProjection("loud"))).not.toContain("Preferred presence");
    });
  });
});
