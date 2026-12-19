/**
 * The onboarding flow as a state machine: the step, the profile it shows, the 0.4 s beat before a
 * step moves on by itself, and the one record of how it ended.
 *
 * Saves go through one queue, in order, each built from the profile the previous one returned.
 * Anything that settles after the user left the step (a "visit") saves its facts but starts no beat,
 * and the flow ends once: after `completed` or `skipped` is sent, further picks and records are ignored.
 */
import { autoAdvance, firstStep, isComplete, nextStep } from "./onboarding";
import type {
  OnboardingOutcome,
  OnboardingStep,
  ProfileChange,
  ProfileView,
  Gender,
} from "./profile";
import { SAVE_FAILED, sizesChange } from "./profile-edits";
import { fromProfile, type UiSizes } from "./sizes";

export const DASHBOARD = "/chat";
export const BEAT_MS = 400;
/** How long the "profile is ready" notice shows before the dashboard opens (completed only). */
export const READY_MS = 1600;
export const READY_NOTICE = "Your profile is ready";

export type FlowState = {
  step: OnboardingStep;
  direction: 1 | -1;
  profile: ProfileView;
  sizes: UiSizes;
  error: string | null;
  recording: OnboardingOutcome | null;
  /** A message shown over the flow, set once the profile is complete and before the dashboard opens. */
  notice: string | null;
};

export type FlowDeps = {
  patch(change: ProfileChange): Promise<ProfileView>;
  get(): Promise<ProfileView>;
  navigate(path: string): void;
  beatMs?: number;
};

export type FlowActions = {
  pickGender(gender: Gender): void;
  setSizes(sizes: UiSizes): void;
  setLocation(next: { country: string | null; currency: string | null }): void;
  next(): void;
  back(): void;
  skip(): void;
};

type Listener = () => void;

export class OnboardingController {
  state: FlowState;
  /** The last profile the API confirmed. */
  private server: ProfileView;
  private readonly listeners = new Set<Listener>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private leaving: ReturnType<typeof setTimeout> | null = null;
  /** Bumped when the user leaves a step, records, or the flow is disposed; a settle under an old value starts no beat. */
  private visit = 0;
  /** Bumped by every profile re-read; a read settling under an old value is dropped. */
  private reads = 0;
  /** Whether the open step was complete when this visit began; such a step never advances by itself. */
  private openComplete: boolean;
  /** A pick cancelled a running beat; once the saves settle it restarts if the step is still complete. */
  private armed = false;
  private queue: Promise<void> = Promise.resolve();
  private inflight = 0;
  private disposed = false;

  constructor(
    initial: ProfileView,
    private readonly deps: FlowDeps,
    start: OnboardingStep = firstStep(initial),
  ) {
    this.server = initial;
    this.openComplete = isComplete(start, initial);
    this.state = {
      step: start,
      direction: 1,
      profile: initial,
      sizes: fromProfile(initial.sizes),
      error: null,
      recording: null,
      notice: null,
    };
  }

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /** Runs when the component mounts. Strict Mode mounts, cleans up and mounts again on one controller. */
  activate = (): void => {
    this.disposed = false;
  };

  dispose = (): void => {
    this.disposed = true;
    this.visit++;
    this.clearBeat();
    if (this.leaving !== null) clearTimeout(this.leaving);
    this.leaving = null;
  };

