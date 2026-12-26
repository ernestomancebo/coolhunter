/**
 * The "Add clothes" wizard as a state machine, free of React: the photos being sent, the two
 * questions, the pictures question and the check of what was found. A screen subscribes and reads
 * `state`.
 *
 * `items` are the photos the questions are about: those added now, and on coming back those still
 * unanswered. A photo is "sent" once it is uploaded and then queued to be read; if queueing fails it
 * shows as failed, and a retry queues it again without a second upload. Each question is saved as
 * its step is left, so leaving midway loses no answer. After `dispose`, anything that settles late
 * changes nothing. Nothing is logged.
 */
import type { closetApi, ClosetView, GarmentChange, GarmentView, Reservation } from "./closet";
import { ProblemError } from "./profile";
import { SAVE_FAILED } from "./profile-edits";
import type { Uploader } from "./selfie-attachments";
import { checkFile } from "./study-flow";

export const UPLOAD_ROUTE = "/api/closet/upload";
export const AT_A_TIME = 40;
const UPLOADS_AT_ONCE = 4;
export const POLL_MS = 5000;

export const CANNOT_OPEN = "We couldn't open this photo.";
export const TOO_MANY = `Up to ${AT_A_TIME} photos at a time.`;
export const DAILY_LIMIT = "That's enough for today. Your closet is saved.";
export const CLOSET_FULL = "Your closet is full.";
export const SEND_FAILED = "We couldn't send this photo. Try again.";
export const QUEUE_FAILED = "We couldn't start reading your photos. Try again.";

export type Step = "upload" | "worn" | "fits" | "pictures" | "check" | "done";
export type Item = {
  id: string | null;
  file: File | null;
  preview: string | null;
  upload: "waiting" | "sending" | "sent" | "failed";
  error: string | null;
};
export type WizardState = {
  step: Step;
  direction: 1 | -1;
  items: Item[];
  worn: ReadonlySet<string>;
  poorFit: ReadonlySet<string>;
  closet: ClosetView;
  busy: boolean;
  error: string | null;
  confirmNoneWorn: boolean;
};

export type AddClothesDeps = {
  api: Pick<
    typeof closetApi,
    "view" | "reserve" | "queue" | "retake" | "answer" | "change" | "remove" | "keepPictures"
  >;
  upload: Uploader;
  createUrl?: (file: File) => string;
  revokeUrl?: (url: string) => void;
};

/** An item with what only the controller needs: a stable identity and the path reserved for it. */
type Entry = Item & { key: number; path: string | null };
type Listener = () => void;

/** The garments the two questions are asked about; a refused photo has nothing to show. */
const askable = (g: GarmentView) => g.reading === "queued" || g.reading === "ready";
const unanswered = (g: GarmentView) =>
  askable(g) && (g.owner.still_wears === null || g.owner.fit === null);

export function firstUnfinishedStep(closet: ClosetView): Step {
  const asked = closet.garments.filter(askable);
  if (asked.some((g) => g.owner.still_wears === null)) return "worn";
  if (asked.some((g) => g.owner.fit === null)) return "fits";
  if (closet.garments.every((g) => g.owner.checked)) return "upload";
  return closet.keep_pictures === null ? "pictures" : "check";
}

const toggled = (set: ReadonlySet<string>, id: string): Set<string> => {
  const next = new Set(set);
  if (!next.delete(id)) next.add(id);
  return next;
};

export class AddClothesController {
  state: WizardState;
  private readonly listeners = new Set<Listener>();
  private disposed = false;
  private keys = 0;
  private sending = 0;
  /** Requests the person has to wait for. */
  private waits = 0;
  /** Uploaded, and not yet queued to be read. */
  private readonly unqueued = new Set<string>();
  private queueing = false;
  private readonly retaking = new Set<string>();
  /** Bumped when a change is sent and when it lands, so a read begun before is dropped. */
  private writes = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private polling = false;

