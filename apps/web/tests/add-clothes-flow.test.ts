import { readFileSync } from "node:fs";
import { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  AddClothesFlow,
  hasUnsavedTaps,
  warnBeforeUnload,
} from "@/components/closet/add-clothes-flow";
import { ClosetLoadError } from "@/components/closet/closet-load-error";
import { CheckStep } from "@/components/closet/check-step";
import { GarmentGrid } from "@/components/closet/garment-grid";
import { GarmentPicture } from "@/components/closet/garment-picture";
import { changesFrom } from "@/components/closet/garment-editor";
import { PicturesStep } from "@/components/closet/pictures-step";
import { focusAfterRemove, UploadStep } from "@/components/closet/upload-step";
import type { Item } from "@/lib/add-clothes-controller";
import type { ClosetView, GarmentView } from "@/lib/closet";
import { fetchCloset, returnPath } from "@/lib/closet-server";
import { COLOUR_NAMES, GARMENT_TYPES } from "@/lib/closet-types";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: () => {}, refresh: () => {} }),
}));

const noop = () => {};

function garment(id: string, over: Partial<GarmentView> = {}): GarmentView {
  return {
    id,
    reading: "ready",
    retake_reason: null,
    stuck: false,
    kind: { family: "shirt", type: "overshirt" },
    look: {
      colors: [{ name: "olive", lab: [42, -8, 24], share: 0.9 }],
      pattern: "plain",
      details: [],
      material: null,
    },
    owner: { still_wears: null, fit: null, keep_anyway: false, checked: false },
    has_picture: false,
    judgement: null,
    created_at: "2026-12-26T00:00:00Z",
    ...over,
  };
}

const closet = (garments: GarmentView[] = []): ClosetView => ({
  garments,
  gaps: [],
  roles: {},
  keep_pictures: null,
});

const item = (id: string, over: Partial<Item> = {}): Item => ({
  id,
  file: {} as File,
  preview: `blob:${id}`,
  upload: "sent",
  error: null,
  ...over,
});

const html = (element: ReactElement) => renderToStaticMarkup(element).replaceAll("&#x27;", "'");

const upload = (items: Item[], intro = false) =>
  html(
    createElement(UploadStep, {
      items,
      intro,
      disabled: false,
      onAdd: noop,
      onRemove: noop,
      onRetry: noop,
    }),
  );

const flow = (initial: ClosetView) =>
  html(createElement(AddClothesFlow, { initial, returnTo: "/closet" }));

const grid = (items: Item[], selected: string[] = [], garments: GarmentView[] = []) =>
  html(
    createElement(GarmentGrid, {
      label: "Your photos",
      items,
      garments,
      selected: new Set(selected),
      disabled: false,
      onToggle: noop,
    }),
  );

const check = (garments: GarmentView[], items: Item[] = []) =>
  html(
    createElement(CheckStep, {
      garments,
      items,
      disabled: false,
      onFix: noop,
      onRetake: noop,
      onRetry: noop,
      onTryAgain: noop,
      onAddMore: noop,
    }),
  );

/** Every element of a tree built by a component without hooks. */
function elements(node: ReactNode): ReactElement<Record<string, unknown>>[] {
  if (Array.isArray(node)) return node.flatMap(elements);
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [node, ...elements(node.props.children as ReactNode)];
}

const INTRO =
  "We keep a written description of each garment. We delete your photos once we've read them. If you say yes, we keep a cut-out picture of each garment.";

describe("closing the tab", () => {
  it("is warned about until the cleanup is run", () => {
    const target = new EventTarget();
    const stop = warnBeforeUnload(target);
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      target.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leave()).toBe(true);
    stop();
    expect(leave()).toBe(false);
  });
});

