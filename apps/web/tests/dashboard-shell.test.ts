import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { DashboardShell } from "@/components/dashboard-shell";
import { NAV_ITEMS } from "@/lib/nav";
import { type Gap, incompleteFor, missingLabel } from "@/lib/dashboard";
import type { ProfileView } from "@/lib/profile";
import { profile } from "./profile-fixture";

// The real UserButton needs Clerk context; the stub echoes showName.
vi.mock("@clerk/nextjs", () => ({
  UserButton: ({ showName, appearance }: { showName?: boolean; appearance?: unknown }) =>
    createElement("span", {
      "data-user-menu": String(Boolean(showName)),
      "data-appearance": JSON.stringify(appearance),
    }),
}));

const shell = (incomplete: Gap[] | null, active: "chat" | "profile" = "chat") =>
  renderToStaticMarkup(
    createElement(
      DashboardShell,
      { active, incomplete, conversations: createElement("p", null, "list slot") },
      createElement("p", null, "page body"),
    ),
  );

const onboarded = { outcome: "skipped" as const, at: "2026-12-18T10:00:00Z" };
const facts = {
  gender: "female" as const,
  sizes: [{ garment_class: "top", notation: "letter" as const, value: "M" }],
  colour: { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] },
  country: "ES",
  currency: "EUR",
};
// Both quizzes taken unless a test says otherwise; only their being null or not matters here.
const taken = {
  personal_style: {} as NonNullable<ProfileView["personal_style"]>,
  fragrance: {} as NonNullable<ProfileView["fragrance"]>,
};
// A profile with every fact and both quizzes, minus what `over` overrides.
const view = (
  signal: boolean,
  over: Partial<ProfileView> = {},
  record: typeof onboarded | null = onboarded,
) =>
  profile({
    ...facts,
    ...taken,
    onboarding: { needed: false, onboarded: record, incomplete: [], signal },
    ...over,
  });

describe("missingLabel", () => {
  it("names the items in words, in the order gender, sizes, colour, country", () => {
    expect(missingLabel(["shopping", "colour", "sizes", "gender"])).toBe(
      "gender, sizes, colour palette, country",
    );
    expect(missingLabel(["colour", "shopping"])).toBe("colour palette, country");
  });
});

describe("incompleteFor", () => {
  it("derives the gaps from the profile's facts, ordered, only when the API signals", () => {
    expect(incompleteFor(view(true, { country: null, currency: null, colour: null }))).toEqual([
      "colour",
      "shopping",
    ]);
    expect(incompleteFor(view(true, { gender: null, sizes: [] }))).toEqual(["gender", "sizes"]);
  });
  it("counts the location as set when either the country or the currency is", () => {
    expect(incompleteFor(view(true, { currency: null }))).toBeNull();
    expect(incompleteFor(view(true, { country: null }))).toBeNull();
  });
  it("is null when the API does not signal (never onboarded) or nothing is missing or the profile is unknown", () => {
    expect(incompleteFor(view(false, { colour: null }, null))).toBeNull();
    expect(incompleteFor(view(true))).toBeNull();
    expect(incompleteFor(profile())).toBeNull();
    expect(incompleteFor(null)).toBeNull();
  });
  it("flags a style or fragrance quiz not taken once the user has onboarded, even with nothing else missing", () => {
    expect(incompleteFor(view(false, { personal_style: null, fragrance: null }))).toEqual([
      "style",
      "fragrance",
    ]);
    expect(incompleteFor(view(false, { personal_style: null }))).toEqual(["style"]);
    expect(
      incompleteFor(view(true, { colour: null, personal_style: null, fragrance: null })),
    ).toEqual(["colour", "style", "fragrance"]);
  });
  it("flags no quiz for a user who has not onboarded", () => {
    expect(incompleteFor(profile())).toBeNull();
  });
});

describe("NAV_ITEMS", () => {
  it("lists Chat and My Profile with their hrefs", () => {
    expect(NAV_ITEMS.map((i) => [i.key, i.href])).toEqual([
      ["chat", "/chat"],
      ["profile", "/profile"],
    ]);
  });
});

