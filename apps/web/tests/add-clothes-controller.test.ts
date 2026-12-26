import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  AddClothesController,
  type AddClothesDeps,
  firstUnfinishedStep,
  hasUnsent,
  POLL_MS,
} from "@/lib/add-clothes-controller";
import type { ClosetView, GarmentView } from "@/lib/closet";
import { ProblemError } from "@/lib/profile";

function garment(id: string, over: Partial<GarmentView> = {}): GarmentView {
  return {
    id,
    reading: "queued",
    retake_reason: null,
    stuck: false,
    kind: { family: null, type: null },
    look: { colors: [], pattern: null, details: [], material: null },
    owner: { still_wears: null, fit: null, keep_anyway: false, checked: false },
    has_picture: false,
    judgement: null,
    created_at: "2026-12-26T00:00:00Z",
    ...over,
  };
}

const answered = (checked: boolean): GarmentView["owner"] => ({
  still_wears: { value: true, asked_on: "2026-12-26" },
  fit: { value: "good", asked_on: "2026-12-26" },
  keep_anyway: false,
  checked,
});

function closet(garments: GarmentView[] = [], keep: boolean | null = null): ClosetView {
  return { garments, gaps: [], roles: {}, keep_pictures: keep };
}

const photo = (name = "a", type = "image/jpeg", size = 10) =>
  ({ name, type, size }) as unknown as File;
const photos = (count: number) => Array.from({ length: count }, (_, i) => photo(`p${i + 1}`));

/** A closet server in memory, and an upload that can be held or made to fail. */
function fakes(initial: ClosetView = closet()) {
  let next = 0;
  let view = initial;
  const uploads: { path: string; name: string; done(ok?: boolean): void }[] = [];
  const revoked: string[] = [];
  const hold = { uploads: false };
  const failures = new Map<string, number>();
  const edit = (id: string, over: (g: GarmentView) => Partial<GarmentView>) => {
    view = {
      ...view,
      garments: view.garments.map((g) => (g.id === id ? { ...g, ...over(g) } : g)),
    };
  };
  const api = {
    view: vi.fn(async () => view),
    reserve: vi.fn(async (count: number) =>
      Array.from({ length: count }, () => {
        const id = `g${++next}`;
        return { id, upload_path: `closet-uploads/k/${id}` };
      }),
    ),
    queue: vi.fn(async (ids: string[]) => {
      view = { ...view, garments: [...view.garments, ...ids.map((id) => garment(id))] };
      return ids;
    }),
    retake: vi.fn(async (...[id]: [string, boolean]) => {
      view = { ...view, garments: view.garments.filter((g) => g.id !== id) };
      const fresh = `g${++next}`;
      return { id: fresh, upload_path: `closet-uploads/k/${fresh}` };
    }),
    answer: vi.fn(async (answers: Parameters<AddClothesDeps["api"]["answer"]>[0]) => {
      const on = "2026-12-26";
      for (const [id, value] of Object.entries(answers.still_wears ?? {})) {
        edit(id, (g) => ({ owner: { ...g.owner, still_wears: { value, asked_on: on } } }));
      }
      for (const [id, value] of Object.entries(answers.fit ?? {})) {
        edit(id, (g) => ({ owner: { ...g.owner, fit: { value, asked_on: on } } }));
      }
      for (const id of answers.checked ?? []) {
        edit(id, (g) => ({ owner: { ...g.owner, checked: true } }));
      }
      return view;
    }),
    change: vi.fn(async (id: string, change: { type?: string }) => {
      edit(id, () => ({ kind: { family: "shirt", type: change.type ?? null } }));
      return view;
    }),
    remove: vi.fn<(id: string) => Promise<void>>(async () => {}),
    keepPictures: vi.fn(async (keep: boolean) => {
      view = { ...view, keep_pictures: keep };
      return view;
    }),
  };
  const upload = vi.fn(
    (path: string, file: File) =>
      new Promise<never>((resolve, reject) => {
        const done = (ok = true) => (ok ? resolve(undefined as never) : reject(new Error("no")));
        uploads.push({ path, name: file.name, done });
        if (hold.uploads) return;
        const left = failures.get(file.name) ?? 0;
        if (left > 0) failures.set(file.name, left - 1);
        queueMicrotask(() => done(left === 0));
      }),
  );
  let urls = 0;
  const deps: AddClothesDeps = {
    api,
    upload,
    createUrl: () => `blob:${++urls}`,
    revokeUrl: (url) => void revoked.push(url),
  };
  return { deps, api, upload, uploads, revoked, hold, failures, edit };
}

