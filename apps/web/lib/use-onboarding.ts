"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useSyncExternalStore } from "react";
import { getProfile, patchProfile, type ProfileView } from "./profile";
import { OnboardingController, type FlowActions, type FlowState } from "./onboarding-controller";

export type Onboarding = {
  state: FlowState;
  actions: FlowActions;
  colourConfirmed(): Promise<boolean>;
};

/** A thin React wrapper over OnboardingController; leaving the page clears its beat. */
export function useOnboarding(initial: ProfileView): Onboarding {
  const router = useRouter();
  const controller = useMemo(
    () =>
      new OnboardingController(initial, {
        patch: (change) => patchProfile(change),
        get: () => getProfile(),
        navigate: (path) => router.replace(path),
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the flow starts from the profile the page loaded, once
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
  const actions = useMemo<FlowActions>(
    () => ({
      pickGender: controller.pickGender,
      setSizes: controller.setSizes,
      setLocation: controller.setLocation,
      next: controller.next,
      back: controller.back,
      skip: controller.skip,
    }),
    [controller],
  );
  return { state, actions, colourConfirmed: controller.colourConfirmed };
}
