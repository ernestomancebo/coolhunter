import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  type FlowDeps,
  OnboardingController,
  READY_MS,
  READY_NOTICE,
} from "@/lib/onboarding-controller";
import type { ProfileChange, ProfileView } from "@/lib/profile";
import { profile } from "./profile-fixture";

const colour = { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] };
const flush = () => vi.advanceTimersByTimeAsync(0);

/** A fake API that applies each change to its own copy of the profile. */
function setup(initial: ProfileView = profile(), over: Partial<FlowDeps> = {}) {
  let server = initial;
  const changes: ProfileChange[] = [];
  const navigate = vi.fn<(path: string) => void>();
  const deps: FlowDeps = {
    patch: vi.fn(async (change: ProfileChange) => {
      changes.push(change);
      const { onboarded, sizes, clear_sizes, clothing_preferences, ...facts } = change;
      void clothing_preferences;
      server = {
        ...server,
        ...facts,
        sizes: [
          ...server.sizes.filter((s) => !(clear_sizes ?? []).includes(s.garment_class)),
          ...(sizes ?? []),
        ],
        onboarding: onboarded
          ? {
              ...server.onboarding,
              needed: false,
              onboarded: server.onboarding.onboarded ?? { outcome: onboarded, at: "now" },
            }
          : server.onboarding,
      };
      return server;
    }),
    get: vi.fn(async () => {
      await Promise.resolve();
      return server;
    }),
    navigate,
    ...over,
  };
  const controller = new OnboardingController(initial, deps);
  return { controller, deps, changes, navigate, setServer: (p: ProfileView) => (server = p) };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("OnboardingController under React Strict Mode", () => {
  it("still saves a pick after the effect is cleaned up and run again", async () => {
    const { controller, changes } = setup(profile({ gender: null }));
    controller.dispose();
    controller.activate();
    controller.pickGender("female");
    await flush();
    expect(changes).toEqual([{ gender: "female" }]);
  });

  it("stays shut after dispose until activated", async () => {
    const { controller, changes } = setup(profile({ gender: null }));
    controller.dispose();
    controller.pickGender("female");
    await flush();
    expect(changes).toEqual([]);
  });
});

describe("OnboardingController auto-advance", () => {
  it("moves on 0.4 s after a gender pick on an empty profile", async () => {
    const { controller, changes } = setup();
    controller.pickGender("male");
    await flush();
    expect(changes).toEqual([{ gender: "male" }]);
    expect(controller.state.step).toBe("gender");
    await vi.advanceTimersByTimeAsync(399);
    expect(controller.state.step).toBe("gender");
    await vi.advanceTimersByTimeAsync(1);
    expect(controller.state.step).toBe("sizes");
    expect(controller.state.direction).toBe(1);
  });

  it("restarts the beat on a second pick inside it", async () => {
    const { controller } = setup();
    controller.pickGender("male");
    await vi.advanceTimersByTimeAsync(300);
    controller.pickGender("female");
    await vi.advanceTimersByTimeAsync(300);
    expect(controller.state.step).toBe("gender");
    await vi.advanceTimersByTimeAsync(100);
    expect(controller.state.step).toBe("sizes");
    expect(controller.state.profile.gender).toBe("female");
  });

  it("clears the beat on Back, Next and Skip", async () => {
    for (const act of ["back", "next", "skip"] as const) {
      const { controller } = setup(profile(), {});
      controller.pickGender("male");
      await vi.advanceTimersByTimeAsync(100);
      controller[act]();
      await flush();
      const step = controller.state.step;
      await vi.advanceTimersByTimeAsync(1000);
      expect(controller.state.step).toBe(step);
    }
  });

  it("clears the beat on dispose", async () => {
    const { controller } = setup();
    controller.pickGender("male");
    await vi.advanceTimersByTimeAsync(100);
    controller.dispose();
    await vi.advanceTimersByTimeAsync(1000);
    expect(controller.state.step).toBe("gender");
  });

  it("starts no beat when the pick settles after the user pressed Next", async () => {
    let release: (p: ProfileView) => void = () => {};
    const { controller } = setup(profile(), {
      patch: vi.fn(() => new Promise<ProfileView>((resolve) => (release = resolve))),
    });
    controller.pickGender("male");
    controller.next();
    expect(controller.state.step).toBe("sizes");
    release(profile({ gender: "male" }));
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.state.step).toBe("sizes");
  });

  it("does not advance sizes after Back, clearing Feet and picking it again", async () => {
    const { controller } = setup(profile({ gender: "male" }));
    controller.next();
    const base = { letter: "M" };
    const feet = { scale: "EU" as const, size: "43" };
    controller.setSizes({ outer: base, top: base, bottom: base, feet });
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.state.step).toBe("colour");
    controller.back();
    expect(controller.state.step).toBe("sizes");
    controller.setSizes({ outer: base, top: base, bottom: base });
    await vi.advanceTimersByTimeAsync(100);
    controller.setSizes({ outer: base, top: base, bottom: base, feet });
    await vi.advanceTimersByTimeAsync(3000);
    expect(controller.state.step).toBe("sizes");
  });

  it("cancels the beat when a pick is made, not when it is saved", async () => {
    let release: (p: ProfileView) => void = () => {};
    let slow = false;
    const base = setup();
    const deps: FlowDeps = {
      ...base.deps,
      patch: (change) =>
        slow ? new Promise<ProfileView>((resolve) => (release = resolve)) : base.deps.patch(change),
    };
    const controller = new OnboardingController(profile(), deps);
    controller.pickGender("male");
    await vi.advanceTimersByTimeAsync(300);
    slow = true;
    controller.pickGender("female");
    await vi.advanceTimersByTimeAsync(1000);
    expect(controller.state.step).toBe("gender");
    release(profile({ gender: "female" }));
    await vi.advanceTimersByTimeAsync(399);
    expect(controller.state.step).toBe("gender");
    await vi.advanceTimersByTimeAsync(1);
    expect(controller.state.step).toBe("sizes");
  });

  it("does not advance an already-complete step opened with a pick", async () => {
    const { controller } = setup(profile({ gender: "female" }));
    controller.pickGender("male");
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.state.step).toBe("gender");
    expect(controller.state.profile.gender).toBe("male");
  });

  it("does not advance after Back to a complete step and a new pick", async () => {
    const { controller } = setup();
    controller.pickGender("male");
    await vi.advanceTimersByTimeAsync(500);
    expect(controller.state.step).toBe("sizes");
    controller.back();
    expect(controller.state.direction).toBe(-1);
    controller.pickGender("female");
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.state.step).toBe("gender");
  });

  it("advances sizes only when the fourth class has a value", async () => {
    const { controller } = setup(profile({ gender: "male" }), {});
    controller.next();
    expect(controller.state.step).toBe("sizes");
    const base = { letter: "M" };
    controller.setSizes({ outer: base, top: base, bottom: base });
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.state.step).toBe("sizes");
    controller.setSizes({
      outer: base,
      top: base,
      bottom: base,
      feet: { scale: "EU", size: "43" },
    });
    await vi.advanceTimersByTimeAsync(399);
    expect(controller.state.step).toBe("sizes");
    await vi.advanceTimersByTimeAsync(1);
    expect(controller.state.step).toBe("colour");
  });

  it("sends the sizes diff against the profile's current sizes", async () => {
    const { controller, changes } = setup(profile());
    controller.next();
    controller.setSizes({ top: { letter: "M" } });
    await flush();
    expect(changes[0]).toEqual({
      sizes: [{ garment_class: "top", notation: "letter", value: "M" }],
      clear_sizes: ["top"],
    });
  });

  it("advances colour at once when the season is confirmed", async () => {
    const { controller, setServer } = setup(profile({ gender: "male" }));
    controller.next();
    controller.next();
    expect(controller.state.step).toBe("colour");
    setServer(profile({ gender: "male", colour }));
    expect(await controller.colourConfirmed()).toBe(true);
    expect(controller.state.step).toBe("shopping");
  });

  it("does not advance colour when the season was already confirmed", async () => {
    const { controller } = setup(profile({ colour }));
    controller.next();
    controller.next();
    controller.next();
    controller.back();
    expect(controller.state.step).toBe("colour");
    expect(await controller.colourConfirmed()).toBe(false);
    expect(controller.state.step).toBe("colour");
  });

  it("finishes with completed after country and currency are both set", async () => {
    const { controller, changes, navigate } = setup(profile({ gender: "male" }), {});
    controller.next();
    controller.next();
    controller.next();
    controller.setLocation({ country: "DE", currency: null });
    await vi.advanceTimersByTimeAsync(2000);
    expect(navigate).not.toHaveBeenCalled();
    controller.setLocation({ country: "DE", currency: "EUR" });
    await vi.advanceTimersByTimeAsync(400);
    await flush();
    expect(changes.filter((c) => c.onboarded)).toEqual([{ onboarded: "completed" }]);
    await vi.advanceTimersByTimeAsync(READY_MS);
    expect(navigate).toHaveBeenCalledWith("/chat");
  });
});

