/**
 * The "Add clothes" wizard as a state machine, free of React: the photos being sent, the two
 * questions, the pictures question and the check of what was found. A screen subscribes and reads
 * `state`.
 *
 * `items` are the photos the questions are about: those added now, and on coming back those still
 * unanswered. A photo is "sending" until it is uploaded and queued to be read, and only then "sent".
 * Each is queued as soon as it lands, those landing during a queue call going together in the next.
 * If queueing fails they show as failed, and a retry queues them again without a second upload. An
 * upload that fails twice on one path gets a new reservation; a retake is queued as it is instead, so
 * the answers it carries are kept. Each question is saved as its step is left, so leaving midway loses
 * no answer. "Add more clothes" goes from Check back to Upload, and drops what is already answered so
 * it is not asked twice. With `again`, every readable garment is asked about once more, starting from
 * what was said. Changes go to the server one at a time.
 *
 * After `dispose` the state no longer changes and no new photo is started. Uploads already on the way
 * are still queued when they land, and a queue call that failed is tried once more. A retake is seen
 * through whatever happens, its old garment being gone already. Nothing is logged.
 */
import type { closetApi, ClosetView, GarmentChange, GarmentView, Reservation } from "./closet";
import { answered, askable, unanswered } from "./closet-groups";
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
  /** A retake of a garment already answered: it is not asked about. */
  carried?: boolean;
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
  /** A retake's reservation is being asked for, and its photo is not listed yet. */
  retaking: boolean;
  /** Upload was reached from Check, to add more. */
  more: boolean;
  again: boolean;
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

/**
 * An item with what only the controller needs: a stable identity, the path reserved for it, how
 * often the upload to that path failed, and whether it replaces a garment.
 */
type Entry = Item & { key: number; path: string | null; failures: number; retake: boolean };
/** What it takes to get a photo to the reader without the screen. */
type Parcel = { id: string; path: string; file: File; failures: number };
type Listener = () => void;

export function firstUnfinishedStep(closet: ClosetView): Step {
  const asked = closet.garments.filter(askable);
  if (asked.some((g) => g.owner.still_wears === null)) return "worn";
  if (asked.some((g) => g.owner.fit === null)) return "fits";
  // one still being read cannot be checked yet, and must not stand in the way of adding more; a
  // stuck one needs Check, where it can be sent again
  const waiting = (g: GarmentView) => g.reading === "queued" && !g.stuck;
  if (closet.garments.every((g) => waiting(g) || g.owner.checked)) return "upload";
  return closet.keep_pictures === null ? "pictures" : "check";
}

/** Whether a photo is not yet queued to be read, so that leaving now may lose it. */
export function hasUnsent({ items, retaking }: Pick<WizardState, "items" | "retaking">): boolean {
  return retaking || items.some((item) => item.upload !== "sent");
}