const settle = () => vi.advanceTimersByTimeAsync(0);

/** A controller with `count` photos sent and queued, standing on the given step. */
async function at(step: "worn" | "fits" | "pictures" | "check", count = 2, view = closet()) {
  const f = fakes(view);
  const c = new AddClothesController(view, f.deps);
  c.add(photos(count));
  await settle();
  c.next();
  if (step === "worn") return { f, c };
  c.allNew();
  c.next();
  await settle();
  if (step === "fits") return { f, c };
  c.next();
  await settle();
  if (step === "pictures") return { f, c };
  c.choosePictures(true);
  await settle();
  return { f, c };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("uploading", () => {
  it("reserves, uploads four at a time, and queues each one as it lands", async () => {
    const f = fakes();
    f.hold.uploads = true;
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(6));
    await settle();
    expect(f.api.reserve).toHaveBeenCalledWith(6);
    expect(f.uploads).toHaveLength(4);
    expect(c.state.items.map((i) => i.upload)).toEqual([
      "sending",
      "sending",
      "sending",
      "sending",
      "waiting",
      "waiting",
    ]);
    expect(f.upload.mock.calls[0]).toEqual([
      "closet-uploads/k/g1",
      expect.anything(),
      { access: "private", handleUploadUrl: "/api/closet/upload", contentType: "image/jpeg" },
    ]);
    f.uploads[0]?.done();
    await settle();
    expect(f.api.queue).toHaveBeenCalledExactlyOnceWith(["g1"]);
    expect(c.state.items[0]?.upload).toBe("sent");
    expect(f.uploads).toHaveLength(5);
    expect(c.state.busy).toBe(false);
    for (const u of f.uploads.slice(1)) u.done();
    await settle();
    f.uploads[5]?.done();
    await settle();
    expect(f.api.queue.mock.calls.flatMap(([ids]) => ids)).toEqual([
      "g1",
      "g2",
      "g3",
      "g4",
      "g5",
      "g6",
    ]);
    expect(c.state.items.every((i) => i.upload === "sent")).toBe(true);
  });

  it("one failed upload leaves the others going and offers retry", async () => {
    const f = fakes();
    f.failures.set("p7", 2);
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(24));
    await settle();
    expect(c.state.items[6]).toMatchObject({ upload: "failed", error: expect.any(String) });
    expect(c.state.items.filter((i) => i.upload === "sent")).toHaveLength(23);
    const queued = f.api.queue.mock.calls.flatMap(([ids]) => ids);
    expect(queued).toHaveLength(23);
    expect(queued).not.toContain("g7");
    // the same path once more, and when that fails too, a new reservation
    c.retry(6);
    await settle();
    expect(c.state.items[6]).toMatchObject({ id: "g25", upload: "sent", error: null });
    expect(f.uploads.slice(24).map((u) => u.path)).toEqual([
      "closet-uploads/k/g7",
      "closet-uploads/k/g25",
    ]);
    expect(f.api.remove).toHaveBeenCalledExactlyOnceWith("g7");
    expect(f.api.reserve).toHaveBeenLastCalledWith(1);
    expect(f.api.queue).toHaveBeenLastCalledWith(["g25"]);
  });

  it.each([
    ["daily-limit-reached", "That's enough for today. Your closet is saved."],
    ["closet-full", "Your closet is full."],
  ])("a refused second reservation (%s) keeps the photo and its path", async (slug, words) => {
    const f = fakes();
    f.failures.set("p1", 2);
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(1));
    await settle();
    f.api.reserve.mockRejectedValueOnce(new ProblemError(slug, 409));
    c.retry(0);
    await settle();
    expect(c.state.items).toEqual([expect.objectContaining({ id: "g1", upload: "failed" })]);
    expect(c.state.error).toBe(words);
    expect(f.api.remove).not.toHaveBeenCalled();
    expect(f.revoked).toEqual([]);
    c.retry(0);
    await settle();
    expect(c.state.items[0]).toMatchObject({ id: "g1", upload: "sent" });
    expect(f.uploads.at(-1)?.path).toBe("closet-uploads/k/g1");
  });

  it("a retake that fails twice is queued under its own id, keeping the answers", async () => {
    const { f, c } = await at("check", 1);
    f.edit("g1", () => ({ reading: "needs_retake", retake_reason: "person" }));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    f.failures.set("again", 2);
    c.retake("g1", photo("again"), false);
    await settle();
    expect(c.state.items[0]).toMatchObject({ id: "g2", upload: "failed" });
    c.retry(0);
    await settle();
    expect(c.state.items[0]).toMatchObject({ id: "g2", upload: "sent" });
    expect(f.api.queue).toHaveBeenLastCalledWith(["g2"]);
    expect(f.api.remove).not.toHaveBeenCalled();
    expect(f.api.reserve).toHaveBeenCalledOnce();
  });

  it("nothing reads sent until the queue call has succeeded, on retry too", async () => {
    const f = fakes();
    let answer: (ok: boolean) => void = () => {};
    f.api.queue.mockImplementation(
      (ids: string[]) =>
        new Promise((resolve, reject) => {
          answer = (ok) => (ok ? resolve(ids) : reject(new Error("no")));
        }),
    );
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(2));
    await settle();
    const states = () => c.state.items.map((i) => i.upload);
    expect(f.api.queue).toHaveBeenCalledOnce();
    expect(states()).toEqual(["sending", "sending"]);
    answer(false);
    await settle();
    c.retry(0);
    await settle();
    expect(states()).toEqual(["sending", "sending"]);
    answer(true);
    await settle();
    expect(states()).toEqual(["sent", "sent"]);
  });

  it("queues the uploaded photos when a later reservation fails", async () => {
    const f = fakes();
    f.hold.uploads = true;
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(1));
    await settle();
    let fail: (error: Error) => void = () => {};
    f.api.reserve.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
    c.add(photos(1));
    f.uploads[0]?.done();
    await settle();
    expect(f.api.queue).toHaveBeenCalledExactlyOnceWith(["g1"]);
    fail(new Error("offline"));
    await settle();
    expect(f.api.queue).toHaveBeenCalledExactlyOnceWith(["g1"]);
    expect(c.state.items.map((i) => i.upload)).toEqual(["sent", "failed"]);
  });

  it("a failed queue call keeps the photos and Try again queues without uploading again", async () => {
    const f = fakes();
    f.api.queue.mockRejectedValueOnce(new ProblemError("unknown", 404));
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(3));
    await settle();
    expect(c.state.items.map((i) => i.upload)).toEqual(["failed", "failed", "failed"]);
    expect(c.state.items[0]?.error).toContain("Try again");
    c.next();
    expect(c.state.step).toBe("upload");
    c.retry(1);
    await settle();
    expect(c.state.items.map((i) => i.upload)).toEqual(["sent", "sent", "sent"]);
    expect(c.state.error).toBeNull();
    expect(f.upload).toHaveBeenCalledTimes(3);
    expect(f.api.remove).not.toHaveBeenCalled();
  });

  it("next is possible once every photo is sent or removed", async () => {
    const f = fakes();
    f.failures.set("p2", 1);
    const c = new AddClothesController(closet(), f.deps);
    c.next();
    expect(c.state.step).toBe("upload");
    c.add(photos(3));
    c.next();
    expect(c.state.step).toBe("upload");
    await settle();
    c.next();
    expect(c.state.step).toBe("upload");
    c.removeItem(1);
    c.next();
    expect(c.state).toMatchObject({ step: "worn", direction: 1 });
    c.back();
    expect(c.state).toMatchObject({ step: "upload", direction: -1 });
  });

  it("removing a failed photo deletes its reservation", async () => {
    const f = fakes();
    f.failures.set("p1", 1);
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(2));
    await settle();
    c.removeItem(0);
    expect(f.api.remove).toHaveBeenCalledExactlyOnceWith("g1");
    expect(c.state.items.map((i) => i.id)).toEqual(["g2"]);
    expect(f.revoked).toEqual(["blob:1"]);
  });

  it("a photo removed while its reservation is on the way is not uploaded", async () => {
    const f = fakes();
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(2));
    c.removeItem(0);
    await settle();
    expect(f.api.remove).toHaveBeenCalledExactlyOnceWith("g1");
    expect(f.upload).toHaveBeenCalledOnce();
  });

  it("refuses a 41st photo, a non-image and a file over 10 MB with the spec's words", async () => {
    const f = fakes();
    const c = new AddClothesController(closet(), f.deps);
    c.add([photo("n", "text/plain")]);
    expect(c.state.error).toBe("We couldn't open this photo.");
    c.add([photo("big", "image/jpeg", 10 * 1024 * 1024 + 1)]);
    expect(c.state.error).toBe("We couldn't open this photo.");
    expect(c.state.items).toHaveLength(0);
    expect(f.api.reserve).not.toHaveBeenCalled();
    c.add(photos(41));
    expect(c.state.items).toHaveLength(40);
    expect(c.state.error).toBe("Up to 40 photos at a time.");
    await settle();
    expect(f.api.reserve).toHaveBeenCalledExactlyOnceWith(40);
  });

  it("daily limit shows: That's enough for today. Your closet is saved.", async () => {
    const f = fakes();
    f.api.reserve.mockRejectedValueOnce(new ProblemError("daily-limit-reached", 409));
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(2));
    await settle();
    expect(c.state.error).toBe("That's enough for today. Your closet is saved.");
    expect(c.state.items).toHaveLength(0);
    expect(f.revoked).toHaveLength(2);
  });

  it("retry reserves every photo that has no reservation", async () => {
    const f = fakes();
    f.api.reserve.mockRejectedValueOnce(new Error("offline"));
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(2));
    await settle();
    expect(c.state.items[0]).toMatchObject({ id: null, upload: "failed" });
    c.retry(0);
    await settle();
    expect(c.state.items.map((i) => i.upload)).toEqual(["sent", "sent"]);
    expect(f.api.reserve).toHaveBeenLastCalledWith(2);
  });

  it("sends those that land during a queue call together in the next one", async () => {
    const f = fakes();
    f.hold.uploads = true;
    const queue = f.api.queue.getMockImplementation()!;
    let land = () => {};
    f.api.queue.mockImplementationOnce(async (ids) => {
      await new Promise<void>((resolve) => (land = resolve));
      return queue(ids);
    });
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(3));
    await settle();
    for (const u of f.uploads) u.done();
    await settle();
    expect(f.api.queue).toHaveBeenCalledOnce();
    land();
    await settle();
    expect(f.api.queue.mock.calls.map(([ids]) => ids)).toEqual([["g1"], ["g2", "g3"]]);
  });

  it("a photo removed while its queue call is on the way is deleted after it", async () => {
    const f = fakes();
    let land = () => {};
    f.api.queue.mockImplementationOnce(async (ids) => {
      await new Promise<void>((resolve) => (land = resolve));
      return ids;
    });
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(1));
    await settle();
    c.removeItem(0);
    await settle();
    expect(c.state.items).toEqual([]);
    expect(f.api.remove).not.toHaveBeenCalled();
    land();
    await settle();
    expect(f.api.remove).toHaveBeenCalledExactlyOnceWith("g1");
  });
});