describe("OnboardingController re-entry", () => {
  it("re-reads the profile on entering the colour step", async () => {
    const { controller, deps, setServer } = setup(profile());
    controller.next();
    controller.next();
    setServer(profile({ colour }));
    await flush();
    expect(deps.get).toHaveBeenCalledTimes(1);
    expect(controller.state.profile.colour).toEqual(colour);
  });

  it("drops a re-read that a later save has overtaken", async () => {
    let release: (p: ProfileView) => void = () => {};
    const { controller } = setup(profile(), {
      get: vi.fn(() => new Promise<ProfileView>((resolve) => (release = resolve))),
    });
    controller.next();
    controller.next();
    controller.pickGender("female");
    await flush();
    release(profile({ gender: "male" }));
    await flush();
    expect(controller.state.profile.gender).toBe("female");
  });

  it("opens at the step given", () => {
    const controller = new OnboardingController(
      profile(),
      { patch: vi.fn(), get: vi.fn(), navigate: vi.fn() },
      "colour",
    );
    expect(controller.state.step).toBe("colour");
  });
});

describe("OnboardingController ready notice", () => {
  const finish = async (c: OnboardingController) => {
    for (let i = 0; i < 4; i++) c.next();
    await flush();
  };

  it("tells the user the profile is ready and goes to the dashboard after a moment", async () => {
    const { controller, navigate } = setup();
    await finish(controller);
    expect(controller.state.notice).toBe(READY_NOTICE);
    expect(navigate).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(READY_MS - 1);
    expect(navigate).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(navigate).toHaveBeenCalledTimes(1);
    expect(navigate).toHaveBeenCalledWith("/chat");
  });

  it("shows no notice and goes straight to the dashboard when the user skips", async () => {
    const { controller, navigate } = setup();
    controller.skip();
    await flush();
    expect(controller.state.notice).toBeNull();
    expect(navigate).toHaveBeenCalledWith("/chat");
  });

  it("does not navigate if the page is left during the notice", async () => {
    const { controller, navigate } = setup();
    await finish(controller);
    controller.dispose();
    await vi.advanceTimersByTimeAsync(READY_MS * 2);
    expect(navigate).not.toHaveBeenCalled();
  });

  it("shows no notice when recording completed fails", async () => {
    const { controller } = setup(profile(), {
      patch: vi.fn(async () => Promise.reject(new Error("x"))),
    });
    await finish(controller);
    expect(controller.state.notice).toBeNull();
  });
});

