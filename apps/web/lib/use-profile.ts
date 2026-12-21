"use client";

import { useEffect, useMemo, useSyncExternalStore } from "react";
import { getProfile, type ProfileView, patchProfile } from "./profile";
import { ProfileController, type ProfileState } from "./profile-controller";

export type ProfileEditing = {
  state: ProfileState;
  actions: Pick<
    ProfileController,
    "pickGender" | "setSizes" | "setLocation" | "changeClothingPreferences"
  >;
  refresh(): Promise<void>;
};

/** A thin React wrapper over ProfileController; leaving the page drops any save or read still settling. */
export function useProfile(initial: ProfileView): ProfileEditing {
  const controller = useMemo(
    () =>
      new ProfileController(initial, {
        patch: (change) => patchProfile(change),
        get: () => getProfile(),
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the page edits the profile it loaded, once
    [],
  );
  useEffect(() => {
    controller.activate();
    return controller.dispose;
  }, [controller]);
  const state = useSyncExternalStore(
    controller.subscribe,
    () => controller.state,
    () => controller.state,
  );
  const actions = useMemo(
    () => ({
      pickGender: controller.pickGender,
      setSizes: controller.setSizes,
      setLocation: controller.setLocation,
      changeClothingPreferences: controller.changeClothingPreferences,
    }),
    [controller],
  );
  return { state, actions, refresh: controller.refresh };
}
