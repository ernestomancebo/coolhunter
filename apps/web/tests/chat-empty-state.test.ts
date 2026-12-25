import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ChatEmptyState } from "@/components/chat/chat-empty-state";
import { type ProfilePartKey, partHref, profileProgress } from "@/lib/profile-progress";

const done = (keys: ProfilePartKey[]) =>
  profileProgress({
    gender: keys.includes("gender"),
    sizes: keys.includes("sizes"),
    colour: keys.includes("colour"),
    style: keys.includes("style"),
    fragrance: keys.includes("fragrance"),
    location: keys.includes("location"),
  });

const render = (progress: ReturnType<typeof done> | null) =>
  renderToStaticMarkup(createElement(ChatEmptyState, { progress, prompts: [] }));

describe("ChatEmptyState", () => {
  it("shows only the old copy without progress", () => {
    const html = render(null);
    expect(html).toContain("Your personal shopper");
    expect(html).toContain("forget me");
    expect(html).not.toContain("Your profile");
    expect(html).not.toContain("Today");
  });

  it("shows the count, today's move and six cards in order", () => {
    const html = render(done(["gender", "sizes", "colour", "location"]));
    expect(html).toContain("Your profile · 4 of 6");
    const move = html.match(/<a href="([^"]+)"[^>]*>(?:(?!<\/a>).)*Today&#x27;s move/s);
    expect(move?.[1]).toBe(partHref("style"));
    const cards = [...html.matchAll(/<a href="([^"]+)"[^>]*data-state="(\w+)"/g)];
    expect(cards.map((m) => m[1])).toEqual(
      ["gender", "sizes", "colour", "style", "fragrance", "location"].map((k) =>
        partHref(k as ProfilePartKey),
      ),
    );
    expect(cards.map((m) => m[2])).toEqual(["done", "done", "done", "next", "todo", "done"]);
    expect(html.match(/aria-current="step"/g)).toHaveLength(1);
    expect(html).toMatch(
      /aria-current="step"[^>]*data-state="next"|data-state="next"[^>]*aria-current="step"/,
    );
    expect(html).toContain(">Next<");
    expect(html.match(/<span class="sr-only">Done<\/span>/g)).toHaveLength(4);
    expect(html).not.toContain('role="img"');
    expect(html).toContain("<path");
  });

  it("collapses to one line when complete", () => {
    const html = render(done(["gender", "sizes", "colour", "style", "fragrance", "location"]));
    expect(html).toContain("Your profile · complete");
    expect(html).not.toContain("Today");
    expect(html).not.toContain("data-state");
    expect(html).not.toContain("aria-current");
    expect(html).not.toContain("progressbar");
  });
});
