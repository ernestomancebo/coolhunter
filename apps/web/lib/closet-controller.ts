/**
 * My closet and the reveal as a state machine, free of React: the changes a person makes to the
 * closet, the question each dialog asks, and the new photos for refused garments. A screen
 * subscribes and reads `state`.
 *
 * Changes go to the server one at a time, and a read begun before one is dropped. A retake is a new
 * garment on the server, hidden there until its photo arrives, so it is held in `sends` until it is
 * queued. An upload that fails twice is queued as it is, since the photo may have arrived all the
 * same and a path takes one upload only. The closet is read again while something is being read.
 * After `dispose`, anything that settles late changes nothing. Nothing is logged.
 */
import {
  CANNOT_OPEN,
  DAILY_LIMIT,
  POLL_MS,
  QUEUE_FAILED,
  SEND_FAILED,
  UPLOAD_ROUTE,
} from "./add-clothes-controller";
import type { closetApi, ClosetView, Fit, GarmentChange } from "./closet";
import { garmentNames, VERDICT_LABELS } from "./closet-groups";
import { ProblemError } from "./profile";
import { SAVE_FAILED } from "./profile-edits";
import type { Uploader } from "./selfie-attachments";
import { checkFile } from "./study-flow";

export type Dialog = { kind: "delete" | "answer" | "edit"; id: string } | { kind: "pictures-off" };
/** A new photo on its way. `id` is the new garment's. */
export type Send = { id: string; name: string; status: "sending" | "failed"; error: string | null };
export type ClosetState = {
  closet: ClosetView;
  dialog: Dialog | null;
  busy: boolean;
  error: string | null;
  /** Said to a screen reader after a change that moved or removed something. */
  notice: string;
  sends: Send[];
};

export type ClosetDeps = {
  api: Pick<
    typeof closetApi,
    "view" | "answer" | "change" | "remove" | "keepPictures" | "showRole" | "retake" | "queue"
  >;
  upload: Uploader;
};

type Parcel = { path: string; file: File; failures: number; uploaded: boolean };

export class ClosetController {
  state: ClosetState;
  private readonly listeners = new Set<() => void>();
  private disposed = false;
  private waits = 0;
  private writes = 0;
  private turn: Promise<unknown> = Promise.resolve();
  private readonly parcels = new Map<string, Parcel>();
  private readonly retaking = new Set<string>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private polling = false;

  constructor(
    initial: ClosetView,
    private readonly deps: ClosetDeps,
  ) {
    this.state = {
      closet: initial,
      dialog: null,
      busy: false,
      error: null,
      notice: "",
      sends: [],
    };
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    this.schedule();
    return () => this.listeners.delete(listener);
  };

  dispose = (): void => {
    this.disposed = true;
    this.stopPolling();
  };

  private set(patch: Partial<ClosetState>): void {
    if (this.disposed) return;
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
    this.schedule();
  }

  private hold(by: 1 | -1): void {
    this.waits += by;
    this.set({ busy: this.waits > 0 });
  }

  private name(id: string): string {
    return garmentNames(this.state.closet.garments).get(id) ?? "Garment";
  }

