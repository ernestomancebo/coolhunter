import { readFileSync } from "node:fs";
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CleanupPage from "@/app/closet/cleanup/page";
import MyClosetPage from "@/app/closet/page";
import { ClosetBody } from "@/components/closet/closet-page";
import { GapList } from "@/components/closet/gap-list";
import { RevealBody } from "@/components/closet/reveal";
import type { ClosetView, GarmentView } from "@/lib/closet";
import { ClosetController, type ClosetDeps, type ClosetState } from "@/lib/closet-controller";
import { fetchClosetStatus } from "@/lib/closet-server";
import { ROLE_LABELS } from "@/lib/closet-types";
import { garmentNames, toCheck } from "@/lib/closet-groups";
import { POLL_MS } from "@/lib/add-clothes-controller";
import { SAVE_FAILED } from "@/lib/profile-edits";

const server = vi.hoisted(() => ({ closet: null as unknown }));
vi.mock("@clerk/nextjs/server", () => ({ auth: async () => ({ userId: "u1" }) }));
vi.mock("@clerk/nextjs", () => ({ UserButton: () => null }));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: () => {}, refresh: () => {} }),
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
  notFound: () => {
    throw new Error("not found");
  },
}));
vi.mock("@/lib/profile-server", async (original) => ({
  ...(await original<typeof import("@/lib/profile-server")>()),
  currentProfile: async () => null,
}));
vi.mock("@/lib/closet-server", async (original) => ({
  ...(await original<typeof import("@/lib/closet-server")>()),
  currentCloset: async () => server.closet,
}));

const noop = () => {};

const owner = (over: Partial<GarmentView["owner"]> = {}): GarmentView["owner"] => ({
  still_wears: { value: true, asked_on: "2026-12-26" },
  fit: { value: "good", asked_on: "2026-12-26" },
  keep_anyway: false,
  checked: true,
  ...over,
});
const unanswered = owner({ still_wears: null, fit: null });

function garment(id: string, over: Partial<GarmentView> = {}): GarmentView {
  return {
    id,
    reading: "ready",
    retake_reason: null,
    stuck: false,
    kind: { family: "jacket", type: "blazer" },
    look: {
      colors: [{ name: "grey", lab: [50, 0, 0], share: 0.9 }],
      pattern: "plain",
      details: [],
      material: null,
    },
    owner: owner(),
    has_picture: false,
    judgement: { verdict: "stay", reason: "You still wear it.", tip: null },
    created_at: "2026-12-26T00:00:00Z",
    ...over,
  };
}

const judged = (id: string, verdict: "stay" | "combine" | "upgrade" | "go", tip?: string) =>
  garment(id, {
    judgement: {
      verdict,
      reason: `reason ${id}`,
      tip: tip ? { text: tip, garment_id: null } : null,
    },
  });

const closet = (garments: GarmentView[] = [], over: Partial<ClosetView> = {}): ClosetView => ({
  garments,
  gaps: [],
  roles: {},
  keep_pictures: null,
  ...over,
});

const gap = (role: string) => ({ role, label: `Label ${role}`, text: `You have no ${role}.` });

const state = (view: ClosetView, over: Partial<ClosetState> = {}): ClosetState => ({
  closet: view,
  dialog: null,
  busy: false,
  error: null,
  notice: "",
  sends: [],
  ...over,
});

/** A controller that is never asked to do anything by a static render. */
const idle = new ClosetController(closet(), {} as ClosetDeps);

const html = (element: ReactElement) =>
  renderToStaticMarkup(element).replaceAll("&#x27;", "'").replaceAll("<!-- -->", "");
const reveal = (view: ClosetView, over: Partial<ClosetState> = {}) =>
  html(createElement(RevealBody, { state: state(view, over), controller: idle }));
const mine = (view: ClosetView, over: Partial<ClosetState> = {}) =>
  html(createElement(ClosetBody, { state: state(view, over), controller: idle }));

const labels = (out: string) => [...out.matchAll(/aria-label="([^"]+)"/g)].map((m) => m[1]);

