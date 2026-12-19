/** The Redo colour study dialog's life: which step it shows, and what closing or confirming does, once. */
import type { StudyUi } from "./study-flow";

export type RedoStep = "selfie" | "questions" | "confirm";
export const REDO_STEPS: { id: RedoStep; label: string }[] = [
  { id: "selfie", label: "Selfie" },
  { id: "questions", label: "Questions" },
  { id: "confirm", label: "Confirm" },
];

export function redoStep(kind: StudyUi["kind"]): RedoStep {
  if (kind === "questions") return "questions";
  return kind === "result" || kind === "confirmed" ? "confirm" : "selfie";
}

export type RedoDeps = {
  /** Drops the open study on the server. */
  discard(): Promise<void>;
  /** Re-reads the profile after the season was written. */
  refresh(): Promise<void>;
  /** Closes the dialog (focus goes back to its trigger). */
  close(): void;
};

export class RedoSession {
  private closed = false;
  private confirming = false;
  /** "Yes, that's me" was sent and has not settled: closing now would discard the study under it. */
  private pending = false;

  /** Call when the confirm request is sent; close requests are ignored until it settles. */
  requestConfirm(): void {
    this.pending = true;
  }

  /** The confirm request failed: the dialog may be closed (and the study discarded) again. */
  confirmFailed(): void {
    this.pending = false;
  }

  constructor(private deps: RedoDeps) {}

  /** Points the session at the latest callbacks. */
  update(deps: RedoDeps): void {
    this.deps = deps;
  }

  private finish(): void {
    if (this.closed) return;
    this.closed = true;
    this.deps.close();
  }

  /**
   * Closes the dialog; a study that holds anything (a photo, answers, a result) is discarded once.
   * The first screen untouched, and a confirmed study (already saved), have nothing to discard.
   */
  close(kind: StudyUi["kind"]): void {
    if (this.closed || this.pending) return;
    if (kind !== "idle" && kind !== "confirmed") void this.deps.discard().catch(() => {});
    this.finish();
  }

  /** "Yes, that's me" worked: refreshes the profile once, then closes. A closed dialog is not reopened. */
  async confirmed(): Promise<void> {
    if (this.closed || this.confirming) return;
    this.confirming = true;
    this.pending = false;
    try {
      await this.deps.refresh();
    } catch {
      // the season is saved; the page shows it on its next read
    }
    this.finish();
  }
}