describe("dashboard shell, collapsed", () => {
  const collapsed = () =>
    renderToStaticMarkup(
      createElement(
        DashboardShell,
        {
          active: "chat",
          incomplete: null,
          collapsed: true,
          conversations: createElement("p", null, "list slot"),
        },
        createElement("p", null, "page body"),
      ),
    );

  it("renders the rail: data-collapsed, a title and a faded (still named) label on each link, no list", () => {
    const html = collapsed();
    expect(html).toContain('data-collapsed="true"');
    for (const item of NAV_ITEMS) {
      const a = html.match(new RegExp(`<a [^>]*href="${item.href}"[^>]*>`))![0];
      expect(a).toContain(`title="${item.label}"`);
      expect(html).toMatch(new RegExp(`<span class="[^"]*md:opacity-0[^"]*">${item.label}</span>`));
    }
    expect(html).not.toContain("list slot");
    expect(html).not.toContain("sr-only");
  });

  it("names the toggle once: a static label, aria-expanded and aria-controls the nav", () => {
    const toggle = (html: string) => html.match(/<button [^>]*aria-expanded[^>]*>/)![0];
    const open = shell(null);
    const nav = open.match(/<nav [^>]*>/)![0];
    const id = nav.match(/ id="([^"]+)"/)![1];
    expect(toggle(open)).toContain('aria-label="Sidebar"');
    expect(toggle(open)).toContain('aria-expanded="true"');
    expect(toggle(open)).toContain(`aria-controls="${id}"`);
    expect(toggle(collapsed())).toContain('aria-label="Sidebar"');
    expect(toggle(collapsed())).toContain('aria-expanded="false"');
  });

  it("keeps every rail icon from shrinking in both states, and lets only the label give way", () => {
    for (const html of [shell(["colour"]), collapsed()]) {
      const svgs = html.match(/<svg [^>]*>/g)!;
      expect(svgs.length).toBeGreaterThanOrEqual(3);
      for (const svg of svgs) expect(svg).toMatch(/class="[^"]*shrink-0/);
      expect(html).toMatch(/<span class="min-w-0 overflow-hidden whitespace-nowrap/);
    }
  });

  it("turns the toggle icon only when collapsed", () => {
    const icon = (html: string) => html.match(/<svg [^>]*>/)![0];
    expect(icon(collapsed())).toContain("rotate-180");
    expect(icon(collapsed())).toContain("motion-safe:transition-transform");
    expect(icon(shell(null))).not.toContain("rotate-180");
  });

  it("uses the same padding in both states so icons and the avatar never move", () => {
    for (const html of [shell(null), collapsed()]) {
      for (const href of ["/chat", "/profile"]) {
        const a = html.match(new RegExp(`<a [^>]*href="${href}"[^>]*>`))![0];
        expect(a).toContain("md:px-[13.5px]");
        expect(a).not.toContain("md:px-0");
        expect(a).not.toContain("md:justify-center");
      }
      expect(html).toContain("md:px-[9.5px]");
    }
  });

  it("runs the rail's transitions only without reduced motion, and clips only on desktop", () => {
    const html = collapsed();
    const nav = html.match(/<nav [^>]*>/)![0];
    expect(nav).toContain("md:motion-safe:transition-[width]");
    expect(nav).toContain("md:overflow-x-hidden");
    expect(nav).not.toMatch(/(?<![:\w-])overflow-x-hidden/);
    expect(nav).not.toMatch(/(?<!motion-safe:)transition-\[width\]/);
    expect(html).toContain("motion-safe:transition-opacity");
    expect(html).not.toMatch(/(?<![:\w-])transition-(opacity|transform|\[width\])/);
  });

  it("fits the phone row: no avatar padding, a tight link padding, 44px height", () => {
    const html = shell(["colour"]);
    expect(html).toContain("max-md:px-0");
    const a = html.match(/<a [^>]*href="\/profile"[^>]*>/)![0];
    expect(a).toContain("px-2");
    expect(a).toContain("min-h-11");
    expect(html.match(/<nav [^>]*>/)![0]).toContain(" p-2 ");
  });

  it("keeps the amber dot's size and colour in the rail", () => {
    const html = renderToStaticMarkup(
      createElement(DashboardShell, { active: "chat", incomplete: ["colour"], collapsed: true }),
    );
    const dot = html.match(/<span [^>]*data-incomplete-dot[^>]*>/)![0];
    expect(dot).toContain("size-2");
    expect(dot).toContain("bg-signal");
  });

  it("hides the toggle on phones whatever the link's own display class", () => {
    const toggle = shell(null).match(/<button [^>]*aria-expanded[^>]*>/)![0];
    expect(toggle).toContain("max-md:hidden");
  });

  it("renders the open sidebar by default, with the list", () => {
    const html = shell(null);
    expect(html).toContain('data-collapsed="false"');
    expect(html).toContain("list slot");
  });
});