describe("reveal", () => {
  const four = closet([
    judged("s", "stay"),
    judged("c", "combine", "Wear it with your navy jeans."),
    judged("u", "upgrade"),
    judged("g", "go"),
  ]);

  it("groups by verdict in the order Go, Upgrade, Adjust or combine, Stay, with counts", () => {
    const out = reveal(four);
    expect(out).toContain("Your closet · 4 pieces");
    const summaries = [...out.matchAll(/<summary[^>]*>(.*?)<\/summary>/g)].map((m) =>
      m[1]!.replace(/<[^>]+>/g, ""),
    );
    expect(summaries).toEqual(["Go 1", "Upgrade 1", "Adjust or combine 1", "Stay 1"]);
    const open = out.match(/<details[^>]*>/g)!.map((d) => d.includes("open"));
    expect(open).toEqual([true, false, false, false]);
  });

  it("each garment shows its reason, its tip and Keep anyway; a kept one offers Undo", () => {
    const kept = garment("k", {
      owner: owner({ keep_anyway: true }),
      judgement: { verdict: "stay", reason: "You chose to keep it.", tip: null },
    });
    const out = reveal(closet([judged("c", "combine", "Wear it with your navy jeans."), kept]));
    expect(out).toContain("reason c");
    expect(out).toContain("Wear it with your navy jeans.");
    expect(out).toContain("You chose to keep it.");
    expect(labels(out)).toContain("Keep anyway: Blazer, grey");
    expect(labels(out)).toContain("Undo keep anyway: Blazer, grey (2)");
    expect(labels(out)).not.toContain("Keep anyway: Blazer, grey (2)");
  });

  it("unanswered garments sit under Two quick questions", () => {
    const out = reveal(closet([garment("q", { owner: unanswered, judgement: null })]));
    expect(out).toContain("Two quick questions");
    expect(labels(out)).toContain("Answer: Blazer, grey");
    expect(out).not.toContain("<details");
  });

  it("lists refused and failed garments with a retake, even when marked checked", () => {
    const out = reveal(
      closet([
        garment("a", { reading: "needs_retake", retake_reason: "person", judgement: null }),
        garment("b", { reading: "failed", judgement: null }),
      ]),
    );
    expect(out).toContain("Photograph the garment on its own.");
    expect(out).toContain("We couldn't read this photo.");
    expect(labels(out)).toContain("Retake: Blazer, grey");
    expect(labels(out)).toContain("Retake: Blazer, grey (2)");
    expect(labels(out)).toContain("It's a print: Blazer, grey");
  });

  it("offers Add clothes and Answer the questions again", () => {
    const out = reveal(four);
    expect(out).toContain('href="/closet/add?from=cleanup"');
    expect(out).toContain('href="/closet/add?from=cleanup&amp;again=1"');
    expect(out).toContain("Answer the questions again");
  });

  it("says a change that moved a garment", () => {
    expect(reveal(four, { notice: "Blazer moved to Stay." })).toMatch(
      /role="status"[^>]*>Blazer moved to Stay\./,
    );
  });
});