describe("upload step", () => {
  it("shows the intro only for an empty closet", () => {
    expect(flow(closet())).toContain(INTRO);
    const checked = garment("a", {
      owner: {
        still_wears: { value: true, asked_on: "2026-12-26" },
        fit: { value: "good", asked_on: "2026-12-26" },
        keep_anyway: false,
        checked: true,
      },
    });
    const later = flow(closet([checked]));
    expect(later).toContain("Lay each garment flat");
    expect(later).not.toContain("We keep a written description");
  });

  it("recommends laying clothes flat, on the upload step", () => {
    expect(upload([])).toContain(
      "Lay each garment flat on a plain surface of a different colour. Flat works better than a hanger.",
    );
  });

  it("says to keep the app open while sending, then that it can be closed", () => {
    const sending = upload([item("a", { upload: "sending" })]);
    expect(sending).toContain("Keep the app open");
    expect(sending).not.toContain("All uploaded");
    const sent = upload([item("a")]);
    expect(sent).toContain(
      "All uploaded. You can close this, and we'll have your closet ready shortly.",
    );
    expect(sent).not.toContain("Keep the app open");
  });

  it("offers a retry and removal for a photo that failed, and never says all uploaded", () => {
    const out = upload([item("a"), item("b", { upload: "failed", error: "Nope." })]);
    expect(out).toContain("Nope.");
    expect(out).toContain("Try again");
    expect(out).toContain("Remove");
    expect(out).not.toContain("All uploaded");
    expect(out).not.toContain("Keep the app open");
  });
});

describe("the two grids", () => {
  it("worn grid asks to tap what is still worn, with a These are new button", () => {
    const out = flow(closet([garment("a")]));
    expect(out).toContain("Tap everything you still wear.");
    expect(out).toContain(">These are new<");
  });

  it("fits grid asks to tap what does not fit", () => {
    const worn = { value: true, asked_on: "2026-12-26" };
    const owner = { still_wears: worn, fit: null, keep_anyway: false, checked: false };
    const out = flow(closet([garment("a", { owner })]));
    expect(out).toContain("Tap anything that doesn't fit well.");
    expect(out).not.toContain("These are new");
  });

  it("tiles are toggle buttons with aria-pressed and a name such as Photo 3", () => {
    const out = grid([item("a"), item("b"), item("c")], ["c"]);
    expect(out.match(/aria-pressed="false"/g)).toHaveLength(2);
    expect(out.match(/aria-pressed="true"/g)).toHaveLength(1);
    expect(out).toContain(">Photo 3</span>");
  });

  it("a photo that cannot be previewed shows a numbered card that can still be tapped", () => {
    const out = grid([item("a", { preview: null, file: null })], [], [garment("a")]);
    expect(out).toContain('data-card="1"');
    expect(out).toContain('aria-pressed="false"');
    expect(out).not.toContain("<img");
    expect(out).not.toContain('disabled=""');
  });

  it("shows the cutout in place of a photo no longer on the device", () => {
    const out = grid(
      [item("a", { preview: null, file: null })],
      [],
      [garment("a", { has_picture: true })],
    );
    expect(out).toContain('src="/api/closet/garments/a/picture"');
  });
});

describe("pictures step", () => {
  const props = { disabled: false, onChoose: vi.fn(), onSkip: vi.fn() };

  it("both buttons have the same variant and none is preselected", () => {
    const out = html(createElement(PicturesStep, props));
    const buttons = [...out.matchAll(/<button[^>]*class="([^"]*)"[^>]*>(Yes|No),[^<]*</g)];
    expect(buttons).toHaveLength(2);
    expect(buttons[0]![1]).toBe(buttons[1]![1]);
    expect(out).not.toContain("aria-pressed");
    expect(out).not.toContain("autofocus");
    expect(out).toContain("You can delete them any time.");
  });

  it("Skip saves no, as does the No button", () => {
    const buttons = elements(PicturesStep(props)).filter((e) => e.props.onClick);
    const click = (name: string) =>
      (
        buttons.find((b) => String(b.props.children).startsWith(name))!.props.onClick as () => void
      )();
    click("Skip");
    expect(props.onSkip).toHaveBeenCalledTimes(1);
    expect(props.onChoose).not.toHaveBeenCalled();
    click("No");
    expect(props.onChoose).toHaveBeenLastCalledWith(false);
    click("Yes");
    expect(props.onChoose).toHaveBeenLastCalledWith(true);
  });
});