const queuedIds = (f: ReturnType<typeof fakes>) => f.api.queue.mock.calls.flatMap(([ids]) => ids);

describe("leaving", () => {
  it("releases previews, starts no upload, and queues what was already on the way", async () => {
    const f = fakes();
    f.hold.uploads = true;
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(6));
    await settle();
    const before = c.state;
    c.dispose();
    expect(f.revoked).toHaveLength(6);
    for (const u of f.uploads) u.done();
    await settle();
    expect(c.state).toBe(before);
    expect(f.uploads).toHaveLength(4);
    expect(queuedIds(f)).toEqual(["g1", "g2", "g3", "g4"]);
  });

  it("queues photos that landed during a queue call still on the way", async () => {
    const f = fakes();
    let land = () => {};
    f.api.queue.mockImplementationOnce(async (ids) => {
      await new Promise<void>((resolve) => (land = resolve));
      return ids;
    });
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(3));
    await settle();
    c.dispose();
    land();
    await settle();
    expect(queuedIds(f)).toEqual(["g1", "g2", "g3"]);
  });

  it("tries a failed queue call once more on the way out", async () => {
    const f = fakes();
    f.api.queue.mockRejectedValueOnce(new Error("no"));
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(1));
    await settle();
    expect(c.state.items[0]?.upload).toBe("failed");
    c.dispose();
    await settle();
    expect(f.api.queue).toHaveBeenCalledTimes(2);
    expect(f.api.queue).toHaveBeenLastCalledWith(["g1"]);
  });

  it("tries once more a queue call that fails after leaving, and stops there", async () => {
    const f = fakes();
    f.hold.uploads = true;
    f.api.queue.mockRejectedValue(new Error("no"));
    const c = new AddClothesController(closet(), f.deps);
    c.add(photos(1));
    await settle();
    c.dispose();
    f.uploads[0]?.done();
    await settle();
    expect(f.api.queue.mock.calls).toEqual([[["g1"]], [["g1"]]]);
  });

  /** On Check with one refused photo, uploads held. */
  async function refusedOne() {
    const view = closet([garment("old", { reading: "failed", owner: answered(false) })], true);
    const f = fakes(view);
    f.hold.uploads = true;
    const c = new AddClothesController(view, f.deps);
    return { f, c };
  }

  it("left while the retake is asked for, still uploads and queues the new photo", async () => {
    const { f, c } = await refusedOne();
    const retake = f.api.retake.getMockImplementation()!;
    let give = () => {};
    f.api.retake.mockImplementationOnce(async (...args) => {
      await new Promise<void>((resolve) => (give = resolve));
      return retake(...args);
    });
    c.retake("old", photo("new"), false);
    await settle();
    c.dispose();
    give();
    await settle();
    expect(f.uploads.map((u) => u.path)).toEqual(["closet-uploads/k/g1"]);
    f.uploads[0]?.done();
    await settle();
    expect(queuedIds(f)).toEqual(["g1"]);
  });

  it.each([
    ["once", [false, true]],
    ["twice, queued as it is", [false, false]],
  ])("a retake upload failing %s after leaving keeps to its path", async (_, results) => {
    const { f, c } = await refusedOne();
    c.retake("old", photo("new"), false);
    await settle();
    c.dispose();
    for (const [i, ok] of results.entries()) {
      f.uploads[i]?.done(ok);
      await settle();
    }
    expect(f.uploads.map((u) => u.path)).toEqual(["closet-uploads/k/g1", "closet-uploads/k/g1"]);
    expect(queuedIds(f)).toEqual(["g1"]);
    expect(f.api.reserve).not.toHaveBeenCalled();
  });

  it("sends a failed retake again on the way out", async () => {
    const { f, c } = await refusedOne();
    c.retake("old", photo("new"), false);
    await settle();
    f.uploads[0]?.done(false);
    await settle();
    c.dispose();
    await settle();
    f.uploads[1]?.done();
    await settle();
    expect(f.uploads).toHaveLength(2);
    expect(queuedIds(f)).toEqual(["g1"]);
  });

  it("uploads a retake that was still waiting for its turn", async () => {
    const { f, c } = await refusedOne();
    c.addMore();
    c.add(photos(4));
    await settle();
    c.back();
    c.retake("old", photo("new"), false);
    await settle();
    expect(f.uploads).toHaveLength(4);
    c.dispose();
    await settle();
    expect(f.uploads.map((u) => u.name)).toContain("new");
    f.uploads[4]?.done();
    await settle();
    expect(queuedIds(f)).toEqual(["g5"]);
  });

  it("says a retake is on its way until its photo is listed", async () => {
    const { c } = await refusedOne();
    expect(hasUnsent(c.state)).toBe(false);
    c.retake("old", photo("new"), false);
    expect(hasUnsent(c.state)).toBe(true);
    await settle();
    expect(c.state.retaking).toBe(false);
    expect(hasUnsent(c.state)).toBe(true);
  });
});