describe("gaps", () => {
  const gaps = ["a", "b", "c", "d"].map(gap);
  const list = () => html(createElement(GapList, { gaps, disabled: false, onHide: noop }));

  it("shows three gaps, then See all", () => {
    const out = list();
    expect(out).toContain("You have no c.");
    expect(out).not.toContain("You have no d.");
    expect(out).toContain("See all");
    expect(labels(out)).toContain("I don't need this: Label a");
  });

  it("I don't need this hides a role, and My closet can bring it back", async () => {
    const view = closet([], { roles: { blazer: false, coat: true } });
    const showRole = vi.fn(async () => view);
    const c = new ClosetController(view, { api: { showRole } } as unknown as ClosetDeps);
    await c.showRole("blazer", false);
    expect(showRole).toHaveBeenCalledWith("blazer", false);
    const out = mine(view);
    expect(out).toContain("Basics to look for");
    const toggle = (label: string) => out.match(new RegExp(`<button[^>]*>${label}<`))![0];
    expect(toggle(ROLE_LABELS.blazer!)).toContain('aria-pressed="false"');
    expect(toggle(ROLE_LABELS.coat!)).toContain('aria-pressed="true"');
  });

  it("names the roles as the API does", () => {
    const source = readFileSync(
      new URL("../../../packages/api/src/coolhunter_api/domain/closet_rules.py", import.meta.url),
      "utf8",
    );
    const roles = [...source.matchAll(/_role\(\s*"([a-z_]+)",\s*"([^"]+)"/g)];
    expect(Object.fromEntries(roles.map((m) => [m[1], m[2]]))).toEqual(ROLE_LABELS);
  });
});

describe("cleanup page", () => {
  const open = () => CleanupPage();

  it("redirects to the wizard with an empty closet, and with unanswered garments", async () => {
    server.closet = closet();
    await expect(open()).rejects.toThrow("redirect /closet/add?from=cleanup");
    server.closet = closet([judged("a", "go"), garment("q", { owner: unanswered })]);
    await expect(open()).rejects.toThrow("redirect /closet/add?from=cleanup");
  });

  it("shows the reveal once everything is answered; a refused photo does not send back", async () => {
    server.closet = closet([
      judged("a", "go"),
      garment("b", { reading: "failed", owner: unanswered, judgement: null }),
    ]);
    const out = html(await open());
    expect(out).toContain("Your closet · 2 pieces");
    expect(out).toContain('href="/closet"');
    expect(out).toMatch(
      /<a [^>]*aria-current="page"[^>]*href="\/closet"|href="\/closet"[^>]*aria-current="page"/,
    );
  });

  it("is not found while the feature is off", async () => {
    server.closet = "off";
    await expect(open()).rejects.toThrow("not found");
  });

  it("a closet that cannot be loaded shows an error with a retry, not an empty closet", async () => {
    server.closet = null;
    for (const page of [open, () => MyClosetPage()]) {
      const out = html(await page());
      expect(out).toContain("We couldn't load your closet.");
      expect(out).toContain("Try again");
      expect(out).not.toContain("No clothes yet");
    }
  });
});

describe("my closet", () => {
  const view = closet([judged("a", "combine", "Wear it with your navy jeans.")], {
    keep_pictures: true,
  });

  it("offers edit, answer again, delete and turning pictures off", () => {
    const out = mine(view);
    expect(labels(out)).toEqual(
      expect.arrayContaining([
        "Edit: Blazer, grey",
        "Answer again: Blazer, grey",
        "Delete: Blazer, grey",
      ]),
    );
    expect(out).toContain("Adjust or combine");
    expect(out).toContain("reason a");
    expect(out).toContain("Turn pictures off");
    expect(out).toContain('href="/closet/add?from=closet"');
    expect(out).not.toContain('role="dialog"');
  });

  it("asks before deleting and before turning pictures off", () => {
    const remove = mine(view, { dialog: { kind: "delete", id: "a" } });
    expect(remove).toContain('role="dialog"');
    expect(remove).toContain("Delete Blazer, grey?");
    const off = mine(view, { dialog: { kind: "pictures-off" } });
    expect(off).toContain("Turn pictures off?");
    expect(off).toContain("written descriptions stay");
  });

  it("has no pictures to turn off once they are off", () => {
    expect(mine(closet(view.garments.slice(), { keep_pictures: false }))).not.toContain(
      "Turn pictures off",
    );
  });

  it("shows Try again for a garment stuck in the queue", () => {
    const stuck = garment("s", { reading: "queued", stuck: true, judgement: null });
    expect(labels(mine(closet([stuck])))).toContain("Try again: Blazer, grey");
    const fresh = garment("s", { reading: "queued", judgement: null });
    const out = mine(closet([fresh]));
    expect(out).toContain("Working on it");
    expect(labels(out)).not.toContain("Try again: Blazer, grey");
  });

  it("lists a refused garment with a retake, even when marked checked", () => {
    const refused = garment("r", { reading: "needs_retake", retake_reason: "too_alike" });
    expect(labels(mine(closet([refused])))).toContain("Retake: Blazer, grey");
  });

  it("links to the check of what was found", () => {
    const fresh = garment("f", { owner: owner({ checked: false }) });
    expect(mine(closet([fresh]))).toContain("Check what we found");
    expect(mine(view)).not.toContain("Check what we found");
  });

  it("says when there are no clothes", () => {
    expect(mine(closet())).toContain("No clothes yet");
  });

  it("shows a photo on its way, and offers to send a failed one again", () => {
    const out = mine(closet(), {
      sends: [{ id: "n", name: "Blazer, grey", status: "failed", error: "No luck." }],
    });
    expect(out).toContain("No luck.");
    expect(labels(out)).toContain("Send again: Blazer, grey");
  });
});

describe("telling garments apart", () => {
  it("numbers garments that would share a name", () => {
    const names = garmentNames([
      garment("a"),
      garment("b"),
      garment("c", {
        kind: { family: null, type: null },
        look: { ...garment("c").look, colors: [] },
      }),
    ]);
    expect([...names.values()]).toEqual(["Blazer, grey", "Blazer, grey (2)", "Garment"]);
  });

  it("counts what is waiting to be checked as the API does", () => {
    const fresh = (reading: GarmentView["reading"]) =>
      garment(reading, { reading, owner: owner({ checked: false }) });
    expect(toCheck([fresh("ready"), fresh("failed"), fresh("needs_retake"), fresh("queued")])).toBe(
      3,
    );
  });
});

describe("closet status", () => {
  const status = (fetchImpl: typeof fetch, userId: string | null = "u1") =>
    fetchClosetStatus({
      session: { userId, getToken: async () => "t" },
      apiUrl: "http://api",
      fetchImpl,
    });
  const off = { enabled: false, to_check: 0 };

  it("is read from the API", async () => {
    const fetchImpl = vi.fn(async () => Response.json({ enabled: true, to_check: 2 }));
    expect(await status(fetchImpl)).toEqual({ enabled: true, to_check: 2 });
    expect(String((fetchImpl.mock.calls[0] as unknown[])[0])).toBe("http://api/v1/closet/status");
  });

  it("is off on any failure", async () => {
    expect(await status(async () => new Response("no", { status: 500 }))).toEqual(off);
    expect(await status(async () => Response.json({ enabled: "yes" }))).toEqual(off);
    expect(
      await status(async () => {
        throw new Error("down");
      }),
    ).toEqual(off);
    expect(await status(async () => Response.json({ enabled: true, to_check: 2 }), null)).toEqual(
      off,
    );
  });
});

describe("closet controller", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  const settle = () => vi.advanceTimersByTimeAsync(0);

  function fakes(initial: ClosetView) {
    let view = initial;
    const api = {
      view: vi.fn(async () => view),
      answer: vi.fn(async () => view),
      change: vi.fn(async (id: string, change: { keep_anyway?: boolean }) => {
        view = {
          ...view,
          garments: view.garments.map((g) =>
            g.id === id
              ? {
                  ...g,
                  owner: { ...g.owner, keep_anyway: change.keep_anyway ?? false },
                  judgement: { verdict: "stay" as const, reason: "Kept.", tip: null },
                }
              : g,
          ),
        };
        return view;
      }),
      remove: vi.fn(async (id: string) => {
        view = { ...view, garments: view.garments.filter((g) => g.id !== id) };
      }),
      keepPictures: vi.fn(async () => view),
      showRole: vi.fn(async () => view),
      retake: vi.fn(async (id: string) => {
        view = { ...view, garments: view.garments.filter((g) => g.id !== id) };
        return { id: "new", upload_path: "closet-uploads/k/new" };
      }),
      queue: vi.fn(async (ids: string[]) => {
        view = {
          ...view,
          garments: [...view.garments, garment("new", { reading: "queued", judgement: null })],
        };
        return ids;
      }),
    };
    const upload = vi.fn(async () => undefined as never);
    const deps: ClosetDeps = { api, upload };
    return { api, upload, deps, c: new ClosetController(initial, deps) };
  }

  const file = { name: "a.jpg", type: "image/jpeg", size: 10 } as unknown as File;
  const refused = garment("r", { reading: "failed", judgement: null });

  it("keeps a garment and says where it went; undo turns it off again", async () => {
    const { api, c } = fakes(closet([judged("g", "go")]));
    await c.keep("g", true);
    expect(api.change).toHaveBeenCalledWith("g", { keep_anyway: true });
    expect(c.state.notice).toBe("Blazer, grey moved to Stay.");
    await c.keep("g", false);
    expect(api.change).toHaveBeenLastCalledWith("g", { keep_anyway: false });
  });

  it("deletes only once confirmed, then reads the closet again", async () => {
    const { api, c } = fakes(closet([judged("g", "go")]));
    c.open({ kind: "delete", id: "g" });
    expect(api.remove).not.toHaveBeenCalled();
    await c.confirm();
    expect(api.remove).toHaveBeenCalledWith("g");
    expect(c.state.closet.garments).toEqual([]);
    expect(c.state.dialog).toBeNull();
  });

  it("turns pictures off only once confirmed", async () => {
    const { api, c } = fakes(closet());
    c.open({ kind: "pictures-off" });
    c.close();
    await c.confirm();
    expect(api.keepPictures).not.toHaveBeenCalled();
    c.open({ kind: "pictures-off" });
    await c.confirm();
    expect(api.keepPictures).toHaveBeenCalledWith(false);
  });

  it("saves both answers for one garment", async () => {
    const { api, c } = fakes(closet([judged("g", "go")]));
    await c.answer("g", false, "poor");
    expect(api.answer).toHaveBeenCalledWith({ still_wears: { g: false }, fit: { g: "poor" } });
  });

  it("says when a change was not saved", async () => {
    const { api, c } = fakes(closet([judged("g", "go")]));
    api.change.mockRejectedValueOnce(new Error("no"));
    await c.keep("g", true);
    expect(c.state.error).toBe(SAVE_FAILED);
    expect(c.state.notice).toBe("");
    expect(c.state.busy).toBe(false);
  });

  it("retakes: a new garment, its photo uploaded, then queued", async () => {
    const { api, upload, c } = fakes(closet([refused]));
    c.retake("r", file, true);
    await settle();
    expect(api.retake).toHaveBeenCalledWith("r", true);
    expect(upload).toHaveBeenCalledWith("closet-uploads/k/new", file, expect.anything());
    expect(api.queue).toHaveBeenCalledWith(["new"]);
    expect(c.state.sends).toEqual([]);
    expect(c.state.closet.garments.map((g) => g.id)).toEqual(["new"]);
    c.dispose();
  });

  it("keeps a photo that did not go; a second failure queues it as it is", async () => {
    const { api, upload, c } = fakes(closet([refused]));
    upload.mockRejectedValue(new Error("no"));
    c.retake("r", file, false);
    await settle();
    expect(c.state.sends).toMatchObject([{ id: "new", status: "failed" }]);
    expect(api.queue).not.toHaveBeenCalled();
    c.sendAgain("new");
    await settle();
    expect(api.queue).toHaveBeenCalledWith(["new"]);
    expect(c.state.sends).toEqual([]);
    c.dispose();
  });

  it("asks for a stuck garment to be read again", async () => {
    const stuck = garment("s", { reading: "queued", stuck: true });
    const { api, c } = fakes(closet([stuck]));
    await c.tryAgain("s");
    expect(api.queue).toHaveBeenCalledWith(["s"]);
    c.dispose();
  });

  it("reads again while something is being read, and stops once disposed", async () => {
    const { api, c } = fakes(closet([garment("q", { reading: "queued", judgement: null })]));
    c.subscribe(noop);
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(api.view).toHaveBeenCalledTimes(1);
    c.dispose();
    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(api.view).toHaveBeenCalledTimes(1);
  });
});