describe("check step", () => {
  it("shows Working on it, the retake reason, It's a print, What is this? and Try again", () => {
    const out = check([
      garment("a", { reading: "queued", stuck: true }),
      garment("b", { reading: "needs_retake", retake_reason: "person" }),
      garment("c", { kind: { family: "top", type: null } }),
    ]);
    expect(out).toContain("Working on it");
    expect(out).toContain("Try again");
    expect(out).toContain("Photograph the garment on its own.");
    expect(out).toContain("It's a print");
    expect(out).toContain("What is this?");
  });

  it("names each found garment with its type and main colour", () => {
    const out = check([garment("a")]);
    expect(out).toContain("Overshirt");
    expect(out).toContain("olive");
  });

  it("gives the other refusals their reason and no print button", () => {
    const out = check([
      garment("a", { reading: "needs_retake", retake_reason: "too_alike" }),
      garment("b", { reading: "needs_retake", retake_reason: "unreadable" }),
      garment("c", { reading: "failed" }),
    ]);
    expect(out).toContain("Try a surface in a different colour.");
    expect(out).toContain("We couldn't open this photo.");
    expect(out).toContain("We couldn't read this photo.");
    expect(out).not.toContain("It's a print");
    expect(out.match(/>Retake</g)).toHaveLength(3);
  });

  it("leaves out what was checked before, and shows a new photo still on its way", () => {
    const owner = { still_wears: null, fit: null, keep_anyway: false, checked: true };
    const out = check([garment("a", { owner })], [item("new", { upload: "sending" })]);
    expect(out).not.toContain("Overshirt");
    expect(out).toContain("Sending");
  });
});

describe("telling the cards on Check apart", () => {
  const refused = (id: string, over: Partial<GarmentView> = {}) =>
    garment(id, { reading: "needs_retake", retake_reason: "person", ...over });
  const names = (out: string) => [...out.matchAll(/aria-label="([^"]*)"/g)].map((m) => m[1]);

  it("numbers every card and puts the number in the button names", () => {
    const out = check(
      [
        refused("a"),
        garment("b", { reading: "failed" }),
        garment("c", { reading: "queued", stuck: true }),
        garment("d"),
      ],
      [item("a"), item("b"), item("c"), item("d"), item("e", { upload: "failed", error: "No." })],
    );
    expect(names(out)).toEqual(
      expect.arrayContaining([
        "Retake, photo 1",
        "It's a print, photo 1",
        "Retake, photo 2",
        "Try again, photo 3",
        "Edit photo 4: Overshirt, olive",
        "Try again, photo 5",
      ]),
    );
    for (const n of [1, 2, 3, 4, 5]) expect(out).toContain(`>Photo ${n}<`);
  });

  it("shows the person's own photo for a garment that was not read", () => {
    const out = check([refused("b")], [item("a"), item("b")]);
    expect(out).toContain('src="blob:b"');
    expect(out).toContain(">Photo 2<");
  });

  it("numbers a garment with no photo on the device after the ones that have one", () => {
    const out = check([refused("old"), refused("a")], [item("a")]);
    expect(out.indexOf(">Photo 1<")).toBeLessThan(out.indexOf(">Photo 2<"));
    expect(names(out)).toContain("Retake, photo 2");
  });

  it("says how many are still being read", () => {
    const queued = garment("a", { reading: "queued" });
    expect(check([queued], [item("a"), item("b")])).toMatch(
      /role="status"[^>]*>2 photos are still being read\.</,
    );
    expect(check([queued])).toContain("1 photo is still being read.");
    expect(check([garment("a")])).toMatch(/role="status"[^>]*><\/p>/);
  });
});

describe("leaving and removing", () => {
  const owner = (worn: boolean, fit: "good" | "poor") => ({
    still_wears: { value: worn, asked_on: "2026-12-26" },
    fit: { value: fit, asked_on: "2026-12-26" },
    keep_anyway: false,
    checked: false,
  });
  const taps = (worn: string[], poorFit: string[], garments: GarmentView[] = []) =>
    hasUnsavedTaps({
      items: [item("a")],
      worn: new Set(worn),
      poorFit: new Set(poorFit),
      closet: closet(garments),
    });

  it("knows taps that have not been saved, whatever the step", () => {
    expect(taps([], [])).toBe(false);
    expect(taps(["a"], [])).toBe(true);
    expect(taps([], ["a"])).toBe(true);
    const saved = garment("a", { owner: owner(true, "poor") });
    expect(taps(["a"], ["a"], [saved])).toBe(false);
    expect(taps([], ["a"], [saved])).toBe(true);
  });

  it("moves focus to the photo that took the removed one's place", () => {
    expect(focusAfterRemove(0, 2)).toBe(0);
    expect(focusAfterRemove(2, 2)).toBe(1);
    expect(focusAfterRemove(0, 0)).toBeNull();
  });

  it("keeps the number on a card out of the tile's name", () => {
    expect(grid([item("a", { preview: null })])).toMatch(/data-card="1" aria-hidden="true"/);
  });

  it("offers a way back when the closet cannot be loaded", () => {
    const out = html(createElement(ClosetLoadError, { returnTo: "/closet/cleanup" }));
    expect(out).toContain('href="/closet/cleanup"');
    expect(out).toContain("Go back");
  });
});