  private set(patch: Partial<FlowState>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  private clearBeat(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private startBeat(visit: number): void {
    this.clearBeat();
    this.timer = setTimeout(() => {
      this.timer = null;
      if (visit === this.visit) this.advance();
    }, this.deps.beatMs ?? BEAT_MS);
  }

  /** Moves to the next step, or ends the flow as completed after the last one. */
  private advance(): void {
    if (nextStep(this.state.step, 1) === null) this.record("completed");
    else this.go(1);
  }

  private go(direction: 1 | -1): void {
    const step = nextStep(this.state.step, direction);
    if (step === null) return;
    this.visit++;
    this.armed = false;
    this.clearBeat();
    this.openComplete = isComplete(step, this.server);
    this.set({ step, direction, error: null });
    if (step === "colour") void this.refresh();
  }

  /** Re-reads the profile, so a step opened again shows what the API holds, not what the screen remembers. */
  private async refresh(): Promise<ProfileView | null> {
    const token = ++this.reads;
    try {
      const view = await this.deps.get();
      if (!view || this.disposed || token !== this.reads || this.inflight > 0) return null;
      this.server = view;
      this.set({ profile: view, sizes: fromProfile(view.sizes) });
      return view;
    } catch {
      return null;
    }
  }

  private open(): boolean {
    return !this.disposed && this.state.recording === null;
  }

  /** Queues a save; `build` sees the latest confirmed profile and may return null for "nothing to send". */
  private save(
    build: (server: ProfileView) => ProfileChange | null,
    shown: Partial<FlowState>,
  ): void {
    if (!this.open()) return;
    // A pick inside the beat cancels it now; the beat restarts when the saves have settled.
    if (this.timer !== null) {
      this.clearBeat();
      this.armed = true;
    }
    this.set({ ...shown, error: null });
    const { step } = this.state;
    const visit = this.visit;
    this.inflight++;
    this.queue = this.queue.then(() => this.send(build, step, visit));
  }

  private async send(
    build: (server: ProfileView) => ProfileChange | null,
    step: OnboardingStep,
    visit: number,
  ): Promise<void> {
    const before = this.server;
    try {
      const change = build(before);
      const after = change ? await this.deps.patch(change) : before;
      this.server = after;
      this.reads++;
      this.inflight--;
      if (this.disposed) return;
      if (this.inflight === 0) this.set({ profile: after });
      this.afterSave(step, visit, before, after);
    } catch {
      this.inflight--;
      if (this.disposed) return;
      this.reads++;
      if (this.inflight === 0)
        this.set({ profile: this.server, sizes: fromProfile(this.server.sizes) });
      if (this.inflight === 0) this.armed = false;
      this.set({ error: SAVE_FAILED });
      if (visit === this.visit && !isComplete(step, this.server)) this.clearBeat();
    }
  }

  private afterSave(
    step: OnboardingStep,
    visit: number,
    before: ProfileView,
    after: ProfileView,
  ): void {
    if (visit !== this.visit || !this.open()) return;
    if (this.armed) {
      if (this.inflight > 0) return;
      this.armed = false;
      if (isComplete(step, after)) this.startBeat(visit);
    } else if (!this.openComplete && autoAdvance(step, before, after)) this.startBeat(visit);
  }

  pickGender = (gender: Gender): void =>
    this.save(() => ({ gender }), { profile: { ...this.state.profile, gender } });

  setSizes = (sizes: UiSizes): void =>
    this.save((server) => sizesChange(sizes, server.sizes), { sizes });

  setLocation = ({
    country,
    currency,
  }: {
    country: string | null;
    currency: string | null;
  }): void =>
    this.save(() => ({ ...(country ? { country } : {}), ...(currency ? { currency } : {}) }), {
      profile: { ...this.state.profile, country, currency },
    });

  /** The study confirmed the season: reads the profile and, if this visit completed the step, moves on at once (true). */
  colourConfirmed = async (): Promise<boolean> => {
    if (!this.open() || this.state.step !== "colour") return false;
    const visit = this.visit;
    const before = this.server;
    const after = await this.refresh();
    if (!after || visit !== this.visit || !this.open()) return false;
    if (this.openComplete || !autoAdvance("colour", before, after)) return false;
    this.advance();
    return true;
  };

  next = (): void => {
    this.clearBeat();
    if (this.open()) this.advance();
  };

  back = (): void => {
    this.clearBeat();
    if (this.open()) this.go(-1);
  };

  skip = (): void => this.record("skipped");

  /** Sends the one record after the queued saves, then goes to the dashboard. Ignored once a record is under way. */
  private record(outcome: OnboardingOutcome): void {
    if (!this.open()) return;
    this.visit++;
    this.armed = false;
    this.clearBeat();
    this.set({ recording: outcome, error: null });
    this.queue = this.queue.then(async () => {
      try {
        await this.deps.patch({ onboarded: outcome });
        if (this.disposed) return;
        if (outcome === "skipped") return this.deps.navigate(DASHBOARD);
        this.set({ notice: READY_NOTICE });
        this.leaving = setTimeout(() => {
          this.leaving = null;
          if (!this.disposed) this.deps.navigate(DASHBOARD);
        }, READY_MS);
      } catch {
        if (!this.disposed) this.set({ recording: null, error: SAVE_FAILED });
      }
    });
  }
}
