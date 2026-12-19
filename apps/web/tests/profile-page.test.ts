import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProfileBody } from "@/components/profile/profile-page";
import type { ProfileState } from "@/lib/profile-controller";
import type { ProfileView } from "@/lib/profile";
import { fromProfile } from "@/lib/sizes";
import { profile } from "./profile-fixture";

const noop = () => {};
const actions = { pickGender: noop, setSizes: noop, setLocation: noop };

function render(view: ProfileView = profile(), error: string | null = null) {
  const state: ProfileState = { profile: view, sizes: fromProfile(view.sizes), error };
  return renderToStaticMarkup(
    createElement(ProfileBody, {
      state,
      actions,
      colourAction: createElement("button", null, "colour action slot"),
      footer: createElement("p", null, "footer slot"),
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
});

describe("My Profile page body", () => {
  it("has the four rows in order, all open, and never says My Measures", () => {
    const html = render();
    const titles = ["Gender", "Sizes", "Colour palette", "Country and currency"];
    const at = titles.map((t) => html.indexOf(`>${t}<`));
    expect(at.every((i) => i >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    const toggles = html.match(/<button[^>]*data-row-toggle[^>]*>/g)!;
    expect(toggles).toHaveLength(4);
    expect(toggles.every((t) => t.includes('aria-expanded="true"'))).toBe(true);
    expect(html).not.toContain("My Measures");
  });

  it("shows None and an Add tag on every empty row", () => {
    const html = render();
    expect(html.match(/data-add-tag/g)).toHaveLength(4);
    expect(html.match(/>None</g)!.length).toBeGreaterThanOrEqual(4);
    expect(html).toContain(">Add<");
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
    expect(html).toContain("EUR");
    expect(html).toContain("Spain");
  });

  it("marks only the missing rows with Add", () => {
    const html = render(profile({ gender: "male", country: "ES", currency: "EUR" }));
    expect(html.match(/data-add-tag/g)).toHaveLength(2);
  });

  it("has the slots for the colour action and the danger zone", () => {
    const html = render();
    expect(html).toContain("colour action slot");
    expect(html).toContain("footer slot");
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