describe("dashboard shell, New chat and user menu", () => {
  const render = (collapsed: boolean, newChat?: string) =>
    renderToStaticMarkup(
      createElement(DashboardShell, {
        active: "chat",
        incomplete: null,
        collapsed,
        newChat: newChat ? createElement("i", null, newChat) : undefined,
      }),
    );

  it("collapsed without a slot falls back to a link to /chat labelled New chat", () => {
    const html = render(true);
    const a = html.match(/<a [^>]*aria-label="New chat"[^>]*>/)![0];
    expect(a).toContain('href="/chat"');
    expect(a).toContain('title="New chat"');
  });

  it("collapsed with a slot renders the slot instead of the link", () => {
    const html = render(true, "slot new chat");
    expect(html).toContain("slot new chat");
    expect(html).not.toContain('aria-label="New chat"');
  });

  it("open renders neither", () => {
    const html = render(false, "slot new chat");
    expect(html).not.toContain("slot new chat");
    expect(html).not.toContain('aria-label="New chat"');
  });

  it("puts the avatar first and hides the name on phones, in both states", () => {
    for (const c of [true, false]) {
      const html = render(c).replace(/&quot;/g, '"');
      expect(html).toContain('"userButtonBox":"flex-row-reverse! gap-2!"');
      expect(html).toContain('"userButtonOuterIdentifier":"max-md:hidden!"');
    }
  });

  it("shows the user menu with the name only when expanded", () => {
    expect(render(false)).toContain('data-user-menu="true"');
    expect(render(true)).toContain('data-user-menu="false"');
  });
});

describe("dashboard shell", () => {
  it("renders one 44px link per nav item, the active one current", () => {
    const html = shell(null, "profile");
    const anchors = html.match(/<a [^>]*>/g)!;
    expect(anchors).toHaveLength(NAV_ITEMS.length);
    for (const item of NAV_ITEMS) {
      const a = anchors.find((x) => x.includes(`href="${item.href}"`))!;
      expect(a).toContain("min-h-11");
      expect(a.includes('aria-current="page"')).toBe(item.key === "profile");
    }
  });

  it("has Chat, My Profile and the conversation slot, with the page body", () => {
    const html = shell(null);
    expect(html).toContain('href="/chat"');
    expect(html).toContain('href="/profile"');
    expect(html).toContain("list slot");
    expect(html).toContain("page body");
  });

  it("offers a Chats button for small screens when there are conversations, and none otherwise", () => {
    expect(shell(null)).toContain(">Chats<");
    const without = renderToStaticMarkup(
      createElement(DashboardShell, { active: "profile", incomplete: null }),
    );
    expect(without).not.toContain(">Chats<");
  });

  it("marks the active item", () => {
    const anchor = (html: string, href: string) =>
      html.match(new RegExp(`<a [^>]*href="${href}"[^>]*>`))![0];
    expect(anchor(shell(null, "profile"), "/profile")).toContain('aria-current="page"');
    expect(anchor(shell(null, "profile"), "/chat")).not.toContain("aria-current");
    expect(anchor(shell(null, "chat"), "/profile")).not.toContain("aria-current");
  });

  it("shows no dot when incomplete is null, and the plain accessible name", () => {
    const html = shell(null);
    expect(html).not.toContain("data-incomplete-dot");
    expect(html).not.toContain("incomplete:");
  });

  it("shows no dot for a never-onboarded user", () => {
    expect(shell(incompleteFor(profile()))).not.toContain("data-incomplete-dot");
  });

  it("shows the dot with the labelled item names when something is missing", () => {
    const html = shell(["colour", "shopping"]);
    expect(html).toContain("data-incomplete-dot");
    expect(html).toContain('aria-label="My Profile, incomplete: colour palette, country"');
  });

  it("names the quizzes in the label", () => {
    expect(missingLabel(["fragrance", "style", "colour"])).toBe(
      "colour palette, style quiz, fragrance quiz",
    );
  });

  it("shows no dot for an empty list", () => {
    expect(shell([])).not.toContain("data-incomplete-dot");
  });
});

describe("dashboard shell, closet", () => {
  const render = (closet?: { enabled: boolean; to_check: number }, collapsed = false) =>
    renderToStaticMarkup(
      createElement(DashboardShell, { active: "closet", incomplete: null, collapsed, closet }),
    );
  const entry = (html: string) => html.match(/<a [^>]*href="\/closet"[^>]*>/)?.[0];

  it("has no Closet entry when off", () => {
    expect(entry(render())).toBeUndefined();
    expect(entry(render({ enabled: false, to_check: 3 }))).toBeUndefined();
  });

  it("has an entry when on, current on the closet, without a mark", () => {
    const html = render({ enabled: true, to_check: 0 });
    expect(entry(html)).toContain('aria-current="page"');
    expect(entry(html)).toContain("min-h-11");
    expect(entry(html)).not.toContain("aria-label");
    expect(html).not.toContain("data-closet-dot");
  });

  it("shows a mark with an accessible label when there is something to check", () => {
    for (const collapsed of [false, true]) {
      const one = render({ enabled: true, to_check: 1 }, collapsed);
      expect(entry(one)).toContain('aria-label="Closet, 1 garment to check"');
      expect(one).toContain("data-closet-dot");
      expect(entry(render({ enabled: true, to_check: 2 }, collapsed))).toContain(
        'aria-label="Closet, 2 garments to check"',
      );
    }
  });
});