/** What to say when the API will take no more photos; null for any other failure. */
function limitMessage(error: unknown): string | null {
  const slug = error instanceof ProblemError ? error.slug : null;
  if (slug === "daily-limit-reached") return DAILY_LIMIT;
  return slug === "closet-full" ? CLOSET_FULL : null;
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
  /** The queue call on its way: whom it names, and when it has settled. */
  private queueing: { ids: ReadonlySet<string>; done: Promise<void> } | null = null;
  private readonly retaking = new Set<string>();
  /** Bumped when a change is sent and when it lands, so a read begun before is dropped. */
  private writes = 0;
  /** The last change sent; the next one waits for it, so their answers land in order. */
  private turn: Promise<unknown> = Promise.resolve();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private polling = false;

  constructor(
    initial: ClosetView,
    private readonly deps: AddClothesDeps,
    { again = false }: { again?: boolean } = {},
  ) {
    const back = initial.garments.filter(again ? askable : unanswered);
    const asking = again && back.length > 0;
    this.state = {
      step: asking ? "worn" : firstUnfinishedStep(initial),
      direction: 1,
      items: back.map((g) => this.entry({ id: g.id, upload: "sent" })),
      worn: new Set(back.filter((g) => g.owner.still_wears?.value).map((g) => g.id)),
      poorFit: new Set(back.filter((g) => g.owner.fit?.value === "poor").map((g) => g.id)),
      closet: initial,
      busy: false,
      error: null,
      confirmNoneWorn: false,
      retaking: false,
      more: false,
      again: asking,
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
    for (const item of this.items) {
      this.release(item);
      const { id, path, file, failures, retake, upload } = item;
      const stopped = upload === "waiting" || upload === "failed";
      if (retake && stopped && id && path && file && !this.unqueued.has(id)) {
        void this.deliver({ id, path, file, failures });
      }
    }
    void this.queueUploaded();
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
      failures: 0,
      retake: false,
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
    const limit = limitMessage(error);
    if (!limit) {
      this.update(keys, { upload: "failed", error: SEND_FAILED });
      return;
    }
    for (const item of this.items) if (keys.has(item.key)) this.release(item);
    this.set({ items: this.items.filter((item) => !keys.has(item.key)), error: limit });
  }

  private pump(): void {
    while (!this.disposed && this.sending < UPLOADS_AT_ONCE) {
      const next = this.items.find((item) => item.upload === "waiting" && item.path);
      if (!next) break;
      void this.send(next);
    }
    void this.queueUploaded();
  }

  private async put(path: string, file: File): Promise<boolean> {
    try {
      await this.deps.upload(path, file, {
        access: "private",
        handleUploadUrl: UPLOAD_ROUTE,
        contentType: file.type,
      });
      return true;
    } catch {
      return false;
    }
  }

  private async send({ key, id, path, file }: Entry): Promise<void> {
    if (!id || !path || !file) return;
    this.sending++;
    this.update(new Set([key]), { upload: "sending", error: null });
    const sent = await this.put(path, file);
    this.sending--;
    // removed while it was on the way: its garment is already being deleted
    const item = this.find(key);
    if (!item) return this.pump();
    if (!this.disposed) {
      if (sent) this.unqueued.add(id);
      else this.uploadFailed(item, id);
      this.pump();
    } else if (sent) {
      this.unqueued.add(id);
      void this.queueUploaded();
    } else if (item.retake) {
      void this.deliver({ id, path, file, failures: item.failures + 1 });
    }
  }

  /**
   * Sees a retake through once the wizard is gone, by the same rule: the same path once more, and
   * after a second failure it is queued as it is.
   */
  private async deliver({ id, path, file, failures }: Parcel): Promise<void> {
    for (let failed = failures; failed < 2; failed++) {
      if (await this.put(path, file)) break;
    }
    this.unqueued.add(id);
    void this.queueUploaded();
  }

  /**
   * The photo may have reached storage all the same, and a path takes one upload only. After a
   * second failure a retake is queued as it is, since a new reservation would lose the person's
   * answers; any other photo gets a new reservation.
   */
  private uploadFailed(item: Entry, id: string): void {
    const failures = item.failures + 1;
    if (failures < 2) {
      this.update(new Set([item.key]), { upload: "failed", error: SEND_FAILED, failures });
    } else if (item.retake) {
      this.unqueued.add(id);
    } else {
      void this.reserveAgain(item.key, id);
    }
  }

  /** The old reservation goes only once there is a new one; refused, the photo stays as it was. */
  private async reserveAgain(key: number, old: string): Promise<void> {
    this.update(new Set([key]), { upload: "sending", error: null });
    let reservation: Reservation | undefined;
    let refusal: unknown;
    try {
      [reservation] = await this.deps.api.reserve(1);
    } catch (error) {
      refusal = error;
    }
    if (this.disposed) return;
    if (!this.find(key)) {
      if (reservation) this.discard(reservation.id);
      return;
    }
    if (reservation) {
      this.discard(old);
      const { id, upload_path: path } = reservation;
      this.update(new Set([key]), { upload: "waiting", id, path, failures: 0 });
    } else {
      this.update(new Set([key]), { upload: "failed", error: SEND_FAILED });
      const limit = limitMessage(refusal);
      if (limit) this.set({ error: limit });
    }
    this.pump();
  }

  /** Queues what has landed, one call at a time. */
  private async queueUploaded(): Promise<void> {
    if (this.queueing || this.unqueued.size === 0) return;
    const ids = [...this.unqueued].slice(0, AT_A_TIME);
    let settled = () => {};
    const done = new Promise<void>((resolve) => (settled = resolve));
    this.queueing = { ids: new Set(ids), done };
    let queued = true;
    try {
      await this.deps.api.queue(ids).catch((error) => {
        // gone, there is nobody to press "Try again"
        if (this.disposed) return this.deps.api.queue(ids);
        throw error;
      });
    } catch {
      queued = false;
    }
    this.queueing = null;
    settled();
    if (queued || this.disposed) {
      // given up on when gone, so that those which landed meanwhile still get their call
      for (const id of ids) this.unqueued.delete(id);
    }
    const named = (all: ReadonlySet<string> | string[]) => {
      const wanted = new Set(all);
      return new Set(this.items.filter((i) => i.id && wanted.has(i.id)).map((i) => i.key));
    };
    if (queued) {
      this.writes++;
      this.update(named(ids), { upload: "sent", error: null });
      if (this.state.error === QUEUE_FAILED) this.set({ error: null });
      if (this.state.step === "check" && !this.disposed) void this.refresh();
    } else if (!this.disposed) {
      // those that landed meanwhile wait with them, for the next landing or "Try again"
      this.update(named(this.unqueued), { upload: "failed", error: QUEUE_FAILED });
      this.set({ error: QUEUE_FAILED });
      return;
    }
    void this.queueUploaded();
  }

  retry = (index: number): void => {
    const item = this.items[index];
    if (this.disposed || item?.upload !== "failed") return;
    this.set({ error: null });
    if (item.id && this.unqueued.has(item.id)) {
      const keys = this.items.filter((i) => i.id && this.unqueued.has(i.id)).map((i) => i.key);
      this.update(new Set(keys), { upload: "sending", error: null });
      void this.queueUploaded();
      return;
    }
    if (item.path) {
      this.update(new Set([item.key]), { upload: "waiting", error: null });
      this.pump();
      return;
    }
    const unreserved = this.items.filter((i) => i.upload === "failed" && !i.path);
    this.update(new Set(unreserved.map((i) => i.key)), { upload: "waiting", error: null });
    void this.reserve(unreserved);
  };

  removeItem = (index: number): void => {
    const item = this.items[index];
    if (this.disposed || !item) return;
    this.release(item);
    const { id } = item;
    if (id) {
      this.unqueued.delete(id);
      // a queue call naming a deleted garment would be refused as a whole, so it goes after
      const call = this.queueing;
      if (call?.ids.has(id)) void call.done.then(() => this.discard(id));
      else this.discard(id);
    }
    this.set({ items: this.items.filter((i) => i.key !== item.key), error: null });
    this.pump();
  };

  private get ids(): string[] {
    return this.items.flatMap((item) => (item.id && !item.carried ? [item.id] : []));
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

  private inTurn<T>(change: () => Promise<T>): Promise<T> {
    const result = this.turn.then(change);
    this.turn = result.catch(() => {});
    return result;
  }

  /** Sends a change, takes the closet it answers with, and says whether it was saved. */
  private async save(change: () => Promise<ClosetView>): Promise<boolean> {
    this.writes++;
    this.hold(1);
    this.set({ error: null });
    try {
      const closet = await this.inTurn(change);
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
    const afterFits: Step = this.state.again
      ? "done"
      : closet.keep_pictures === null
        ? "pictures"
        : "check";
    if (step === "upload") {
      if (ids.length) this.go("worn");
      // only retakes of answered garments: nothing to ask
      else if (items.length) this.go(afterFits);
    } else if (step === "worn") {
      if (!ids.length) return this.go("fits");
      if (!this.state.confirmNoneWorn && !ids.some((id) => this.state.worn.has(id))) {
        return this.set({ confirmNoneWorn: true });
      }
      // the question closes first, so that a failed save is not hidden behind it
      this.set({ confirmNoneWorn: false });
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
    if (step === "upload" && this.state.more) this.go("check");
    else if (step === "worn" && !this.state.again) this.go("upload", -1);
    else if (step === "fits") this.go("worn", -1);
    else if (step === "pictures" && this.ids.length) this.go("fits", -1);
  };

  /** From Check, to Upload again: what is answered leaves the list, what is not sent stays. */
  addMore = (): void => {
    if (this.disposed || this.state.busy || this.state.step !== "check") return;
    const known = new Map(this.state.closet.garments.map((g) => [g.id, g]));
    const done = (item: Item) => {
      const garment = item.id ? known.get(item.id) : undefined;
      return item.upload === "sent" && (item.carried || (!!garment && answered(garment)));
    };
    for (const item of this.items) if (done(item)) this.release(item);
    this.set({ items: this.items.filter((item) => !done(item)), more: true });
    this.go("upload", -1);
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
    this.set({ error: null, retaking: true });
    let failed = false;
    try {
      // not sent once the wizard is gone: it would drop the old garment for a photo never uploaded
      const reservation = await this.inTurn(async () =>
        this.disposed ? null : this.deps.api.retake(id, isPrint),
      );
      if (!reservation) return;
      // the old garment is gone now, so the new photo goes whether the wizard is there or not
      if (this.disposed) {
        const { id: fresh, upload_path: path } = reservation;
        return void this.deliver({ id: fresh, path, file, failures: 0 });
      }
      const replaced = this.state.closet.garments.find((g) => g.id === id);
      const old = this.items.find((item) => item.id === id);
      if (old) this.release(old);
      this.unqueued.delete(id);
      const entry: Entry = {
        ...this.photo(file),
        id: reservation.id,
        path: reservation.upload_path,
        retake: true,
        carried: !!replaced && answered(replaced),
      };
      const garments = this.state.closet.garments.filter((g) => g.id !== id);
      this.set({
        items: old ? this.items.map((i) => (i === old ? entry : i)) : [...this.items, entry],
        closet: { ...this.state.closet, garments },
      });
      this.pump();
    } catch (error) {
      failed = true;
      const limit = error instanceof ProblemError && error.slug === "daily-limit-reached";
      this.set({ error: limit ? DAILY_LIMIT : SEND_FAILED });
    } finally {
      this.retaking.delete(id);
      this.set({ retaking: this.retaking.size > 0 });
      this.writes++;
      this.hold(-1);
      // the server may have replaced the garment before the answer was lost
      if (failed && !this.disposed) void this.refresh();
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
      this.writes++;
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

  /** Something is being read, or a queued photo's garment has not shown up in the closet yet. */
  private get awaited(): boolean {
    const { closet, items } = this.state;
    const known = new Set(closet.garments.map((g) => g.id));
    return (
      closet.garments.some((g) => g.reading === "queued") ||
      items.some((i) => i.upload === "sent" && i.id !== null && !known.has(i.id))
    );
  }

  /** Reads the closet again after a while, for as long as Check is waiting for something. */
  private schedule(): void {
    const wanted = !this.disposed && this.state.step === "check" && this.awaited;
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
