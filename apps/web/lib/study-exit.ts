/** What leaving the onboarding's colour step does to the study it may have left open on the server. */
import type { StudyUi } from "./study-flow";

export class StudyExit {
  private done = false;

  /** `discard` is read when leaving, so it is always the latest one. */
  constructor(private readonly discard: () => () => Promise<void>) {}

  /**
   * Drops the open study once, without waiting for it. An idle study holds nothing and a confirmed one
   * is already saved (the API clears it); a confirm still in flight is left to settle.
   */
  leave(kind: StudyUi["kind"], confirming: boolean): void {
    if (this.done || confirming || kind === "idle" || kind === "confirmed") return;
    this.done = true;
    void this.discard()().catch(() => {});
  }
}