  /** Makes a change in its turn, and says whether it was saved. */
  private async save(change: () => Promise<ClosetView>): Promise<boolean> {
    this.writes++;
    this.hold(1);
    this.set({ error: null, notice: "" });
    const result = this.turn.then(change);
    this.turn = result.catch(() => {});
    try {
      const closet = await result;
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

  open = (dialog: Dialog): void => {
    if (!this.state.busy) this.set({ dialog, error: null });
  };

  close = (): void => this.set({ dialog: null });

  /** The consequence of a confirm dialog. */
  confirm = async (): Promise<void> => {
    const { dialog, busy } = this.state;
    if (busy) return;
    if (dialog?.kind === "pictures-off") {
      const saved = await this.save(() => this.deps.api.keepPictures(false));
      this.set({ dialog: null, ...(saved && { notice: "Pictures are off." }) });
    } else if (dialog?.kind === "delete") {
      await this.remove(dialog.id);
    }
  };

  private async remove(id: string): Promise<void> {
    const name = this.name(id);
    const saved = await this.save(async () => {
      await this.deps.api.remove(id);
      const { closet } = this.state;
      const left = { ...closet, garments: closet.garments.filter((g) => g.id !== id) };
      // the gaps and tips change with it; the delete stands if they cannot be read
      return this.deps.api.view().catch(() => left);
    });
    this.set({ dialog: null, ...(saved && { notice: `${name} deleted.` }) });
  }

  keep = async (id: string, keep: boolean): Promise<void> => {
    if (this.state.busy) return;
    const name = this.name(id);
    if (!(await this.save(() => this.deps.api.change(id, { keep_anyway: keep })))) return;
    const verdict = this.state.closet.garments.find((g) => g.id === id)?.judgement?.verdict;
    if (verdict) this.set({ notice: `${name} moved to ${VERDICT_LABELS[verdict]}.` });
  };

  change = (id: string, change: GarmentChange): Promise<boolean> =>
    this.save(() => this.deps.api.change(id, change));

  answer = async (id: string, stillWears: boolean, fit: Fit): Promise<void> => {
    if (this.state.busy) return;
    await this.save(() =>
      this.deps.api.answer({ still_wears: { [id]: stillWears }, fit: { [id]: fit } }),
    );
    this.set({ dialog: null });
  };

  showRole = async (role: string, shown: boolean): Promise<void> => {
    if (!this.state.busy) await this.save(() => this.deps.api.showRole(role, shown));
  };

  /** For a garment that has waited too long to be read. */
  tryAgain = async (id: string): Promise<void> => {
    if (this.state.busy) return;
    this.hold(1);
    this.set({ error: null });
    try {
      await this.deps.api.queue([id]);
      this.writes++;
      await this.refresh();
    } catch {
      this.set({ error: QUEUE_FAILED });
    }
    this.hold(-1);
  };

  retake = (id: string, file: File, isPrint: boolean): void => {
    if (this.disposed || this.retaking.has(id)) return;
    if (checkFile(file) !== "ok") return this.set({ error: CANNOT_OPEN });
    void this.replace(id, file, isPrint);
  };

  private async replace(id: string, file: File, isPrint: boolean): Promise<void> {
    const name = this.name(id);
    this.retaking.add(id);
    this.writes++;
    this.set({ error: null, notice: "" });
    try {
      const reservation = await this.deps.api.retake(id, isPrint);
      if (this.disposed) return;
      const { closet, sends } = this.state;
      this.parcels.set(reservation.id, {
        path: reservation.upload_path,
        file,
        failures: 0,
        uploaded: false,
      });
      this.writes++;
      this.set({
        closet: { ...closet, garments: closet.garments.filter((g) => g.id !== id) },
        sends: [...sends, { id: reservation.id, name, status: "sending", error: null }],
      });
      await this.deliver(reservation.id);
    } catch (error) {
      const limit = error instanceof ProblemError && error.slug === "daily-limit-reached";
      this.writes++;
      this.set({ error: limit ? DAILY_LIMIT : SEND_FAILED });
      // the server may have replaced the garment before the answer was lost
      await this.refresh();
    } finally {
      this.retaking.delete(id);
    }
  }

  private mark(id: string, status: Send["status"], error: string | null): void {
    this.set({
      sends: this.state.sends.map((s) => (s.id === id ? { ...s, status, error } : s)),
    });
  }

  sendAgain = (id: string): void => {
    if (this.state.sends.find((s) => s.id === id)?.status !== "failed") return;
    this.mark(id, "sending", null);
    void this.deliver(id);
  };

  private async deliver(id: string): Promise<void> {
    const parcel = this.parcels.get(id);
    if (!parcel) return;
    if (!parcel.uploaded) {
      try {
        await this.deps.upload(parcel.path, parcel.file, {
          access: "private",
          handleUploadUrl: UPLOAD_ROUTE,
          contentType: parcel.file.type,
        });
        parcel.uploaded = true;
      } catch {
        parcel.failures++;
        if (parcel.failures < 2) return this.mark(id, "failed", SEND_FAILED);
      }
    }
    if (this.disposed) return;
    try {
      await this.deps.api.queue([id]);
    } catch {
      return this.mark(id, "failed", QUEUE_FAILED);
    }
    this.parcels.delete(id);
    this.writes++;
    // after any change still on its way, whose answer may not have this garment yet
    await this.turn;
    await this.refresh();
    this.set({ sends: this.state.sends.filter((s) => s.id !== id) });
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

  private schedule(): void {
    const wanted =
      !this.disposed &&
      this.listeners.size > 0 &&
      this.state.closet.garments.some((g) => g.reading === "queued" && !g.stuck);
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