describe("garment picture", () => {
  it("is an outline icon tinted with the main colour when there is no cutout", () => {
    const out = html(createElement(GarmentPicture, { garment: garment("a") }));
    expect(out).toContain("lab(42 -8 24)");
    expect(out).toContain('data-family="shirt"');
    expect(out).not.toContain("<img");
  });
});

describe("editor", () => {
  const before = garment("a");

  it("sends only what was changed", () => {
    expect(changesFrom(before, { type: "overshirt", color: "olive", pattern: "plain" })).toEqual(
      {},
    );
    expect(changesFrom(before, { type: "shirt", color: "olive", pattern: "striped" })).toEqual({
      type: "shirt",
      pattern: "striped",
    });
    const unknown = garment("b", { kind: { family: null, type: null } });
    expect(changesFrom(unknown, { type: "", color: "navy", pattern: "plain" })).toEqual({
      color: "navy",
    });
  });

  it("offers the same types and colours as the API", () => {
    const source = readFileSync(
      new URL("../../../packages/api/src/coolhunter_api/domain/closet.py", import.meta.url),
      "utf8",
    );
    const section = (from: string, to: string) =>
      source.slice(source.indexOf(from), source.indexOf(to));
    const keys = (text: string) => [...text.matchAll(/^ {8}"([^"]+)":/gm)].map((m) => m[1]!);
    expect(Object.values(GARMENT_TYPES).flat().sort()).toEqual(
      keys(section("TYPES: Mapping", "DETAILS")).sort(),
    );
    expect([...COLOUR_NAMES]).toEqual(keys(section("COLOURS: Mapping", "NEUTRAL_NAMES")));
  });
});

describe("page", () => {
  it("returns to where the person came from", () => {
    expect(returnPath("cleanup")).toBe("/closet/cleanup");
    expect(returnPath("closet")).toBe("/closet");
  });

  it("an unknown ?from goes to /closet", () => {
    for (const from of [undefined, "", "outfits", "//evil.example", ["cleanup"], "__proto__"]) {
      expect(returnPath(from)).toBe("/closet");
    }
  });

  const session = { userId: "u", getToken: async () => "t" };
  const load = (response: Response) =>
    fetchCloset({ session, apiUrl: "http://api", fetchImpl: async () => response });

  it("tells a feature that is off from a closet that could not be read", async () => {
    expect(await load(Response.json(closet()))).toEqual(closet());
    expect(await load(new Response(null, { status: 404 }))).toBe("off");
    expect(await load(new Response(null, { status: 500 }))).toBeNull();
    expect(await load(Response.json({ nope: true }))).toBeNull();
  });
});

describe("after a review", () => {
  it("Check offers to add more clothes", () => {
    expect(check([garment("a")])).toContain("Add more clothes");
  });

  it("asked again, a garment shows and is named as what was found, not as a number", () => {
    const out = html(
      createElement(GarmentGrid, {
        label: "Your clothes",
        items: [item("a", { preview: null })],
        garments: [garment("a")],
        selected: new Set<string>(),
        disabled: false,
        asFound: true,
        onToggle: noop,
      }),
    );
    expect(out).toContain('data-family="shirt"');
    expect(out).toContain("Photo 1: Overshirt, olive");
  });

  it("answering again has two steps and no upload", () => {
    const view = closet([
      garment("a", {
        owner: {
          still_wears: { value: true, asked_on: "2026-12-26" },
          fit: { value: "good", asked_on: "2026-12-26" },
          keep_anyway: false,
          checked: true,
        },
      }),
    ]);
    const out = html(
      createElement(AddClothesFlow, { initial: view, returnTo: "/closet/cleanup", again: true }),
    );
    expect(out).toContain("Step 1 of 2");
    expect(out).toContain("Do you still wear these?");
    expect(out).not.toContain("These are new");
    expect(out).not.toContain(">Back<");
  });
});