describe("the questions", () => {
  it("continuing with nothing worn asks first", async () => {
    const { f, c } = await at("worn");
    c.next();
    expect(c.state).toMatchObject({ step: "worn", confirmNoneWorn: true });
    expect(f.api.answer).not.toHaveBeenCalled();
    c.back();
    expect(c.state).toMatchObject({ step: "worn", confirmNoneWorn: false });
    c.next();
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenCalledExactlyOnceWith({
      still_wears: { g1: false, g2: false },
    });
    expect(c.state).toMatchObject({ step: "fits", confirmNoneWorn: false });
  });

  it("allNew marks every new garment worn", async () => {
    const { f, c } = await at("worn", 3);
    c.allNew();
    expect([...c.state.worn]).toEqual(["g1", "g2", "g3"]);
    c.toggleWorn("g2");
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenCalledWith({
      still_wears: { g1: true, g2: false, g3: true },
    });
  });

  it("untouched garments are saved as a good fit", async () => {
    const { f, c } = await at("fits", 3);
    c.togglePoorFit("g2");
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenLastCalledWith({
      fit: { g1: "good", g2: "poor", g3: "good" },
    });
    expect(c.state.step).toBe("pictures");
  });

  it("a failed save stays on the step and keeps the picks", async () => {
    const { f, c } = await at("worn");
    f.api.answer.mockRejectedValueOnce(new Error("offline"));
    c.allNew();
    c.next();
    await settle();
    expect(c.state).toMatchObject({ step: "worn", busy: false, error: expect.any(String) });
    expect(c.state.worn.size).toBe(2);
  });

  it("asks only about garments without answers", async () => {
    const view = closet([garment("old", { reading: "ready", owner: answered(true) })], true);
    const { f, c } = await at("fits", 2, view);
    expect(c.state.items.map((i) => i.id)).toEqual(["g1", "g2"]);
    expect(f.api.answer).toHaveBeenCalledWith({ still_wears: { g1: true, g2: true } });
  });

  it("the pictures question is saved as answered, and skipping it means no", async () => {
    const yes = await at("pictures");
    yes.c.choosePictures(true);
    await settle();
    expect(yes.f.api.keepPictures).toHaveBeenCalledExactlyOnceWith(true);
    expect(yes.c.state.step).toBe("check");

    const skipped = await at("pictures");
    expect(skipped.f.api.keepPictures).not.toHaveBeenCalled();
    skipped.c.next();
    await settle();
    expect(skipped.f.api.keepPictures).toHaveBeenCalledExactlyOnceWith(false);
    expect(skipped.c.state.step).toBe("check");
  });

  it("skips Pictures once it was answered", async () => {
    const { f, c } = await at("fits", 2, closet([], false));
    c.next();
    await settle();
    expect(c.state.step).toBe("check");
    expect(f.api.keepPictures).not.toHaveBeenCalled();
    c.back();
    expect(c.state.step).toBe("check");
  });
});

