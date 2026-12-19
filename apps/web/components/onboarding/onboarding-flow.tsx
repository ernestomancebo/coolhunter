"use client";

import { useOnboarding } from "@/lib/use-onboarding";
import type { ProfileView } from "@/lib/profile";
import { ColourStep } from "./colour-step";
import { OnboardingScreen } from "./onboarding-screen";

/** The first-run flow: gender, sizes, colours, and where the user shops from. */
export function OnboardingFlow({ initial }: { initial: ProfileView }) {
  const { state, actions, colourConfirmed } = useOnboarding(initial);
  return (
    <OnboardingScreen
      state={state}
      actions={actions}
      colour={
        <ColourStep
          saved={state.profile.colour}
          onConfirmed={colourConfirmed}
          onKeep={actions.next}
        />
      }
    />
  );
}
