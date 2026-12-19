/** Forget my profile: the phrase that arms it, and the one delete it sends. */
export const FORGET_PHRASE = "forget me";
export const FORGET_FAILED =
  "We couldn't forget your profile. Check your connection and try again.";

/** True when the typed text is the phrase, ignoring case and spaces around it. */
export const canForget = (text: string): boolean => text.trim().toLowerCase() === FORGET_PHRASE;

type Listener = () => void;

/**
 * One delete, however often it is asked for: a submit while one is in flight or after it worked is
 * ignored, and nothing is sent unless the phrase matches. After a failure the user can try again.
 */
export class ForgetAction {
  /** Replaced on every change, so a store reading it sees the change. */
  state: { phase: "idle" | "deleting" | "done"; error: string | null } = {
    phase: "idle",
    error: null,
  };
  private readonly listeners = new Set<Listener>();

  constructor(
    private del: () => Promise<void>,
    private onDone: () => void,
  ) {}

  /** Points the action at the latest callbacks; the one in flight is not affected. */
  update(del: () => Promise<void>, onDone: () => void): void {
    this.del = del;
    this.onDone = onDone;
  }

  get phase() {
    return this.state.phase;
  }

  get error() {
    return this.state.error;
  }

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private set(phase: ForgetAction["phase"], error: string | null): void {
    this.state = { phase, error };
    this.listeners.forEach((listener) => listener());
  }

  /** The dialog may not close while the delete runs or once it has worked. */
  canClose = (): boolean => this.phase === "idle";

  submit = async (text: string): Promise<void> => {
    if (this.phase !== "idle" || !canForget(text)) return;
    this.set("deleting", null);
    try {
      await this.del();
    } catch {
      this.set("idle", FORGET_FAILED);
      return;
    }
    this.set("done", null);
    this.onDone();
  };
}