describe("checking", () => {
  it("polls the closet every 5 seconds on Check while something is queued, and stops after dispose", async () => {
    const { f, c } = await at("check");
    const unsubscribe = c.subscribe(() => {});
    f.api.view.mockClear();
    await vi.advanceTimersByTimeAsync(POLL_MS - 1);
    expect(f.api.view).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(f.api.view).toHaveBeenCalledTimes(1);
    f.api.view.mockRejectedValueOnce(new Error("offline"));
    await vi.advanceTimersByTimeAsync(POLL_MS * 2);
    expect(f.api.view).toHaveBeenCalledTimes(3);
    c.dispose();
    unsubscribe();
    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(f.api.view).toHaveBeenCalledTimes(3);
  });

  it("stops polling once nothing is queued", async () => {
    const { f, c } = await at("check");
    f.edit("g1", () => ({ reading: "ready" }));
    f.edit("g2", () => ({ reading: "failed" }));
    f.api.view.mockClear();
    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(f.api.view).toHaveBeenCalledTimes(1);
    expect(c.state.closet.garments.map((g) => g.reading)).toEqual(["ready", "failed"]);
  });

  it("a poll that started before a fix does not undo it", async () => {
    const { f, c } = await at("check");
    const stale = c.state.closet;
    let release: (view: ClosetView) => void = () => {};
    f.api.view.mockImplementationOnce(() => new Promise((resolve) => (release = resolve)));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    c.fix("g1", { type: "shirt" });
    await settle();
    release(stale);
    await settle();
    expect(c.state.closet.garments[0]?.kind.type).toBe("shirt");
  });

  it("sends changes one at a time, so answers land in order", async () => {
    const { f, c } = await at("check");
    const change = f.api.change.getMockImplementation()!;
    let release = () => {};
    f.api.change.mockImplementationOnce(async (id, what) => {
      const view = await change(id, what);
      await new Promise<void>((resolve) => (release = resolve));
      return view;
    });
    c.fix("g1", { type: "shirt" });
    c.fix("g2", { type: "polo" });
    await settle();
    expect(f.api.change).toHaveBeenCalledOnce();
    expect(c.state.busy).toBe(true);
    release();
    await settle();
    expect(c.state.busy).toBe(false);
    expect(c.state.closet.garments.map((g) => g.kind.type)).toEqual(["shirt", "polo"]);
  });

  it("keeps polling until a retaken garment shows up", async () => {
    const { f, c } = await at("check", 1);
    c.subscribe(() => {});
    f.edit("g1", () => ({ reading: "failed" }));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    f.api.view.mockRejectedValueOnce(new Error("offline"));
    c.retake("g1", photo("again"), false);
    await settle();
    expect(c.state.closet.garments).toEqual([]);
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(c.state.closet.garments.map((g) => g.id)).toEqual(["g2"]);
  });

  it("a read begun before the queue call landed is dropped", async () => {
    const { f, c } = await at("check", 2);
    f.edit("g1", () => ({ reading: "failed" }));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    const queue = f.api.queue.getMockImplementation()!;
    let land = () => {};
    f.api.queue.mockImplementationOnce(async (ids) => {
      await new Promise<void>((resolve) => (land = resolve));
      return queue(ids);
    });
    c.retake("g1", photo("again"), false);
    await settle();
    let release: (view: ClosetView) => void = () => {};
    f.api.view.mockImplementationOnce(() => new Promise((resolve) => (release = resolve)));
    const before = c.state.closet;
    await vi.advanceTimersByTimeAsync(POLL_MS);
    land();
    await settle();
    release(before);
    await settle();
    expect(c.state.closet.garments.map((g) => g.id)).toContain("g3");
  });

  it("reads the closet again after a retake that failed", async () => {
    const { f, c } = await at("check", 1);
    f.api.retake.mockRejectedValueOnce(new Error("lost"));
    f.api.view.mockClear();
    c.retake("g1", photo("again"), false);
    await settle();
    expect(c.state.error).not.toBeNull();
    expect(f.api.view).toHaveBeenCalledOnce();
  });

  it("goes on with the ready ones, leaving queued ones to check later", async () => {
    const { f, c } = await at("check", 3);
    f.edit("g1", () => ({ reading: "ready" }));
    f.edit("g2", () => ({ reading: "needs_retake", retake_reason: "person" }));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenLastCalledWith({ checked: ["g1", "g2"] });
    expect(c.state.step).toBe("done");
    f.api.view.mockClear();
    await vi.advanceTimersByTimeAsync(POLL_MS * 2);
    expect(f.api.view).not.toHaveBeenCalled();
  });

  it("back from Pictures goes nowhere when there is nothing to ask about", () => {
    const view = closet([garment("a", { reading: "ready", owner: answered(false) })]);
    const c = new AddClothesController(view, fakes(view).deps);
    expect(c.state.step).toBe("pictures");
    c.back();
    expect(c.state.step).toBe("pictures");
  });

  it("retake uploads the new photo to the new reservation and queues it", async () => {
    const { f, c } = await at("check", 1);
    f.edit("g1", () => ({ reading: "needs_retake", retake_reason: "person" }));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    c.retake("g1", photo("again"), true);
    await settle();
    expect(f.api.retake).toHaveBeenCalledExactlyOnceWith("g1", true);
    expect(c.state.items.map((i) => [i.id, i.upload])).toEqual([["g2", "sent"]]);
    expect(f.api.queue).toHaveBeenLastCalledWith(["g2"]);
    expect(c.state.closet.garments.map((g) => [g.id, g.reading])).toEqual([["g2", "queued"]]);
    expect(f.revoked).toEqual(["blob:1"]);
  });

  it("refuses an unusable retake photo without spending a reservation", async () => {
    const { f, c } = await at("check", 1);
    c.retake("g1", photo("n", "text/plain"), false);
    expect(c.state.error).toBe("We couldn't open this photo.");
    expect(f.api.retake).not.toHaveBeenCalled();
  });

  it("Try again sends a stuck garment to be read again", async () => {
    const view = closet(
      [
        garment("s", { stuck: true, owner: answered(false) }),
        garment("r", { reading: "ready", owner: answered(false) }),
      ],
      false,
    );
    const f = fakes(view);
    const c = new AddClothesController(view, f.deps);
    expect(c.state.step).toBe("check");
    c.tryAgain("s");
    await settle();
    expect(f.api.queue).toHaveBeenCalledExactlyOnceWith(["s"]);
  });
});

