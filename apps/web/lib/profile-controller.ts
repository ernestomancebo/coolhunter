/**
 * My Profile's edits as a state machine, free of React.
 *
 * The same approach as the onboarding flow: saves go through one queue, in order, each built from the
 * profile the previous one returned; a failed save puts the last confirmed profile back and shows an
 * error. A re-read that settles after a newer one, during a save, or after dispose is dropped.
 */
import {
  applyClothingChange,
  type ClothingPreferenceChange,
  type Gender,
  type ProfileChange,
  type ProfileView,
} from "./profile";
import { SAVE_FAILED, sizesChange } from "./profile-edits";
import { fromProfile, type UiSizes } from "./sizes";

export type ProfileState = { profile: ProfileView; sizes: UiSizes; error: string | null };

export type ProfileDeps = {
  patch(change: ProfileChange): Promise<ProfileView>;
  get(): Promise<ProfileView>;
};

type Listener = () => void;

export class ProfileController {
  state: ProfileState;
  /** The last profile the API confirmed. */
  private server: ProfileView;
  private readonly listeners = new Set<Listener>();
  private queue: Promise<void> = Promise.resolve();
  private inflight = 0;
  private reads = 0;
  private disposed = false;

  constructor(
    initial: ProfileView,
    private readonly deps: ProfileDeps,
  ) {
    this.server = initial;
    this.state = { profile: initial, sizes: fromProfile(initial.sizes), error: null };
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
  };

  private set(patch: Partial<ProfileState>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  private save(
    build: (server: ProfileView) => ProfileChange | null,
    shown: Partial<ProfileState>,
  ): void {
    if (this.disposed) return;
    this.set({ ...shown, error: null });
    this.inflight++;
    this.queue = this.queue.then(() => this.send(build));
  }

  private async send(build: (server: ProfileView) => ProfileChange | null): Promise<void> {
    try {
      const change = build(this.server);
      const after = change ? await this.deps.patch(change) : this.server;
      this.server = after;
      this.reads++;
      this.inflight--;
      if (this.disposed) return;
      if (this.inflight === 0) this.set({ profile: after, sizes: fromProfile(after.sizes) });
    } catch {
      this.inflight--;
      this.reads++;
      if (this.disposed) return;
      if (this.inflight === 0)
        this.set({ profile: this.server, sizes: fromProfile(this.server.sizes) });
      this.set({ error: SAVE_FAILED });
    }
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

  /** Sends the delta only; the screen shows it applied until the API's answer replaces it. */
  changeClothingPreferences = (change: ClothingPreferenceChange): void =>
    this.save(() => ({ clothing_preferences: change }), {
      profile: {
        ...this.state.profile,
        clothing_preferences: applyClothingChange(this.state.profile.clothing_preferences, change),
      },
    });

  /** Re-reads the profile (after the colour study confirmed); a stale or interrupted read changes nothing. */
  refresh = async (): Promise<void> => {
    const token = ++this.reads;
    try {
      const view = await this.deps.get();
      if (this.disposed || token !== this.reads || this.inflight > 0) return;
      this.server = view;
      this.set({ profile: view, sizes: fromProfile(view.sizes), error: null });
    } catch {
      // the page keeps what it shows
    }
  };
}
