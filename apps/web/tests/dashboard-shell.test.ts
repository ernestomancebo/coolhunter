import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DashboardShell } from "@/components/dashboard-shell";
import { incompleteFor, missingLabel } from "@/lib/dashboard";
import type { OnboardingStep } from "@/lib/profile";
import { profile } from "./profile-fixture";

const shell = (incomplete: OnboardingStep[] | null, active: "chat" | "profile" = "chat") =>
  renderToStaticMarkup(
    createElement(
      DashboardShell,
      { active, incomplete, conversations: createElement("p", null, "list slot") },
      createElement("p", null, "page body"),
    ),
  );

const onboarded = { outcome: "skipped" as const, at: "2026-12-18T10:00:00Z" };
const view = (incomplete: OnboardingStep[], signal: boolean, record = onboarded) =>
  profile({ onboarding: { needed: false, onboarded: record, incomplete, signal } });

describe("missingLabel", () => {
  it("names the items in words, in the order gender, sizes, colour, country", () => {
    expect(missingLabel(["shopping", "colour", "sizes", "gender"])).toBe(
      "gender, sizes, colour palette, country",
    );
    expect(missingLabel(["colour", "shopping"])).toBe("colour palette, country");
  });
});

describe("incompleteFor", () => {
  it("passes the API's incomplete list, ordered, only when the API signals", () => {
    expect(incompleteFor(view(["shopping", "colour"], true))).toEqual(["colour", "shopping"]);
  });
  it("is null when the API does not signal (never onboarded) or nothing is missing or the profile is unknown", () => {
    expect(incompleteFor(view(["colour"], false))).toBeNull();
    expect(incompleteFor(view([], true))).toBeNull();
    expect(incompleteFor(profile())).toBeNull();
    expect(incompleteFor(null)).toBeNull();
  });
});

describe("dashboard shell", () => {
  it("has Chat, My Profile and the conversation slot, with the page body", () => {
    const html = shell(null);
    expect(html).toContain('href="/chat"');
    expect(html).toContain('href="/profile"');
    expect(html).toContain("list slot");
    expect(html).toContain("page body");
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

  it("shows no dot for an empty list", () => {
    expect(shell([])).not.toContain("data-incomplete-dot");
  });
});