describe("coming back", () => {
  const owner = (still: boolean | null, fit: boolean, checked = false): GarmentView["owner"] => ({
    still_wears: still === null ? null : { value: still, asked_on: "2026-12-26" },
    fit: fit ? { value: "good", asked_on: "2026-12-26" } : null,
    keep_anyway: false,
    checked,
  });

  it("resumes at the first step with missing answers", () => {
    const one = (o: GarmentView["owner"], keep: boolean | null = null) =>
      firstUnfinishedStep(closet([garment("a", { reading: "ready", owner: o })], keep));
    expect(firstUnfinishedStep(closet())).toBe("upload");
    expect(one(owner(null, false))).toBe("worn");
    expect(one(owner(true, false))).toBe("fits");
    expect(one(owner(true, true))).toBe("pictures");
    expect(one(owner(true, true), false)).toBe("check");
    expect(one(owner(true, true, true), true)).toBe("upload");
    // answered and still being read: nothing to do yet, so more can be added
    const unread = closet([garment("a", { owner: answered(false) })]);
    expect(firstUnfinishedStep(unread)).toBe("upload");
  });

  it("opens Check, or first the pictures question, for a stuck garment", () => {
    const stuck = (keep: boolean | null, checked = false) =>
      firstUnfinishedStep(closet([garment("a", { stuck: true, owner: answered(checked) })], keep));
    expect(stuck(false)).toBe("check");
    expect(stuck(null)).toBe("pictures");
    expect(stuck(false, true)).toBe("upload");
    // one that is merely queued still lets more be added
    const queued = closet([garment("a", { owner: answered(false) })], false);
    expect(firstUnfinishedStep(queued)).toBe("upload");
  });

  it("closes the none-worn question before saving, so a failure can be seen", async () => {
    const view = closet([garment("a", { reading: "ready" })]);
    const f = fakes(view);
    f.api.answer.mockRejectedValueOnce(new Error("down"));
    const c = new AddClothesController(view, f.deps);
    c.next();
    expect(c.state.confirmNoneWorn).toBe(true);
    c.next();
    expect(c.state.confirmNoneWorn).toBe(false);
    await settle();
    expect(c.state).toMatchObject({ step: "worn", confirmNoneWorn: false });
    expect(c.state.error).not.toBeNull();
  });

  it("asks nothing about a photo that has to be retaken", () => {
    const view = closet([garment("a", { reading: "needs_retake" })], true);
    expect(firstUnfinishedStep(view)).toBe("check");
  });

  it("brings the unanswered garments back with their earlier answers", async () => {
    const view = closet([
      garment("done", { reading: "ready", owner: answered(true) }),
      garment("half", { reading: "ready", owner: owner(true, false) }),
      garment("new", { reading: "ready" }),
    ]);
    const f = fakes(view);
    const c = new AddClothesController(view, f.deps);
    expect(c.state.step).toBe("worn");
    expect(c.state.items).toEqual(
      ["half", "new"].map((id) =>
        expect.objectContaining({ id, file: null, preview: null, upload: "sent" }),
      ),
    );
    expect([...c.state.worn]).toEqual(["half"]);
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenCalledWith({ still_wears: { half: true, new: false } });
  });
});