  constructor(
    initial: ClosetView,
    private readonly deps: AddClothesDeps,
  ) {
    const back = initial.garments.filter(unanswered);
    this.state = {
      step: firstUnfinishedStep(initial),
      direction: 1,
      items: back.map((g) => this.entry({ id: g.id, upload: "sent" })),
      worn: new Set(back.filter((g) => g.owner.still_wears?.value).map((g) => g.id)),
      poorFit: new Set(back.filter((g) => g.owner.fit?.value === "poor").map((g) => g.id)),
      closet: initial,
      busy: false,
      error: null,
      confirmNoneWorn: false,
    };
  }

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    this.schedule();
    return () => this.listeners.delete(listener);
  };

  dispose = (): void => {
    if (this.disposed) return;
    this.disposed = true;
    this.stopPolling();
    for (const item of this.state.items) this.release(item);
  };

  private set(patch: Partial<WizardState>): void {
    if (this.disposed) return;
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
    this.schedule();
  }

  private entry(item: Partial<Entry>): Entry {
    return {
      id: null,
      file: null,
      preview: null,
      upload: "waiting",
      error: null,
      path: null,
      ...item,
      key: ++this.keys,
    };
  }

  private photo(file: File): Entry {
    return this.entry({ file, preview: (this.deps.createUrl ?? URL.createObjectURL)(file) });
  }

  private release(item: Item): void {
    if (item.preview) (this.deps.revokeUrl ?? URL.revokeObjectURL)(item.preview);
  }

  private get items(): Entry[] {
    return this.state.items as Entry[];
  }

  private find(key: number): Entry | undefined {
    return this.items.find((item) => item.key === key);
  }

  private update(keys: ReadonlySet<number>, patch: Partial<Entry>): void {
    this.set({ items: this.items.map((i) => (keys.has(i.key) ? { ...i, ...patch } : i)) });
  }

  private hold(by: 1 | -1): void {
    this.waits += by;
    this.set({ busy: this.waits > 0 });
  }

  /** Deletes a garment nothing here refers to any more; the daily sweep covers a failure. */
  private discard(id: string): void {
    void this.deps.api.remove(id).catch(() => {});
  }

  add = (files: File[]): void => {
    if (this.disposed || this.state.step !== "upload") return;
    const usable = files.filter((file) => checkFile(file) === "ok");
    const room = AT_A_TIME - this.items.filter((item) => item.file).length;
    const added = usable.slice(0, room).map((file) => this.photo(file));
    const error =
      usable.length < files.length ? CANNOT_OPEN : usable.length > room ? TOO_MANY : null;
    this.set({ items: [...this.items, ...added], error });
    if (added.length) void this.reserve(added);
  };

  private async reserve(entries: Entry[]): Promise<void> {
    let reservations: Reservation[];
    try {
      reservations = await this.deps.api.reserve(entries.length);
    } catch (error) {
      if (!this.disposed) this.refused(new Set(entries.map((e) => e.key)), error);
      return;
    }
    if (this.disposed) return;
    const given = new Map(entries.map((entry, i) => [entry.key, reservations[i]]));
    for (const [key, reservation] of given) {
      if (reservation && !this.find(key)) this.discard(reservation.id);
    }
    this.set({
      items: this.items.map((item) => {
        const reservation = given.get(item.key);
        return reservation ? { ...item, id: reservation.id, path: reservation.upload_path } : item;
      }),
    });
    this.pump();
  }

  /** No reservation: at a limit the photos cannot be added at all, otherwise they can be retried. */
  private refused(keys: ReadonlySet<number>, error: unknown): void {
    const slug = error instanceof ProblemError ? error.slug : null;
    const limit =
      slug === "daily-limit-reached" ? DAILY_LIMIT : slug === "closet-full" ? CLOSET_FULL : null;
    if (!limit) return this.update(keys, { upload: "failed", error: SEND_FAILED });
    for (const item of this.items) if (keys.has(item.key)) this.release(item);
    this.set({ items: this.items.filter((item) => !keys.has(item.key)), error: limit });
    void this.queueUploaded();
  }

  private pump(): void {
    while (!this.disposed && this.sending < UPLOADS_AT_ONCE) {
      const next = this.items.find((item) => item.upload === "waiting" && item.path);
      if (!next) break;
      void this.send(next);
    }
    void this.queueUploaded();
  }

  private async send({ key, id, path, file }: Entry): Promise<void> {
    if (!id || !path || !file) return;
    this.sending++;
    this.update(new Set([key]), { upload: "sending", error: null });
    let sent = true;
    try {
      await this.deps.upload(path, file, {
        access: "private",
        handleUploadUrl: UPLOAD_ROUTE,
        contentType: file.type,
      });
    } catch {
      sent = false;
    }
    this.sending--;
    if (this.disposed) return;
    // removed while it was on the way: its garment is already being deleted
    if (this.find(key)) {
      if (sent) this.unqueued.add(id);
      this.update(
        new Set([key]),
        sent ? { upload: "sent" } : { upload: "failed", error: SEND_FAILED },
      );
    }
    this.pump();
  }

  private async queueUploaded(): Promise<void> {
    const moving = this.items.some((i) => i.upload === "waiting" || i.upload === "sending");
    if (this.disposed || this.queueing || moving || this.unqueued.size === 0) return;
    const ids = [...this.unqueued].slice(0, AT_A_TIME);
    const keys = new Set(this.items.filter((i) => i.id && ids.includes(i.id)).map((i) => i.key));
    this.queueing = true;
    this.hold(1);
    let queued = true;
    try {
      await this.deps.api.queue(ids);
    } catch {
      queued = false;
    }
    if (this.disposed) return;
    this.queueing = false;
    if (queued) {
      for (const id of ids) this.unqueued.delete(id);
      this.update(keys, { upload: "sent", error: null });
      if (this.state.error === QUEUE_FAILED) this.set({ error: null });
    } else {
      this.update(keys, { upload: "failed", error: QUEUE_FAILED });
      this.set({ error: QUEUE_FAILED });
    }
    this.hold(-1);
    if (!queued) return;
    if (this.state.step === "check") void this.refresh();
    void this.queueUploaded();
  }

  retry = (index: number): void => {
    const item = this.items[index];
    if (this.disposed || item?.upload !== "failed") return;
    this.set({ error: null });
    if (item.id && this.unqueued.has(item.id)) {
      const keys = this.items.filter((i) => i.id && this.unqueued.has(i.id)).map((i) => i.key);
      this.update(new Set(keys), { upload: "sent", error: null });
      void this.queueUploaded();
      return;
    }
    this.update(new Set([item.key]), { upload: "waiting", error: null });
    if (item.path) this.pump();
    else void this.reserve([item]);
  };

  removeItem = (index: number): void => {
    const item = this.items[index];
    // a queue call naming a deleted garment would be refused as a whole
    if (this.disposed || !item || (this.queueing && item.id && this.unqueued.has(item.id))) return;
    this.release(item);
    if (item.id) {
      this.unqueued.delete(item.id);
      this.discard(item.id);
    }
    this.set({ items: this.items.filter((i) => i.key !== item.key), error: null });
    this.pump();
  };

  private get ids(): string[] {
    return this.items.flatMap((item) => (item.id ? [item.id] : []));
  }

  toggleWorn = (id: string): void => {
    if (this.state.step !== "worn" || this.state.busy || !this.ids.includes(id)) return;
    this.set({ worn: toggled(this.state.worn, id), confirmNoneWorn: false, error: null });
  };

  allNew = (): void => {
    if (this.state.step !== "worn" || this.state.busy) return;
    this.set({ worn: new Set(this.ids), confirmNoneWorn: false, error: null });
  };

  togglePoorFit = (id: string): void => {
    if (this.state.step !== "fits" || this.state.busy || !this.ids.includes(id)) return;
    this.set({ poorFit: toggled(this.state.poorFit, id), error: null });
  };

  private go(step: Step, direction: 1 | -1 = 1): void {
    this.set({ step, direction, error: null, confirmNoneWorn: false });
  }

  /** Sends a change, takes the closet it answers with, and says whether it was saved. */
  private async save(change: () => Promise<ClosetView>): Promise<boolean> {
    this.writes++;
    this.hold(1);
    this.set({ error: null });
    try {
      const closet = await change();
      this.writes++;
      this.set({ closet });
      this.hold(-1);
      return !this.disposed;
    } catch {
      this.writes++;
      this.set({ error: SAVE_FAILED });
      this.hold(-1);
      return false;
    }
  }

  private async saveThen(change: () => Promise<ClosetView>, step: Step): Promise<void> {
    if (await this.save(change)) this.go(step);
  }

  next = (): void => {
    const { step, busy, items, closet } = this.state;
    if (this.disposed || busy || items.some((item) => item.upload !== "sent")) return;
    const ids = this.ids;
    const answers = <T>(of: (id: string) => T) => Object.fromEntries(ids.map((id) => [id, of(id)]));
    const afterFits: Step = closet.keep_pictures === null ? "pictures" : "check";
    if (step === "upload") {
      if (ids.length) this.go("worn");
    } else if (step === "worn") {
      if (!ids.length) return this.go("fits");
      if (!this.state.confirmNoneWorn && !ids.some((id) => this.state.worn.has(id))) {
        return this.set({ confirmNoneWorn: true });
      }
      const still_wears = answers((id) => this.state.worn.has(id));
      void this.saveThen(() => this.deps.api.answer({ still_wears }), "fits");
    } else if (step === "fits") {
      if (!ids.length) return this.go(afterFits);
      const fit = answers((id) => (this.state.poorFit.has(id) ? "poor" : "good"));
      void this.saveThen(() => this.deps.api.answer({ fit }), afterFits);
    } else if (step === "pictures") {
      // going on without an answer is a no
      this.choosePictures(false);
    } else if (step === "check") {
      // those still being read are left to be checked later
      const checked = closet.garments
        .filter((g) => !g.owner.checked && g.reading !== "queued")
        .map((g) => g.id);
      if (!checked.length) return this.go("done");
      void this.saveThen(() => this.deps.api.answer({ checked }), "done");
    }
  };

  choosePictures = (keep: boolean): void => {
    if (this.disposed || this.state.busy || this.state.step !== "pictures") return;
    void this.saveThen(() => this.deps.api.keepPictures(keep), "check");
  };

  back = (): void => {
    const { step, busy, confirmNoneWorn } = this.state;
    if (this.disposed || busy) return;
    if (confirmNoneWorn) return this.set({ confirmNoneWorn: false });
    if (step === "worn") this.go("upload", -1);
    else if (step === "fits") this.go("worn", -1);
    else if (step === "pictures" && this.ids.length) this.go("fits", -1);
  };

  fix = (id: string, change: GarmentChange): void => {
    if (this.disposed || this.state.step !== "check") return;
    void this.save(() => this.deps.api.change(id, change));
  };

  /** A new photo for a garment that was refused or failed; the server gives it a new id. */
  retake = (id: string, file: File, isPrint: boolean): void => {
    if (this.disposed || this.state.step !== "check" || this.retaking.has(id)) return;
    if (checkFile(file) !== "ok") return this.set({ error: CANNOT_OPEN });
    void this.replace(id, file, isPrint);
  };

  private async replace(id: string, file: File, isPrint: boolean): Promise<void> {
    this.retaking.add(id);
    this.writes++;
    this.hold(1);
    this.set({ error: null });
    try {
      const reservation = await this.deps.api.retake(id, isPrint);
      if (this.disposed) return;
      const old = this.items.find((item) => item.id === id);
      if (old) this.release(old);
      this.unqueued.delete(id);
      const entry = { ...this.photo(file), id: reservation.id, path: reservation.upload_path };
      const garments = this.state.closet.garments.filter((g) => g.id !== id);
      this.set({
        items: old ? this.items.map((i) => (i === old ? entry : i)) : [...this.items, entry],
        closet: { ...this.state.closet, garments },
      });
      this.pump();
    } catch (error) {
      const limit = error instanceof ProblemError && error.slug === "daily-limit-reached";
      this.set({ error: limit ? DAILY_LIMIT : SEND_FAILED });
    } finally {
      this.retaking.delete(id);
      this.writes++;
      this.hold(-1);
    }
  }

  /** For a garment that has waited too long to be read. */
  tryAgain = (id: string): void => {
    if (this.disposed || this.state.busy || this.state.step !== "check") return;
    void this.requeue(id);
  };

  private async requeue(id: string): Promise<void> {
    this.hold(1);
    this.set({ error: null });
    try {
      await this.deps.api.queue([id]);
      void this.refresh();
    } catch {
      this.set({ error: QUEUE_FAILED });
    }
    this.hold(-1);
  }

  private async refresh(): Promise<void> {
    const writes = this.writes;
    try {
      const closet = await this.deps.api.view();
      if (writes === this.writes) this.set({ closet });
    } catch {
      // the screen keeps what it shows, and the next poll tries again
    }
  }

  private stopPolling(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  /** Reads the closet again after a while, for as long as Check has something being read. */
  private schedule(): void {
    const wanted =
      !this.disposed &&
      this.state.step === "check" &&
      this.state.closet.garments.some((g) => g.reading === "queued");
    if (!wanted) return this.stopPolling();
    if (this.timer !== null || this.polling) return;
    this.timer = setTimeout(async () => {
      this.timer = null;
      this.polling = true;
      await this.refresh();
      this.polling = false;
      this.schedule();
    }, POLL_MS);
  }
}
