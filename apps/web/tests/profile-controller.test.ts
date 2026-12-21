import { describe, expect, it, vi } from "vitest";
import type { ProfileChange, ProfileView } from "@/lib/profile";
import { ProfileController } from "@/lib/profile-controller";
import { SAVE_FAILED } from "@/lib/profile-edits";
import { profile } from "./profile-fixture";

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
const tick = () => new Promise((r) => setTimeout(r, 0));
const done = profile({
  onboarding: {
    needed: false,
    onboarded: { outcome: "completed", at: "t" },
    incomplete: ["colour"],
    signal: true,
  },
});

function setup(initial: ProfileView = done) {
  const calls: ProfileChange[] = [];
  const gates: ReturnType<typeof deferred<ProfileView>>[] = [];
  const patch = vi.fn((change: ProfileChange) => {
    calls.push(change);
    const gate = deferred<ProfileView>();
    gates.push(gate);
    return gate.promise;
  });
  const get = vi.fn<() => Promise<ProfileView>>();
  const controller = new ProfileController(initial, { patch, get });
  return { controller, patch, get, calls, gates };
}

describe("ProfileController", () => {
  it("shows a pick at once and keeps the profile the API returns", async () => {
    const { controller, gates } = setup();
    controller.pickGender("male");
    expect(controller.state.profile.gender).toBe("male");
    await tick();
    gates[0]!.resolve({ ...done, gender: "male" });
    await tick();
    expect(controller.state.profile.gender).toBe("male");
    expect(controller.state.error).toBeNull();
  });

  it("sends saves one at a time, in order", async () => {
    const { controller, calls, gates } = setup();
    controller.pickGender("male");
    controller.setLocation({ country: "ES", currency: "EUR" });
    await tick();
    expect(calls).toEqual([{ gender: "male" }]);
    gates[0]!.resolve({ ...done, gender: "male" });
    await tick();
    expect(calls).toEqual([{ gender: "male" }, { country: "ES", currency: "EUR" }]);
  });

  it("builds a sizes change from the profile's current sizes, not the screen's", async () => {
    const withSizes = {
      ...done,
      sizes: [{ garment_class: "top", notation: "letter" as const, value: "M" }],
    };
    const { controller, calls, gates } = setup(withSizes);
    controller.setSizes({ top: { letter: "M", number: "18" } });
    await tick();
    expect(calls[0]).toEqual({
      sizes: [
        { garment_class: "top", notation: "letter", value: "M" },
        { garment_class: "top", notation: "number", value: "18" },
      ],
      clear_sizes: ["top"],
    });
    gates[0]!.resolve({
      ...withSizes,
      sizes: [...withSizes.sizes, { garment_class: "top", notation: "number", value: "18" }],
    });
    await tick();
    expect(controller.state.sizes.top).toEqual({ letter: "M", number: "18" });
  });

  it("sends nothing for a sizes change that changes nothing", async () => {
    const { controller, patch } = setup();
    controller.setSizes({});
    await tick();
    expect(patch).not.toHaveBeenCalled();
  });

  it("reverts to the last saved profile with an inline error when a save fails", async () => {
    const { controller, gates } = setup();
    controller.pickGender("male");
    await tick();
    gates[0]!.reject(new Error("down"));
    await tick();
    expect(controller.state.profile.gender).toBeNull();
    expect(controller.state.error).toBe(SAVE_FAILED);
    controller.pickGender("female");
    expect(controller.state.error).toBeNull();
  });

  it("refresh takes the API's profile once and publishes it", async () => {
    const { controller, get } = setup();
    get.mockResolvedValue({
      ...done,
      colour: { season: "Soft Autumn", palette: ["olive"], neutrals: ["cream"] },
    });
    await controller.refresh();
    expect(get).toHaveBeenCalledTimes(1);
    expect(controller.state.profile.colour?.season).toBe("Soft Autumn");
  });

  it("drops a refresh that settles after a newer one, and one that settles during a save", async () => {
    const { controller, get, gates } = setup();
    const first = deferred<ProfileView>();
    const second = deferred<ProfileView>();
    get.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const a = controller.refresh();
    const b = controller.refresh();
    second.resolve({ ...done, country: "ES" });
    await b;
    first.resolve({ ...done, country: "FR" });
    await a;
    expect(controller.state.profile.country).toBe("ES");

    const late = deferred<ProfileView>();
    get.mockReturnValueOnce(late.promise);
    const c = controller.refresh();
    controller.pickGender("male");
    late.resolve({ ...done, gender: null, country: "DE" });
    await c;
    expect(controller.state.profile.gender).toBe("male");
    expect(controller.state.profile.country).toBe("ES");
    gates[0]!.resolve({ ...done, gender: "male", country: "ES" });
  });

  it("still saves a pick after the effect is cleaned up and run again (React Strict Mode)", async () => {
    const { controller, calls } = setup();
    controller.dispose();
    controller.activate();
    controller.pickGender("male");
    await tick();
    expect(calls).toEqual([{ gender: "male" }]);
  });

  it("ignores everything that settles after dispose", async () => {
    const { controller, get, gates } = setup();
    const late = deferred<ProfileView>();
    get.mockReturnValueOnce(late.promise);
    const refreshing = controller.refresh();
    controller.pickGender("male");
    await tick();
    const seen = vi.fn();
    controller.subscribe(seen);
    controller.dispose();
    late.resolve({ ...done, country: "DE" });
    gates[0]!.resolve({ ...done, gender: "male" });
    await refreshing;
    await tick();
    expect(seen).not.toHaveBeenCalled();
  });

  it("sends a clothing delta, never the snapshot, and shows it at once", async () => {
    const withBlack = {
      ...done,
      clothing_preferences: {
        department: "womens" as const,
        department_confirmed_at: "t",
        choices: [
          {
            category: "colour" as const,
            value: "black",
            polarity: "like" as const,
            confirmed_at: "t",
          },
        ],
      },
    };
    const { controller, calls, gates } = setup(withBlack);
    controller.changeClothingPreferences({ remove: [{ category: "colour", value: "black" }] });
    expect(controller.state.profile.clothing_preferences.choices).toEqual([]);
    expect(controller.state.profile.clothing_preferences.department).toBe("womens");
    await tick();
    expect(calls).toEqual([
      { clothing_preferences: { remove: [{ category: "colour", value: "black" }] } },
    ]);
    gates[0]!.resolve({
      ...withBlack,
      clothing_preferences: { ...withBlack.clothing_preferences, choices: [] },
    });
    await tick();
    expect(controller.state.profile.clothing_preferences.choices).toEqual([]);
  });

  it("restores the server's preferences when a clothing save fails", async () => {
    const { controller, gates } = setup();
    controller.changeClothingPreferences({ set_department: "mens" });
    expect(controller.state.profile.clothing_preferences.department).toBe("mens");
    await tick();
    gates[0]!.reject(new Error("down"));
    await tick();
    expect(controller.state.profile.clothing_preferences.department).toBeNull();
    expect(controller.state.error).toBe(SAVE_FAILED);
  });

  it("clearing preferences leaves the My Style result alone", async () => {
    const style = {
      affinities: [],
      primary: ["classic" as const],
      secondary: [],
      liked: [],
      avoided: [],
      version: 1,
      confirmed_at: "t",
    };
    const { controller, calls } = setup({
      ...done,
      personal_style: style,
      clothing_preferences: {
        department: "any",
        department_confirmed_at: "t",
        choices: [{ category: "brand", value: "Acne", polarity: "exclude", confirmed_at: "t" }],
      },
    });
    controller.changeClothingPreferences({ clear: true, clear_department: true });
    await tick();
    expect(controller.state.profile.personal_style).toEqual(style);
    expect(controller.state.profile.clothing_preferences.choices).toEqual([]);
    expect(calls).toEqual([{ clothing_preferences: { clear: true, clear_department: true } }]);
  });
});