describe("adding more from Check", () => {
  it("goes back to Upload and asks only about the new photos", async () => {
    const { f, c } = await at("check");
    c.addMore();
    expect(c.state.step).toBe("upload");
    expect(c.state.more).toBe(true);
    expect(c.state.items).toEqual([]);
    expect(f.revoked).toHaveLength(2);
    expect(f.api.remove).not.toHaveBeenCalled();
    c.add(photos(1));
    await settle();
    c.next();
    c.allNew();
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenLastCalledWith({ still_wears: { g3: true } });
  });

  it("back returns to Check without adding anything", async () => {
    const { c } = await at("check");
    c.addMore();
    c.back();
    expect(c.state.step).toBe("check");
  });

  it("keeps a photo that did not go, and does not ask a retake what it already answered", async () => {
    const refused = garment("old", { reading: "failed", owner: answered(false) });
    const f = fakes(closet([refused], true));
    const c = new AddClothesController(closet([refused], true), f.deps);
    expect(c.state.step).toBe("check");
    f.failures.set("new", 1);
    c.retake("old", photo("new"), false);
    await settle();
    c.addMore();
    expect(c.state.items).toHaveLength(1);
    c.retry(0);
    await settle();
    c.add(photos(1));
    await settle();
    c.next();
    c.allNew();
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenLastCalledWith({ still_wears: { g2: true } });
  });
});