describe("OnboardingController recording", () => {
  it("skips with skipped once, then goes to the dashboard", async () => {
    const { controller, changes, navigate } = setup();
    controller.skip();
    controller.skip();
    await flush();
    expect(changes).toEqual([{ onboarded: "skipped" }]);
    expect(navigate).toHaveBeenCalledTimes(1);
    expect(navigate).toHaveBeenCalledWith("/chat");
  });

  it("records completed once on Next from the last step and ignores a later skip", async () => {
    const { controller, changes, navigate } = setup();
    controller.next();
    controller.next();
    controller.next();
    controller.next();
    controller.next();
    controller.skip();
    await flush();
    expect(changes).toEqual([{ onboarded: "completed" }]);
    await vi.advanceTimersByTimeAsync(READY_MS);
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  it("saves queued picks before recording", async () => {
    const { controller, changes } = setup();
    controller.pickGender("male");
    controller.skip();
    await vi.advanceTimersByTimeAsync(10);
    expect(changes).toEqual([{ gender: "male" }, { onboarded: "skipped" }]);
  });

  it("stays on the page and allows a retry when recording fails", async () => {
    let fail = true;
    const navigate = vi.fn<(path: string) => void>();
    const patch = vi.fn(async () => {
      if (fail) throw new Error("down");
      return profile();
    });
    const failing = new OnboardingController(profile(), { patch, get: vi.fn(), navigate });
    failing.skip();
    await flush();
    expect(navigate).not.toHaveBeenCalled();
    expect(failing.state.error).not.toBeNull();
    fail = false;
    failing.skip();
    await flush();
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  it("reverts a failed pick to the saved profile and says so", async () => {
    const { controller } = setup(profile(), {
      patch: vi.fn(async () => {
        throw new Error("down");
      }),
    });
    controller.pickGender("male");
    expect(controller.state.profile.gender).toBe("male");
    await flush();
    expect(controller.state.profile.gender).toBeNull();
    expect(controller.state.error).not.toBeNull();
    await vi.advanceTimersByTimeAsync(2000);
    expect(controller.state.step).toBe("gender");
  });

  it("ignores picks once recording has begun", async () => {
    const { controller, changes } = setup();
    controller.skip();
    controller.pickGender("male");
    await flush();
    expect(changes).toEqual([{ onboarded: "skipped" }]);
  });
});