describe("leaving and slow networks during a retake", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  const settle = () => vi.advanceTimersByTimeAsync(0);
  const file = { name: "a.jpg", type: "image/jpeg", size: 10 } as unknown as File;
  const refused = garment("r", { reading: "failed", judgement: null });
  const arrived = garment("new", { reading: "queued", judgement: null });
  const gate = () => {
    let open: (ok?: boolean) => void = () => {};
    const wait = new Promise<void>((resolve, reject) => {
      open = (ok = true) => (ok ? resolve() : reject(new Error("no")));
    });
    return { wait, open: (ok?: boolean) => open(ok) };
  };
  function fakes(initial: ClosetView = closet([refused])) {
    let view = initial;
    const api = {
      view: vi.fn(async () => view),
      retake: vi.fn<(id: string, isPrint: boolean) => Promise<{ id: string; upload_path: string }>>(
        async () => {
          view = closet(view.garments.filter((g) => g.id !== "r"));
          return { id: "new", upload_path: "closet-uploads/k/new" };
        },
      ),
      queue: vi.fn(async (ids: string[]) => {
        view = closet([...view.garments, arrived]);
        return ids;
      }),
      change: vi.fn(async () => view),
      answer: vi.fn(async () => view),
    };
    const upload = vi.fn(async () => undefined as never);
    const c = new ClosetController(initial, { api, upload } as unknown as ClosetDeps);
    return { api, upload, c };
  }

  it("leaving while the reservation is on its way still uploads and queues", async () => {
    const { api, upload, c } = fakes();
    c.retake("r", file, false);
    c.dispose();
    await settle();
    expect(upload).toHaveBeenCalledTimes(1);
    expect(api.queue).toHaveBeenCalledWith(["new"]);
  });

  it("leaving mid-upload still queues, even if the first try fails", async () => {
    const { api, upload, c } = fakes();
    const sent = gate();
    upload.mockImplementationOnce(() => sent.wait as Promise<never>);
    c.retake("r", file, false);
    await settle();
    c.dispose();
    sent.open(false);
    await settle();
    expect(upload).toHaveBeenCalledTimes(2);
    expect(api.queue).toHaveBeenCalledWith(["new"]);
  });

  it("asks before leaving a photo that failed, and tries once more if they go", async () => {
    const { api, upload, c } = fakes();
    expect(c.askToLeave("/chat")).toBe(false);
    upload.mockRejectedValue(new Error("no"));
    c.retake("r", file, false);
    await settle();
    expect(c.askToLeave("/chat")).toBe(true);
    expect(c.state.dialog).toEqual({ kind: "leave", href: "/chat" });
    const out = mine(c.state.closet, { dialog: c.state.dialog, sends: c.state.sends });
    expect(out).toContain("Leave with a photo unsent?");
    expect(out).toContain("Stay on this page");
    c.dispose();
    await settle();
    expect(api.queue).toHaveBeenCalledWith(["new"]);
  });

  it("says to stay on the page while sending", () => {
    const out = mine(closet(), {
      sends: [{ id: "n", name: "Blazer, grey", status: "sending", error: null }],
    });
    expect(out).toContain("Stay on this page");
  });

  it("holds busy until the reservation returns, after the change ahead of it", async () => {
    const { api, c } = fakes();
    const first = gate();
    api.change.mockImplementationOnce(async () => {
      await first.wait;
      return closet([refused]);
    });
    void c.change("r", { type: "coat" });
    c.retake("r", file, false);
    await settle();
    expect(api.retake).not.toHaveBeenCalled();
    const reserved = gate();
    api.retake.mockImplementationOnce(async () => {
      await reserved.wait;
      return { id: "new", upload_path: "closet-uploads/k/new" };
    });
    first.open();
    await settle();
    expect(api.retake).toHaveBeenCalled();
    expect(c.state.busy).toBe(true);
    reserved.open();
    await settle();
    expect(c.state.busy).toBe(false);
    c.dispose();
  });

  it("keeps the new photo listed until a view has its garment", async () => {
    const { api, c } = fakes();
    api.view.mockRejectedValueOnce(new Error("no")).mockRejectedValueOnce(new Error("no"));
    c.subscribe(noop);
    c.retake("r", file, false);
    await settle();
    expect(c.state.sends).toMatchObject([{ id: "new", status: "sent" }]);
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(c.state.sends).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(c.state.sends).toEqual([]);
    expect(c.state.closet.garments.map((g) => g.id)).toEqual(["new"]);
    c.dispose();
  });

  it("a dialog does not close while its change is on the way; a failed answer stays with why", async () => {
    const { api, c } = fakes(closet([judged("g", "go")]));
    const saved = gate();
    api.answer.mockImplementationOnce(async () => {
      await saved.wait;
      return closet();
    });
    c.open({ kind: "answer", id: "g" });
    const done = c.answer("g", true, "good");
    c.close();
    expect(c.state.dialog).not.toBeNull();
    saved.open(false);
    await done;
    expect(c.state.dialog).toEqual({ kind: "answer", id: "g" });
    expect(c.state.error).toBe(SAVE_FAILED);
    const out = mine(c.state.closet, { dialog: c.state.dialog, error: c.state.error });
    expect(out.match(new RegExp(SAVE_FAILED, "g"))).toHaveLength(1);
    await c.answer("g", true, "good");
    expect(c.state.dialog).toBeNull();
    expect(c.state.notice).toBe("Blazer, grey saved.");
  });

  it("an edit closes its dialog as it saves", async () => {
    const { c } = fakes(closet([judged("g", "go")]));
    c.open({ kind: "edit", id: "g" });
    const done = c.change("g", { type: "coat" });
    expect(c.state.dialog).toBeNull();
    await done;
  });
});

describe("saying what happened", () => {
  it("keeps the live regions rendered, and the notice can take focus", () => {
    for (const out of [reveal(closet()), mine(closet())]) {
      expect(out).toMatch(/<p[^>]*role="status"[^>]*tabindex="-1"[^>]*><\/p>/i);
      expect(out).toMatch(/<p[^>]*role="alert"[^>]*><\/p>/);
      expect(out).not.toContain("empty:hidden");
    }
  });

  it("says pictures cannot be turned back on here", () => {
    const out = mine(closet([], { keep_pictures: true }), { dialog: { kind: "pictures-off" } });
    expect(out).toContain("can't turn them back on here");
  });
});