describe("answering the questions again", () => {
  const view = closet(
    [
      garment("a", { reading: "ready", owner: answered(true) }),
      garment("b", { reading: "ready", owner: answered(true) }),
      garment("c", { reading: "failed", owner: answered(true) }),
    ],
    true,
  );

  it("asks about every readable garment, from what was said, and is then done", async () => {
    const f = fakes(view);
    const c = new AddClothesController(view, f.deps, { again: true });
    expect(c.state.step).toBe("worn");
    expect(c.state.items.map((i) => i.id)).toEqual(["a", "b"]);
    expect([...c.state.worn]).toEqual(["a", "b"]);
    c.toggleWorn("b");
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenLastCalledWith({ still_wears: { a: true, b: false } });
    c.togglePoorFit("a");
    c.next();
    await settle();
    expect(f.api.answer).toHaveBeenLastCalledWith({ fit: { a: "poor", b: "good" } });
    expect(c.state.step).toBe("done");
  });

  it("has no upload to go back to", () => {
    const c = new AddClothesController(view, fakes(view).deps, { again: true });
    c.back();
    expect(c.state.step).toBe("worn");
  });
});

describe("only a retake left after adding more", () => {
  it("Next goes on to Check instead of doing nothing", async () => {
    const refused = garment("old", { reading: "failed", owner: answered(false) });
    const f = fakes(closet([refused], true));
    const c = new AddClothesController(closet([refused], true), f.deps);
    f.failures.set("new", 1);
    c.retake("old", photo("new"), false);
    await settle();
    c.addMore();
    c.retry(0);
    await settle();
    c.next();
    expect(c.state.step).toBe("check");
  });
});
